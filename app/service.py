import json
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256
from threading import RLock
from time import perf_counter, sleep

from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from pydantic import ValidationError

from app.agents import DevelopmentAgent, PlanningAgent, QualityAgent
from app.artifacts import ArtifactIntegrityError, ArtifactStore, ArtifactValidationError, validate_code
from app.db import Approval, Artifact, Event, PlanRecord, Project, ProjectOwner, ProviderCall, QualityRecord, Run, User, now, uid
from app.providers import LOCAL_REASONING_STAGES, MockProvider, OllamaProvider, OpenAIProvider, ProviderError, live_messages, provider_failure, source_validation_feedback
from app.live_control import paused
from app.schemas import CodeOutput, Plan, SourceFile, assert_transition
from app.quality_cases import approved_repair_cases, backend_repair_cases, review_disputed_oracle
from app.browser_acceptance import scenario as browser_scenario
from app.workflow import build_graph
from app.web_application import approved_application_spec, compile_application
from app.brief_contract import plan_contract_findings
from app.commerce import commerce_brief
from app.plan_review import normalize_scope
from app.expertise import registry
from app.traceability import application_validation_feedback, repair_generated_traces, validation_feedback
from app.quality_reports import build_defect_report
from app.custom_web import fingerprint, validate_sources, plan_findings, RejectedSource, separate_pending_browser_checks
from app.custom_api import APIPlan, CustomAPI, approved_api, conflicting_error_examples, repair_generated_api
from app.sandbox import redact


class Conflict(ValueError):
    pass


class NotFound(ValueError):
    pass


class WorkerUnavailable(RuntimeError):
    pass


ACTIVE = {"planning", "queued", "generating", "testing", "repairing", "documenting"}
FINAL_GUIDE_FILES = {'USER_GUIDE.md', 'DEVELOPER_GUIDE.md', 'QUALITY.json', 'APPROVED_PLAN.json'}


ORACLE_REVIEW = {
    'oracle_error': 'Blind Quality review disagreed with the original expectation. Human review is required; independent tests remain unchanged.',
    'implementation_defect': 'Blind Quality review supports the original expectation; Development repairs against unchanged tests.',
    'unresolved': 'The disputed Quality expectation remains unresolved. Human review is required; independent tests remain unchanged.',
    'mixed': 'Blind Quality review found conflicting oracle and implementation findings. Human review is required; independent tests remain unchanged.',
    'unavailable': 'A blind Quality recomputation was unavailable; normal Development repair continues.',
}
ORACLE_REPAIR_NOTE = {
    'implementation_defect': 'Independent Quality {fields}: a blind Quality recomputation confirmed the expected value. '
                             'Correct the implementation for these values.',
}
ORACLE_HALT = {
    'oracle_error': ORACLE_REVIEW['oracle_error'],
    'unresolved': ORACLE_REVIEW['unresolved'],
    'mixed': ORACLE_REVIEW['mixed'],
}


class ProjectService:
    DOCUMENTATION_RECOVERY_EVENT = 'Human requested documentation-only recovery.'
    DOCUMENTATION_RECOVERY_LIMIT = 2
    def __init__(self, sessions, settings, sandbox, provider=None):
        self.sessions, self.settings, self.sandbox = sessions, settings, sandbox
        self.provider = provider or {"mock": MockProvider, "openai": lambda: OpenAIProvider(settings),
                                    "ollama": lambda: OllamaProvider(settings)}[settings.provider]()
        self.store = ArtifactStore(settings.artifact_root)
        self.lock = RLock()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="agent-workflow")
        self.pending = set()
        self._owner = ContextVar("workspace_owner", default=None)
        self.planning, self.development, self.quality = PlanningAgent(), DevelopmentAgent(), QualityAgent()
        self.graph = build_graph(self)

    def close(self):
        self.executor.shutdown(wait=True)

    @contextmanager
    def as_owner(self, owner_key):
        token = self._owner.set(owner_key)
        try:
            yield
        finally:
            self._owner.reset(token)

    def current_owner(self):
        return self._owner.get()

    def _owner_usage(self, db):
        """Model attempts recorded for the signed-in owner's projects; None in the single-user workspace."""
        owner_key = self._owner.get()
        if owner_key is None:
            return None
        owned = select(ProjectOwner.project_id).where(ProjectOwner.owner_key == owner_key)
        conditions = [ProviderCall.provider != 'mock', ProviderCall.project_id.in_(owned)]
        # Database accounts count only attempts made since the account existed, so legacy projects
        # assigned to an administrator do not consume that account's allowance.
        created = db.scalar(select(User.created_at).where(User.owner_key == owner_key))
        if created is not None:
            conditions.append(ProviderCall.created_at >= created)
        return db.scalar(select(func.count()).select_from(ProviderCall).where(*conditions))

    def _owner_filter(self):
        project_owner = select(ProjectOwner.owner_key).where(ProjectOwner.project_id == Project.id).scalar_subquery()
        return project_owner == self._owner.get()

    def recover(self):
        # Single application process, one worker. Never replay unknown side effects after a crash.
        with self.sessions.begin() as db:
            for run in db.scalars(select(Run).where(Run.state.in_(ACTIVE))):
                project = db.get(Project, run.project_id)
                run.state = project.state = "needs_review"
                run.error = (
                    "Interrupted workflow. Review existing checkpoints and request a new plan version."
                )
                db.add(Event(project_id=project.id, run_id=run.id, agent="Controller", message=run.error))

    def _project(self, db, project_id, include_deleted=False):
        project = db.scalar(select(Project).where(
            Project.id == project_id, self._owner_filter()
        ).with_for_update())
        if project is None or (project.state == "deleted" and not include_deleted):
            raise NotFound("Project was not found")
        return project

    def _plan(self, db, project):
        plan = db.scalar(
            select(PlanRecord).where(
                PlanRecord.project_id == project.id, PlanRecord.version == project.plan_version
            )
        )
        if plan is None:
            raise Conflict("Planning has not produced a valid plan yet")
        return plan

    def _previous_plan(self, db, project):
        return db.scalar(select(PlanRecord).where(PlanRecord.project_id == project.id,
            PlanRecord.version < project.plan_version).order_by(PlanRecord.version.desc()).limit(1))

    def _editable_project(self, db, project_id):
        project = self._project(db, project_id)
        if project.archived:
            raise Conflict("Restore this archived project before revising, approving or building it")
        return project

    def _approved(self, db, project, *, checkpoint=None):
        plan = self._plan(db, project)
        if checkpoint is not None and (
            checkpoint.run_id != project.active_run or checkpoint.version != project.plan_version
            or checkpoint.digest != plan.digest
        ):
            raise Conflict('The selected version is no longer current. Refresh the project and review the current plan before retrying.')
        if plan.output.get('clarifications'):
            raise Conflict('Resolve Planning clarification questions before code generation')
        if project.web_profile=='application' and plan_contract_findings(approved_application_spec(plan.output),plan.output):
            raise Conflict('Resolve requirement/design disagreements before code generation')
        approvals = list(
            db.scalars(
                select(Approval).where(
                    Approval.project_id == project.id,
                    Approval.version == project.plan_version,
                    Approval.digest == plan.digest,
                )
            )
        )
        if {a.stage for a in approvals} != {"requirements", "design"}:
            raise Conflict("Approve the current requirements and design before code generation")
        if project.web_profile == 'custom' and plan_findings(plan.output):
            raise Conflict('Resolve custom API/storage design conflicts through a new plan revision before coding')
        self._check_custom_api(db,project,plan.output)
        return Plan.model_validate(plan.output)

    def create(self, request, *, dispatch=False):
        owner_key = self._owner.get()
        request_key = request.request_key
        if owner_key is not None:
            request_key = sha256(f"{owner_key}:{request_key}".encode()).hexdigest()
        routed = request.kind == 'web' and request.web_profile == 'application' and commerce_brief(request.idea)
        if routed:
            # A shop brief needs cart, sizes and checkout, which the general collection runtime cannot provide.
            request = request.model_copy(update={'web_profile': 'storefront'})
        if request.web_profile in {'storefront', 'application', 'custom'} and self.provider.name == 'mock':
            raise Conflict('Interactive web builds need a local or cloud AI provider; mock remains its fixed fixture')
        with self.lock:
            try:
                with self.sessions.begin() as db:
                    existing = db.scalar(select(Project).where(
                        Project.request_key == request_key, self._owner_filter()))
                    if owner_key is not None and not existing:
                        owned = select(ProjectOwner.project_id).where(ProjectOwner.owner_key == owner_key)
                        if self.provider.name != 'mock':
                            mine = self._owner_usage(db)
                            if mine >= self.settings.user_call_limit:
                                raise Conflict("Your account has used its AI attempt allowance. Existing projects remain available.")
                        if db.scalar(select(func.count()).select_from(Project).where(
                                Project.id.in_(owned), Project.state != "deleted")) >= self.settings.user_project_limit:
                            raise Conflict("Your account has reached its project limit. Delete an old project first.")
                        if db.scalar(select(func.count()).select_from(Project).where(
                                Project.id.in_(owned), Project.state.in_(ACTIVE))) >= self.settings.user_active_projects:
                            raise Conflict("Wait for one of your running projects to finish before starting another.")
                    if existing:
                        if existing.idea != request.idea or existing.kind != request.kind or existing.web_profile != request.web_profile or self._uses_custom_api(db,existing.id)!=request.custom_api_contract or self._custom_planning_mode(db,existing.id)!=request.custom_planning:
                            raise Conflict("Request key already belongs to different project input")
                        return existing.id, False
                    project = Project(
                        id=uid(),
                        request_key=request_key,
                        idea=request.idea,
                        kind=request.kind,
                        web_profile=request.web_profile,
                        state="planning",
                        plan_version=1,
                    )
                    db.add(project)
                    db.flush()
                    if owner_key is not None:
                        db.add(ProjectOwner(project_id=project.id, owner_key=owner_key))
                    run = Run(
                        id=uid(),
                        project_id=project.id,
                        plan_version=1,
                        state="planning",
                        provider=self.provider.name,
                    )
                    db.add(run)
                    project.active_run = run.id
                    db.add(
                        Event(
                            project_id=project.id,
                            run_id=run.id,
                            agent="Planning",
                            message="Project and workflow run created; preparing a reviewable plan.",
                            output={'custom_api_contract':request.custom_api_contract,'custom_planning':request.custom_planning},
                        )
                    )
                    if routed:
                        db.add(Event(project_id=project.id, run_id=run.id, agent="Planning",
                                     message="This brief describes a shop, so Planning uses the interactive online store "
                                             "profile (catalogue, sizes, cart and demo checkout)."))
                    if dispatch:
                        self._dispatch_before_commit(db, run.id, planning=True)
                    return project.id, True
            except IntegrityError:
                with self.sessions() as db:
                    existing = db.scalar(select(Project).where(
                        Project.request_key == request_key, self._owner_filter()))
                    if not existing or existing.idea != request.idea or existing.kind != request.kind or existing.web_profile != request.web_profile or self._uses_custom_api(db,existing.id)!=request.custom_api_contract or self._custom_planning_mode(db,existing.id)!=request.custom_planning:
                        raise Conflict("Duplicate project request conflicts with persisted input") from None
                    return existing.id, False

    def _uses_custom_api(self,db,project_id):
        event=db.scalar(select(Event).where(Event.project_id==project_id,
            Event.agent=='Planning',Event.message=='Project and workflow run created; preparing a reviewable plan.').limit(1))
        return bool(event and event.output.get('custom_api_contract'))

    def _check_custom_api(self,db,project,plan):
        if self._uses_custom_api(db,project.id):
            try:
                approved_api(plan)
            except ValueError:
                raise Conflict('The current custom plan requires a valid typed API contract mapping all requirements') from None

    def _custom_planning_mode(self,db,project_id):
        event=db.scalar(select(Event).where(Event.project_id==project_id,
            Event.agent=='Planning',Event.message=='Project and workflow run created; preparing a reviewable plan.').limit(1))
        return event.output.get('custom_planning','combined') if event else 'combined'

    def revise(self, project_id, request, *, dispatch=False):
        with self.lock, self.sessions.begin() as db:
            project = self._editable_project(db, project_id)
            if project.state in ACTIVE or request.version != project.plan_version:
                raise Conflict("Refresh the project; revisions require an idle, current plan version")
            assert_transition(project.state, "planning")
            previous = db.get(Run, project.active_run)
            previous.state = "superseded"
            project.plan_version += 1
            project.state = "planning"
            run = Run(
                id=uid(),
                project_id=project.id,
                plan_version=project.plan_version,
                state="planning",
                provider=self.provider.name,
            )
            db.add(run)
            project.active_run = run.id
            # Old approval audit records are retained; only current version/digest can authorize code.
            db.add(
                Event(
                    project_id=project.id,
                    run_id=run.id,
                    agent="Planning",
                    message="Revision requested. Previous approvals no longer authorize this plan.",
                    output={"feedback": request.feedback},
                )
            )
            if dispatch:
                self._dispatch_before_commit(db, run.id, planning=True)
            return run.id

    def revise_application_contract(self, project_id, request):
        with self.lock, self.sessions.begin() as db:
            project = self._editable_project(db, project_id)
            if project.kind != 'web' or project.web_profile != 'application':
                raise Conflict('Contract editing applies only to general web applications')
            if project.state in ACTIVE or request.version != project.plan_version:
                raise Conflict('Refresh the project; contract edits require an idle, current version')
            current = self._plan(db, project)
            plan = self.planning.clarify_application(current.output, request.specification, request.design_narrative)
            assert_transition(project.state, 'planning')
            previous = db.get(Run, project.active_run)
            previous.state = 'superseded'
            project.plan_version += 1
            run = Run(id=uid(), project_id=project.id, plan_version=project.plan_version,
                      state='awaiting_approval', provider=self.provider.name)
            db.add(run)
            project.active_run, project.state = run.id, 'awaiting_approval'
            db.add(PlanRecord(project_id=project.id, version=project.plan_version,
                              digest=plan.digest(), output=plan.model_dump(), feedback='Human clarified the application design contract.'))
            db.add(Event(project_id=project.id, run_id=run.id, agent='Planning',
                         message='Planning validated a human contract clarification. Fresh requirements/design approvals are required.',
                         output=plan.model_dump()))
            return run.id

    def revise_requirements(self, project_id, request):
        with self.lock, self.sessions.begin() as db:
            project=self._editable_project(db,project_id)
            if project.web_profile!='application' or project.state in ACTIVE or request.version!=project.plan_version:
                raise Conflict('Requirement editing requires an idle current general application plan')
            current=self._plan(db,project)
            spec=approved_application_spec(current.output)
            if {r.id for r in request.requirements}!={r['id'] for r in current.output['requirements']} or len(request.requirements)!=len(current.output['requirements']):
                raise Conflict('Keep the existing requirement IDs; ask Planning to add or remove requirements')
            old_findings=plan_contract_findings(spec,current.output)
            proposed={**current.output,'requirements':[r.model_dump() for r in request.requirements]}
            if request.assumptions is not None:
                proposed['assumptions'] = request.assumptions
            findings=plan_contract_findings(spec,proposed)
            proposed['clarifications']=[q for q in current.output.get('clarifications',[]) if q not in old_findings]+findings
            plan=normalize_scope(proposed)
            compile_application(spec,plan.model_dump())
            assert_transition(project.state,'planning')
            db.get(Run,project.active_run).state='superseded'
            project.plan_version+=1
            run=Run(id=uid(),project_id=project.id,plan_version=project.plan_version,state='awaiting_approval',provider=self.provider.name)
            db.add(run)
            project.active_run,project.state=run.id,'awaiting_approval'
            db.add(PlanRecord(project_id=project.id,version=project.plan_version,digest=plan.digest(),output=plan.model_dump(),feedback='Human edited requirement descriptions and acceptance criteria.'))
            db.add(Event(project_id=project.id,run_id=run.id,agent='Planning',message='Planning validated a human requirements clarification. Fresh approvals are required.',output=plan.model_dump()))
            return run.id

    def revise_custom_contract(self, project_id, request):
        with self.lock, self.sessions.begin() as db:
            project = self._editable_project(db, project_id)
            if project.web_profile != 'custom' or not self._uses_custom_api(db, project.id):
                raise Conflict('API contract editing requires an existing custom API-v2 plan')
            if project.state in ACTIVE or request.version != project.plan_version:
                raise Conflict('Refresh the project; API edits require an idle, current plan version')
            try:
                current = self._plan(db, project)
            except Conflict:
                current = self._previous_plan(db, project) if project.state == 'needs_review' else None
                if current is None:
                    raise
            if current.digest != request.digest:
                raise Conflict('Plan changed; refresh and review the current API contract before saving')
            conflicting_cases = conflicting_error_examples(request.api_contract)
            if conflicting_cases:
                numbers = ', '.join(map(str,conflicting_cases))
                raise Conflict(f'API examples with success fields and an error status: {numbers}. Correct the status or expected response.')
            try:
                plan = self.planning.clarify_custom(current.output, request)
            except ValueError:
                raise Conflict('Invalid custom design: preserve requirement IDs, map every requirement, and keep one compact API contract') from None
            if plan.digest() == current.digest:
                raise Conflict('No plan changes to save; the current version is preserved')
            assert_transition(project.state, 'planning')
            db.get(Run, project.active_run).state = 'superseded'
            project.plan_version += 1
            run = Run(id=uid(), project_id=project.id, plan_version=project.plan_version,
                      state='awaiting_approval', provider=self.provider.name)
            db.add(run)
            project.active_run, project.state = run.id, 'awaiting_approval'
            db.add(PlanRecord(project_id=project.id, version=project.plan_version, digest=plan.digest(),
                              output=plan.model_dump(), feedback='Human edited the custom API contract without inference.'))
            db.add(Event(project_id=project.id, run_id=run.id, agent='Planning',
                message='Planning validated human API/requirements edits. Fresh requirements/design approvals are required.',
                output={**plan.model_dump(), 'manual_custom_revision':{'previous_version':current.version,
                    'previous_digest':request.digest, 'inference':False}}))
            return run.id

    def resolve_clarifications(self, project_id, request):
        """Explicit human review only: no inference, changed semantics or reused approvals."""
        with self.lock, self.sessions.begin() as db:
            project = self._editable_project(db, project_id)
            if project.web_profile not in {'application','custom'} or project.state in ACTIVE or request.version != project.plan_version:
                raise Conflict('Clarification review requires an idle current general application plan')
            current = self._plan(db, project)
            pending = current.output.get('clarifications', [])
            answered = [answer.question for answer in request.answers]
            if not answered or len(set(answered)) != len(answered) or not set(answered) <= set(pending):
                raise Conflict('Answer each selected current question exactly once; refresh changed questions')
            spec = approved_application_spec(current.output) if project.web_profile == 'application' else None
            findings = plan_contract_findings(spec, current.output) if spec else plan_findings(current.output)
            if set(answered) & set(findings):
                raise Conflict('Edit the conflicting requirements or design before resolving their findings')
            plan = Plan.model_validate({**current.output, 'clarifications': list(dict.fromkeys(
                [q for q in pending if q not in answered] + findings))})
            if spec:
                compile_application(spec, plan.model_dump())
            assert_transition(project.state, 'planning')
            db.get(Run, project.active_run).state = 'superseded'
            project.plan_version += 1
            run = Run(id=uid(), project_id=project.id, plan_version=project.plan_version,
                      state='awaiting_approval', provider=self.provider.name)
            db.add(run)
            project.active_run, project.state = run.id, 'awaiting_approval'
            answers = [item.model_dump() for item in request.answers]
            feedback = 'Human review confirms answers match the existing requirements/design.\n' + '\n'.join(
                item['question'] + '\n' + item['answer'] for item in answers)
            db.add(PlanRecord(project_id=project.id, version=project.plan_version, digest=plan.digest(),
                              output=plan.model_dump(), feedback=feedback))
            db.add(Event(project_id=project.id, run_id=run.id, agent='Planning',
                         message='Planning recorded explicit human clarification review without inference. Fresh approvals are required.',
                         output={'clarification_answers': answers, 'plan': plan.model_dump()}))
            return run.id

    def approve(self, project_id, request):
        with self.lock, self.sessions.begin() as db:
            project = self._editable_project(db, project_id)
            plan = self._plan(db, project)
            self._check_custom_api(db,project,plan.output)
            if plan.output.get('clarifications'):
                raise Conflict('Resolve Planning clarification questions through a new revision before approval')
            if project.web_profile == 'custom' and plan_findings(plan.output):
                raise Conflict('Resolve custom API/storage design conflicts through a new plan revision before approval')
            if project.web_profile=='application' and plan_contract_findings(approved_application_spec(plan.output),plan.output):
                raise Conflict('Resolve requirement/design disagreements before approval')
            if request.version != plan.version or request.digest != plan.digest:
                raise Conflict("Plan version changed. Review and approve the current plan")
            if not request.requirements_approved or not request.design_approved:
                raise Conflict("Explicit approval of both requirements and design is required")
            if project.state != "awaiting_approval":
                raise Conflict("This workflow is not awaiting plan approval")
            if project.web_profile == 'application':
                compile_application(approved_application_spec(plan.output), plan.output)
            for stage in ("requirements", "design"):
                existing = db.scalar(
                    select(Approval).where(
                        Approval.project_id == project.id,
                        Approval.version == plan.version,
                        Approval.stage == stage,
                    )
                )
                if not existing:
                    db.add(
                        Approval(project_id=project.id, version=plan.version, digest=plan.digest, stage=stage)
                    )
            db.add(
                Event(
                    project_id=project.id,
                    run_id=project.active_run,
                    agent="Controller",
                    message=f"Human approved requirements and design for plan version {plan.version}.",
                )
            )

    def review_browser_source(self, project_id, request):
        with self.lock, self.sessions.begin() as db:
            project = self._editable_project(db, project_id)
            if project.web_profile != 'custom' or project.state != 'completed' or request.version != project.plan_version or request.run_id != project.active_run:
                raise Conflict('Browser source review requires the current completed custom build')
            approved = self._approved(db, project)
            run = db.get(Run, project.active_run)
            quality = db.scalar(select(QualityRecord).where(QualityRecord.run_id == run.id, QualityRecord.attempt == run.repairs))
            if not quality or quality.result.get('status') != 'passed' or not quality.result.get('executed'):
                raise Conflict('Executed passing checks are required before browser source review')
            files = list(db.scalars(select(Artifact).where(Artifact.run_id == run.id, Artifact.attempt == run.repairs)))
            records = [{'path':file.path,'sha256':file.sha256} for file in files]
            if fingerprint(records) != request.digest:
                raise Conflict('Source changed; inspect the current files before reviewing')
            self.store.archive(run.id, run.repairs, records)
            try:
                validate_sources([SourceFile(path=file.path,content=self.store.read(
                    run.id,run.repairs,file.path,expected_sha256=file.sha256)) for file in files],plan=approved.model_dump())
            except ProviderError as error:
                raise Conflict(str(error)) from None
            db.add(Event(project_id=project.id, run_id=run.id, agent='Controller',
                         message='Human explicitly reviewed tested AI-authored browser source for the isolated preview.',
                         output={'browser_source_review':{'digest':request.digest,'version':request.version,'attempt':run.repairs,'reviewed':True}}))
            return {'reviewed':True,'digest':request.digest}

    def record_browser_evidence(self, project_id, request, evidence_key, *, workspace_runner=False):
        """Record a browser result and its origin without changing build status or approvals."""
        with self.lock, self.sessions.begin() as db:
            project = self._editable_project(db, project_id)
            run = db.get(Run, project.active_run)
            files = db.scalars(select(Artifact).where(Artifact.run_id == run.id, Artifact.attempt == run.repairs))
            digest = fingerprint([{'path':file.path,'sha256':file.sha256} for file in files])
            reviewed = any(event.output.get('browser_source_review', {}).get('reviewed')
                           and event.output['browser_source_review'].get('digest') == digest
                           for event in db.scalars(select(Event).where(Event.run_id == run.id)))
            if (project.state != 'completed' or project.active_run != request.run_id
                    or not reviewed or digest != request.digest):
                raise Conflict('Browser evidence requires the current reviewed source')
            if (evidence_key == 'list_browser_evidence'
                    and browser_scenario(self._plan(db, project).output) == 'create_list'
                    and request.mode != 'create_list'):
                raise Conflict('This build requires browser evidence from its approved plan')
            if (request.status == 'passed') != (request.check == 'all'):
                raise Conflict('Browser evidence status does not match the reported check')
            db.add(Event(project_id=project_id, run_id=request.run_id, agent='Controller',
                         message='Local browser check reported.',
                         output={evidence_key: request.model_dump(),
                                 'browser_check_origin': 'workspace_chromium' if workspace_runner else 'external_report'}))
            return {'recorded':True}

    def queue(self, project_id, *, checkpoint=None, dispatch=False):
        with self.lock, self.sessions.begin() as db:
            project = self._editable_project(db, project_id)
            self._approved(db, project, checkpoint=checkpoint)
            run = db.get(Run, project.active_run)
            if run.provider != self.provider.name:
                raise Conflict(
                    "Provider mode changed. Request and approve a new plan version before building"
                )
            if project.state in {"queued", "generating", "testing", "repairing", "documenting", "completed"}:
                return run.id, False
            if project.state not in {"awaiting_approval", "blocked"}:
                raise Conflict("Request and approve a new plan version before starting another build")
            has_source = db.scalar(select(Artifact.id).where(
                Artifact.run_id == run.id, Artifact.attempt == run.repairs)) is not None
            acceptance_retry = project.state == 'blocked' and has_source
            if acceptance_retry:
                self._acceptance_retry_checkpoint(db, project, run)
            if project.web_profile=='custom':
                if project.state == 'blocked' and self._uses_custom_api(db, project.id) and not has_source:
                    self._backend_retry_checkpoint(db, project, run)
                elif not acceptance_retry:
                    self._custom_allowance(db,2 if has_source else 7)
            if project.state == "blocked" and run.id in self.pending:
                raise Conflict("The previous sandbox check is finishing. Retry in a moment")
            assert_transition(project.state, "queued")
            run.state = project.state = "queued"
            run.error = ""
            db.add(Event(project_id=project.id, run_id=run.id, agent="Controller", message="Build queued."))
            if dispatch:
                self._dispatch_before_commit(db, run.id)
            return run.id, True

    def _custom_allowance(self, db, required):
        if self.provider.name=='mock':
            return
        local=self.provider.name=='ollama'
        used=db.scalar(select(func.count()).select_from(ProviderCall).where(
            ProviderCall.provider=='ollama' if local else ProviderCall.provider.notin_(['mock','ollama'])))
        limit=self.settings.local_call_limit if local else self.settings.live_call_limit
        if max(0,limit-used)<required:
            raise Conflict(f'Custom operation needs at least {required} remaining model attempts before retries/repairs. Review usage; no request was sent and no limit was changed.')
        mine=self._owner_usage(db)
        if mine is not None and self.settings.user_call_limit-mine<required:
            raise Conflict(f'Your account needs at least {required} remaining AI attempts for this operation. No request was sent.')

    def queue_frontend(self, project_id, request, *, dispatch=False):
        """One explicit source-only recovery from a verified passed backend, never a new approval."""
        with self.lock,self.sessions.begin() as db:
            project=self._editable_project(db,project_id)
            self._approved(db,project)
            run=db.get(Run,project.active_run)
            plan=self._plan(db,project)
            if (request.run_id!=run.id or request.version!=project.plan_version or request.digest!=plan.digest
                    or run.id in self.pending or run.state!='needs_review'):
                raise Conflict('Frontend recovery requires an idle current run and matching approved version/digest')
            used=db.scalar(select(func.count()).select_from(Event).where(
                Event.run_id==run.id,Event.message=='Explicit frontend-only source recovery requested.'))
            if used:
                raise Conflict('One frontend source recovery already used; review a new plan version')
            self._frontend_retry_checkpoint(db,project,run)
            ready,_=self.sandbox.readiness()
            if not ready:
                raise Conflict('Restore the isolated Docker sandbox before requesting frontend recovery')
            self._custom_allowance(db,5)
            assert_transition(run.state,'queued')
            run.state=project.state='queued'
            run.error=''
            db.add(Event(project_id=project.id,run_id=run.id,agent='Controller',
                         message='Explicit frontend-only source recovery requested.',
                         output={'frontend_retry':{'run_id':run.id,'version':run.plan_version,
                             'digest':plan.digest,'checkpoint_attempt':300+run.repairs,
                             'acceptance':False},'review_note':request.review_note}))
            if dispatch:
                self._dispatch_before_commit(db, run.id)
            return run.id,True

    def _reviewed_guide_checkpoint(self, run, plan_digest, result, records):
        report = result.get('defect_report', {})
        if (not isinstance(report, dict) or report.get('run_id') != run.id or report.get('attempt') != run.repairs
                or report.get('status') != 'passed' or report.get('executed') is not True
                or report.get('artifacts') != sorted(records, key=lambda record: record['path'])):
            raise Conflict('Reviewed guide recovery requires the original tested file hashes and passing evidence.')
        return {'plan_digest': plan_digest, 'attempt': run.repairs, 'source_digest': fingerprint(records)}

    def queue_documentation(self, project_id, *, checkpoint=None, use_reviewed_guides=False, dispatch=False):
        """Explicit recovery of guides only; never regenerate or change tested source."""
        with self.lock, self.sessions.begin() as db:
            project = self._editable_project(db, project_id)
            self._approved(db, project, checkpoint=checkpoint)
            run = db.get(Run, project.active_run)
            if use_reviewed_guides and (project.web_profile != 'application' or checkpoint is None):
                raise Conflict('Reviewed guide recovery requires the exact selected plan for a general web application.')
            if project.web_profile=='custom':
                self._custom_allowance(db,2)
            if run.provider != self.provider.name or run.id in self.pending or run.state != "needs_review":
                raise Conflict("Documentation recovery requires an idle reviewed run with the same provider")
            quality = db.scalar(select(QualityRecord).where(
                QualityRecord.run_id == run.id, QualityRecord.attempt == run.repairs))
            if not quality or quality.result.get("status") != "passed" or not quality.result.get("executed"):
                raise Conflict("Executed passing tests are required; failed code cannot resume documentation")
            artifacts = list(db.scalars(select(Artifact).where(Artifact.run_id == run.id)))
            if any(a.attempt >= run.repairs + 100 for a in artifacts):
                raise Conflict("An existing documentation checkpoint needs a new plan version")
            records = [{"path": a.path, "sha256": a.sha256} for a in artifacts if a.attempt == run.repairs]
            if not records:
                raise Conflict("Tested source checkpoint is missing; restore it before preparing guides")
            self.store.archive(run.id, run.repairs, records)
            recovery = {}
            if use_reviewed_guides:
                recovery['reviewed_guide_checkpoint'] = self._reviewed_guide_checkpoint(
                    run, checkpoint.digest, quality.result, records)
            recoveries = db.scalar(select(func.count()).select_from(Event).where(
                Event.run_id == run.id, Event.message == self.DOCUMENTATION_RECOVERY_EVENT))
            if recoveries >= self.DOCUMENTATION_RECOVERY_LIMIT:
                raise Conflict("Two documentation recoveries used; request a new plan version")
            run.state = project.state = "documenting"
            run.error = ""
            db.add(Event(project_id=project.id, run_id=run.id, agent="Controller",
                         message=self.DOCUMENTATION_RECOVERY_EVENT, output=recovery))
            if dispatch:
                self._dispatch_before_commit(db, run.id, documentation=True)
            return run.id

    def review_guided_documentation(self, project_id):
        from app.web_blueprints import reviewed_guides
        with self.lock, self.sessions.begin() as db:
            project = self._editable_project(db, project_id)
            plan = self._approved(db, project)
            run = db.get(Run, project.active_run)
            if run.state != 'completed':
                raise Conflict('Guide review requires a completed current run')
            artifacts = list(db.scalars(select(Artifact).where(Artifact.run_id == run.id)))
            if any(a.attempt == run.repairs + 101 for a in artifacts):
                return run.id
            sources = [a for a in artifacts if a.attempt == run.repairs]
            self.store.archive(run.id, run.repairs, [{'path':a.path,'sha256':a.sha256} for a in sources])
            quality = db.scalar(select(QualityRecord).where(QualityRecord.run_id == run.id, QualityRecord.attempt == run.repairs))
            if not quality or quality.result.get('status') != 'passed' or not quality.result.get('executed'):
                raise Conflict('Executed passing checks are required for guide review')
            context = {'plan':plan.model_dump(), 'quality':quality.result, 'provider':run.provider,
                       'files':[{'path':a.path,'content':self.store.read(run.id,run.repairs,a.path)} for a in sources]}
            guides = reviewed_guides(context)
            records = self.store.write(run.id, run.repairs + 101, [
                SourceFile(path='USER_GUIDE.md',content=guides.user_guide),
                SourceFile(path='DEVELOPER_GUIDE.md',content=guides.developer_guide),
                SourceFile(path='QUALITY.json',content=json.dumps(quality.result,indent=2)),
                SourceFile(path='APPROVED_PLAN.json',content=json.dumps(plan.model_dump(),indent=2))])
            db.add_all([Artifact(run_id=run.id,attempt=run.repairs+101,**r) for r in records])
            db.add(Event(project_id=project.id,run_id=run.id,agent='Quality',
                         message='Guides reviewed against tested scaffold; corrected checkpoint supersedes the preserved model draft.'))
            return run.id

    def _dispatch_before_commit(self, db, run_id, *, planning=False, documentation=False):
        """Called under the service lock as the final step of a workflow request."""
        if run_id in self.pending:
            raise Conflict("The previous workflow is finishing. Retry in a moment.")
        committed = Future()
        owner_key = self._owner.get()

        def run_after_commit():
            if committed.result():
                with self.as_owner(owner_key):
                    self._job(run_id, planning, documentation)

        try:
            try:
                self.executor.submit(run_after_commit)
            except RuntimeError:
                raise WorkerUnavailable("The workflow could not start. Please retry in a moment.") from None
            db.commit()
            self.pending.add(run_id)
        except BaseException:
            # Even if the executor queued a callback before raising, it cannot run the job.
            committed.set_result(False)
            raise
        committed.set_result(True)

    def _job(self, run_id, planning, documentation=False):
        try:
            if documentation:
                try:
                    self.document(run_id)
                except Exception as error:
                    self.fail(run_id, error)
            elif planning:
                self.make_plan(run_id)
            else:
                self.execute(run_id)
        finally:
            with self.lock:
                self.pending.discard(run_id)

    def _call(self, project_id):
        def call(agent, stage, schema, context, prompt):
            prompt, expertise = registry().augment(agent, stage, context, prompt)
            cloud = self.provider.name not in {"mock", "ollama"}
            if self.provider.name != "mock":
                if cloud and paused(self.settings.live_control_path):
                    raise ProviderError("Live calls are paused locally. Resolve billing and explicitly resume the experiment.")
                live_messages(schema, context, prompt, self.settings.live_input_max_bytes)
            attempts = 1 if self.provider.name == "mock" else self.settings.provider_retries + 1
            last_error = ProviderError("Provider request failed; review configuration before a new plan.")
            attempt_context = context
            for attempt in range(attempts):
                if cloud and paused(self.settings.live_control_path):
                    raise ProviderError("Live calls are paused locally. Resolve billing and explicitly resume the experiment.")
                if attempt and self.provider.name != 'mock':
                    live_messages(schema, attempt_context, prompt, self.settings.live_input_max_bytes)
                with self.sessions.begin() as db:
                    if self.provider.name != "mock":
                        if cloud and not self.settings.openai_api_key:
                            raise ProviderError("Set OPENAI_API_KEY outside Git to enable live model calls.")
                        spent = db.scalar(
                            select(func.count())
                            .select_from(ProviderCall)
                            .where(ProviderCall.provider.notin_(["mock", "ollama"]) if cloud
                                   else ProviderCall.provider == "ollama")
                        )
                        limit = self.settings.live_call_limit if cloud else self.settings.local_call_limit
                        if spent >= limit:
                            detail = ("Live call budget exhausted or disabled. Set an agreed LIVE_CALL_LIMIT." if cloud
                                      else "Local model attempt limit exhausted or disabled. Review LOCAL_CALL_LIMIT.")
                            if attempt:
                                detail += " Previous attempt: " + str(last_error)
                            raise ProviderError(detail)
                        mine = self._owner_usage(db)
                        if mine is not None and mine >= self.settings.user_call_limit:
                            raise ProviderError("Your account has used its AI attempt allowance. "
                                                "Ask the team administrator to review it.")
                    record = ProviderCall(
                        id=uid(),
                        project_id=project_id,
                        agent=agent,
                        provider=self.provider.name,
                        model=self.provider.model,
                        outcome="reserved",
                    )
                    db.add(record)
                    call_id = record.id
                    project = db.get(Project, project_id)
                    if self.provider.name == 'ollama':
                        expertise['inference_options'] = {
                            'reasoning_requested': self.settings.ollama_reasoning and self.provider.model.startswith('qwen3')
                                and stage in LOCAL_REASONING_STAGES,
                            'configured_cpu_threads': self.settings.ollama_cpu_threads,
                            'context_limit': self.settings.ollama_context_tokens,
                            'note': 'Configuration only; not measured device utilization. No reasoning trace retained.',
                        }
                    db.add(Event(project_id=project_id, run_id=project.active_run, agent=agent,
                                 message="Reviewed expertise selected for " + stage + ".",
                                 output={"expertise": expertise, "call_id": call_id}))
                try:
                    started = perf_counter()
                    tokens = 0
                    value, tokens = self.provider.complete(stage, schema, attempt_context, prompt)
                    if stage in {'application_design', 'application_design_correction'}:
                        value = repair_generated_traces(value)
                    if stage in {'planning', 'custom_api_design'} and issubclass(schema, (APIPlan, CustomAPI)):
                        value = repair_generated_api(schema, value)
                    output = (
                        schema.model_validate_json(value)
                        if isinstance(value, str)
                        else schema.model_validate(value)
                    )
                    latency = int((perf_counter() - started) * 1000)
                    with self.sessions.begin() as db:
                        record = db.get(ProviderCall, call_id)
                        record.tokens, record.latency_ms, record.outcome = tokens, latency, "validated"
                        if stage in {'custom_api_design','custom_api_routes','custom_api_cases'} or stage == 'planning' and context.get('custom_planning') in {'staged','constrained'}:
                            project = db.get(Project,project_id)
                            db.add(Event(project_id=project_id,run_id=project.active_run,agent='Planning',
                                message='Validated internal Planning checkpoint; it is not an approved complete plan.',
                                output={'planning_checkpoint':{'stage':stage,'complete_plan':False,
                                    'validated':True,'call_id':call_id,'output':output.model_dump(by_alias=True)}}))
                        if stage == "planning_review":
                            project = db.get(Project, project_id)
                            db.add(Event(project_id=project_id, run_id=project.active_run, agent=agent,
                                         message="Planning reviewed the design and clarification evidence.",
                                         output={"planning_review": output.model_dump()}))
                        if stage=='custom_quality_review':
                            project=db.get(Project,project_id)
                            normalized=separate_pending_browser_checks(output)
                            checklist_deduplicated=normalized is not output
                            output=normalized
                            review=output.model_dump()
                            review['blockers']=[redact(item)[:1000] for item in review['blockers']]
                            review['pending_browser_checks']=[redact(item)[:1000] for item in review.get('pending_browser_checks',[])]
                            db.add(Event(project_id=project_id,run_id=project.active_run,agent='Quality',
                                message='Quality recorded its source and guide consistency review; browser approval remains human.',
                                output={'custom_quality_review':{**review,'browser_approval':False,
                                    **({'pending_checklist_deduplicated':True} if checklist_deduplicated else {})}}))
                    return output
                except Exception as error:
                    with self.sessions.begin() as db:
                        record = db.get(ProviderCall, call_id)
                        record.outcome, record.tokens = "failed", max(tokens, error.tokens if isinstance(error, ProviderError) else 0)
                        record.latency_ms = int((perf_counter() - started) * 1000)
                    if isinstance(error, ProviderError):
                        last_error = error
                        if str(error).startswith('Local model completion limit reached'):
                            # Repeating the identical request would repeat the same runaway answer.
                            attempt_context = {**context, 'retry_note': 'The previous answer was cut off at the length limit. '
                                               'Answer compactly, without repeating any item or value.'}
                    elif isinstance(error, ValidationError):
                        findings = validation_feedback(error) or source_validation_feedback(error,schema)
                        if not findings and stage in {'application_design', 'application_design_correction'}:
                            findings = application_validation_feedback(error)
                        if findings:
                            attempt_context = {**context, 'validation_feedback': findings}
                        last_error = ProviderError(
                            "Provider returned invalid JSON or schema output. No output was accepted; request a revised plan."
                            + (" Validation review: " + "; ".join(findings) if findings else ""),
                            retryable=True,
                        )
                    else:
                        last_error = provider_failure(error)
                    if not last_error.retryable:
                        break
                    if attempt + 1 < attempts:
                        sleep(last_error.retry_delay_seconds)
            raise last_error

        return call

    def _build_strategy(self, project):
        if project.kind == 'web' and project.web_profile == 'custom':
            return 'custom'
        if project.kind == 'web' and project.web_profile == 'application':
            return 'application'
        if project.kind == 'web' and project.web_profile == 'storefront':
            return 'storefront'
        return 'guided' if project.kind == 'web' and self.provider.name != 'mock' and self.settings.web_build_mode == 'guided' else 'direct'

    def make_plan(self, run_id):
        try:
            with self.sessions() as db:
                run = db.get(Run, run_id)
                if run.state != "planning":
                    return
                project = db.get(Project, run.project_id)
                feedback = db.scalar(
                    select(Event)
                    .where(Event.run_id == run_id, Event.agent == "Planning")
                    .order_by(Event.created_at.desc())
                )
                context = {
                    "idea": project.idea,
                    'custom_api_contract':self._uses_custom_api(db,project.id),
                    'custom_planning':self._custom_planning_mode(db,project.id),
                    "kind": project.kind,
                    "feedback": feedback.output.get("feedback", ""),
                    "build_strategy": self._build_strategy(project),
                }
                earlier = (Project.idea == project.idea, Project.kind == project.kind,
                           Project.web_profile == project.web_profile,
                           or_(Project.created_at < project.created_at,
                               (Project.created_at == project.created_at) & (Project.id < project.id)))
                context["brief_occurrence"] = db.scalar(select(func.count(Project.id)).where(*earlier))
                if context["brief_occurrence"] and self.provider.name != "mock" and run.plan_version == 1:
                    previous = db.scalars(select(PlanRecord).join(Project, Project.id == PlanRecord.project_id)
                                          .where(*earlier, PlanRecord.version == 1)
                                          .order_by(Project.created_at.desc(), Project.id.desc()).limit(8))
                    context["previous_concepts"] = [
                        {"title": item.output["title"], "summary": item.output["summary"][:320]}
                        for item in previous]
                prior = list(db.scalars(select(PlanRecord).where(
                    PlanRecord.project_id == project.id, PlanRecord.version < run.plan_version
                ).order_by(PlanRecord.version.desc()).limit(3)))
                if prior:
                    context['previous_plan'] = prior[0].output
                    context['revision_history'] = [{'version':item.version,'feedback':item.feedback}
                                                   for item in reversed(prior) if item.feedback]
            plan = self.planning.execute(self._call(project.id), context)
            if plan.kind != project.kind:
                raise Conflict("Planning returned a different prototype type. Request a corrected plan")
            with self.lock, self.sessions.begin() as db:
                project = self._project(db, project.id)
                run = db.get(Run, run_id)
                if project.active_run != run_id or run.state != "planning":
                    raise Conflict("Planning checkpoint became obsolete")
                assert_transition(project.state, "awaiting_approval")
                db.add(
                    PlanRecord(
                        project_id=project.id,
                        version=run.plan_version,
                        digest=plan.digest(),
                        output=plan.model_dump(),
                        feedback=context["feedback"],
                    )
                )
                project.state = run.state = "awaiting_approval"
                db.add(
                    Event(
                        project_id=project.id,
                        run_id=run.id,
                        agent="Planning",
                        message="Requirements and design are ready for human review.",
                        output=plan.model_dump(),
                    )
                )
        except Exception as error:
            self.fail(run_id, error)

    def fail(self, run_id, error):
        # Never serialize arbitrary provider/DB exception strings (they can contain credentials).
        message = (
            str(error)
            if isinstance(error, (Conflict, ProviderError, ArtifactValidationError, ArtifactIntegrityError))
            else (
                "Workflow stopped safely due to invalid output or an infrastructure error. "
                "Review persisted evidence and request a new plan version."
            )
        )
        with self.lock, self.sessions.begin() as db:
            run = db.get(Run, run_id)
            if run is None:
                return
            project = self._project(db, run.project_id)
            run.state = "needs_review"
            run.error = message
            if project.active_run == run.id:
                project.state = "needs_review"
            db.add(Event(project_id=project.id, run_id=run.id, agent="Controller", message=message))

    def execute(self, run_id):
        try:
            with self.sessions() as db:
                run = db.get(Run, run_id)
                if run.state != "queued":
                    return
                project = db.get(Project, run.project_id)
                self._approved(db, project)
                resume = (
                    db.scalar(select(func.count()).select_from(Artifact).where(
                        Artifact.run_id == run.id, Artifact.attempt == run.repairs)) > 0
                )
            self.graph.invoke(
                {"run_id": run_id, "outcome": "", "resume_tests": resume}, {"recursion_limit": 12}
            )
        except Exception as error:
            self.fail(run_id, error)

    def _move(self, db, run, project, state, agent, message):
        assert_transition(run.state, state)
        if project.active_run != run.id or project.plan_version != run.plan_version:
            raise Conflict("Run is not bound to the current approved plan version")
        run.state = project.state = state
        run.updated_at = now()
        db.add(Event(project_id=project.id, run_id=run.id, agent=agent, message=message))

    def generate(self, run_id):
        with self.sessions.begin() as db:
            run = db.get(Run, run_id)
            project = self._project(db, run.project_id)
            plan = self._approved(db, project)
            backend_retry = None
            frontend_retry = None
            if run.state == 'queued' and self._uses_custom_api(db, project.id):
                requested_frontend=db.scalar(select(Event).where(Event.run_id==run.id,
                    Event.message=='Explicit frontend-only source recovery requested.'))
                if requested_frontend:
                    frontend_retry=self._frontend_retry_checkpoint(db,project,run)
                previous_backend = self._latest_backend_check(db, run.id)
                if not frontend_retry and previous_backend and previous_backend.get('status') == 'blocked':
                    backend_retry = self._backend_retry_checkpoint(db, project, run)
            repairing = run.state == "testing"
            if repairing:
                if run.repairs >= 2:
                    raise Conflict("Two repair cycles have already been used")
                run.repairs += 1
            self._move(
                db,
                run,
                project,
                "repairing" if repairing else "generating",
                "Development",
                f"Generating approved files; repair attempt {run.repairs} of 2.",
            )
            previous = db.scalar(
                select(QualityRecord)
                .where(QualityRecord.run_id == run.id)
                .order_by(QualityRecord.attempt.desc())
            )
            attempt = run.repairs
            context = {
                "plan": plan.model_dump(),
                "repair_attempt": attempt,
                "quality": previous.result if previous else None,
                "current_files": [],
                "build_strategy": self._build_strategy(project),
                "custom_planning": self._custom_planning_mode(db, project.id),
            }
            if backend_retry:
                context['backend_retry'] = backend_retry
            if frontend_retry:
                context['frontend_retry'] = frontend_retry
                context['frontend_recovery_review'] = {
                    'scope':'diagnostic_only_not_requirement_changes',
                    'review_note':redact(requested_frontend.output.get('review_note',''))[:1000],
                    'backend_and_tests':'Verified passed checkpoint; every byte must remain unchanged.'}
            if repairing:
                prior_files=list(db.scalars(select(Artifact).where(Artifact.run_id==run.id,Artifact.attempt==attempt-1)))
                self.store.archive(run.id,attempt-1,[{'path':a.path,'sha256':a.sha256} for a in prior_files])
                context["current_files"] = [
                    {"path": a.path, "content": self.store.read(run.id, attempt - 1, a.path)}
                    for a in prior_files
                ]
        try:
            if context['build_strategy']=='custom' and self._custom_api_enabled(project.id):
                output=self._generate_custom_api(project.id,run_id,context)
                attempt=context['repair_attempt']
                if output is None:
                    return {'outcome': 'blocked'}
            else:
                output = self.development.execute(self._call(project.id), context)
        except RejectedSource as error:
            self._retain_rejected_custom(project.id, run_id, context['repair_attempt'], error.files)
            raise
        if context['build_strategy'] == 'custom' and not self._custom_api_enabled(project.id):
            try:
                output = self.quality.prepare_custom_tests(self._call(project.id), context, output)
            except ProviderError:
                self._retain_rejected_custom(project.id, run_id, attempt, output.files)
                raise
        validate_code(output, {r.id for r in plan.requirements})
        records = self.store.write(run_id, attempt, output.files)
        with self.sessions.begin() as db:
            db.add_all([Artifact(run_id=run_id, attempt=attempt, **record) for record in records])
            if context.get('frontend_interaction_evidence'):
                db.add(Event(project_id=project.id,run_id=run_id,agent='Development',
                    message='Typed result interactions compiled from Development data; browser verification remains pending.',
                    output={'frontend_interaction':{**context['frontend_interaction_evidence'],
                            'attempt':attempt,'plan_version':run.plan_version,'plan_digest':plan.digest()}}))
            db.add(
                Event(
                    project_id=project.id,
                    run_id=run_id,
                    agent="Development",
                    message=("AI-selected blueprint compiled through the reviewed web scaffold." if context["build_strategy"] in {'guided','storefront','application'}
                             else "Generated files saved as an immutable checkpoint."),
                    output={**output.model_dump(), "build_strategy": context["build_strategy"]},
                )
            )
        return {"outcome": "generated"}

    def _custom_api_enabled(self,project_id):
        with self.sessions() as db:
            return self._uses_custom_api(db,project_id)

    def _latest_backend_check(self, db, run_id):
        for event in db.scalars(select(Event).where(Event.run_id == run_id, Event.agent == 'Quality')
                                .order_by(Event.created_at.desc(), Event.id.desc())):
            if 'backend_quality' in event.output:
                return event.output['backend_quality']
        return None

    def _backend_retry_checkpoint(self, db, project, run):
        """Only explicit, current unexecuted blocks may reuse a backend-only checkpoint."""
        check = self._latest_backend_check(db, run.id)
        plan = self._plan(db, project)
        if (run.state not in {'blocked', 'queued'} or project.active_run != run.id
                or project.plan_version != run.plan_version or not 0 <= run.repairs <= 2 or run.provider != self.provider.name
                or not check or check.get('status') != 'blocked' or check.get('executed') is not False
                or check.get('retryable_backend') is not True or check.get('scope') != 'backend_only'
                or check.get('attempt') != run.repairs or check.get('checkpoint_attempt') != 300 + run.repairs
                or check.get('plan_version') != run.plan_version or check.get('plan_digest') != plan.digest):
            raise Conflict('Backend recovery requires a current verified infrastructure block; review and approve a new plan.')
        if db.scalar(select(Artifact.id).where(Artifact.run_id == run.id, Artifact.attempt == run.repairs)):
            raise Conflict('Backend recovery cannot replace an accepted source checkpoint')
        records = check.get('files', [])
        self._verify_quality_checkpoint(run.id, 300 + run.repairs, records)
        files = [SourceFile(path=r['path'], content=self.store.read(
            run.id, 300 + run.repairs, r['path'], expected_sha256=r['sha256'])) for r in records]
        output = CodeOutput(files=files, requirement_ids=[r['id'] for r in plan.output['requirements']])
        validate_code(output, set(output.requirement_ids))
        return output, records

    def _frontend_retry_checkpoint(self, db, project, run):
        """Verify passed evidence and exact bytes before reusing backend code or independent tests."""
        from app.custom_v2 import base_files
        check=self._latest_backend_check(db,run.id)
        plan=self._plan(db,project)
        if (project.web_profile!='custom' or not self._uses_custom_api(db,project.id)
                or project.active_run!=run.id or run.project_id!=project.id or run.provider!=self.provider.name
                or run.state not in {'needs_review','queued'} or not 0<=run.repairs<=2
                or project.plan_version!=run.plan_version or not check
                or check.get('status')!='passed' or check.get('executed') is not True
                or check.get('scope')!='backend_only' or check.get('attempt')!=run.repairs
                or check.get('checkpoint_attempt')!=300+run.repairs
                or check.get('plan_version')!=run.plan_version or check.get('plan_digest')!=plan.digest):
            raise Conflict('Frontend recovery requires the current executed passing backend checkpoint')
        if db.scalar(select(Artifact.id).where(Artifact.run_id==run.id)):
            raise Conflict('Frontend recovery cannot replace an accepted source or guide checkpoint')
        rejected=[event.output['rejected_source'] for event in db.scalars(select(Event).where(
            Event.run_id==run.id,Event.agent=='Controller')) if 'rejected_source' in event.output]
        retained_frontend=any(item.get('checkpoint_attempt')==200+run.repairs and
                              any(record.get('path','').startswith('static/') for record in item.get('files',[]))
                              for item in rejected)
        # A provider can fail transport before any frontend draft is accepted or quarantined.
        # The controller-owned phase event plus the fully revalidated passing backend also permits one retry.
        frontend_phase=db.scalar(select(Event.id).where(Event.run_id==run.id,Event.agent=='Development',
            Event.message=='Backend checks passed; generating UI against the approved API.').limit(1))
        if not retained_frontend and not frontend_phase:
            raise Conflict('Frontend recovery requires retained frontend drafts or the verified frontend-generation phase')
        if run.state=='queued':
            retries=[event.output.get('frontend_retry',{}) for event in db.scalars(select(Event).where(
                Event.run_id==run.id,Event.message=='Explicit frontend-only source recovery requested.'))]
            expected={'run_id':run.id,'version':run.plan_version,'digest':plan.digest,
                      'checkpoint_attempt':300+run.repairs,'acceptance':False}
            if retries!=[expected]:
                raise Conflict('Frontend recovery request no longer matches the approved checkpoint')
        records=check.get('files',[])
        self._verify_quality_checkpoint(run.id,300+run.repairs,records)
        files=[SourceFile(path=r['path'],content=self.store.read(run.id,300+run.repairs,r['path'],
                  expected_sha256=r['sha256'])) for r in records]
        contents={file.path:file.content for file in files}
        trusted=base_files(plan.output)
        legacy={file.path:file.content for file in base_files(plan.output,diagnostics=False)}
        expected={file.path for file in trusted}|{'domain.py','tests/test_app.py'}
        if (len(contents)!=len(files) or set(contents)!=expected or
                any(contents[file.path] not in {file.content,legacy[file.path]} for file in trusted)):
            raise Conflict('Frontend recovery backend files differ from the approved API or trusted test envelope')
        output=CodeOutput(files=files,requirement_ids=[r['id'] for r in plan.output['requirements']])
        validate_code(output,set(output.requirement_ids))
        return output,records

    def _generate_custom_api(self,project_id,run_id,context):
        frontend_retry=context.pop('frontend_retry',None)
        if frontend_retry:
            output,records=frontend_retry
            self._verify_quality_checkpoint(run_id,300+context['repair_attempt'],records)
            ready,_=self.sandbox.readiness()
            if not ready:
                raise ProviderError('Frontend recovery sandbox is unavailable; no generation request was sent')
            frozen={file.path:file.content for file in output.files}
            context['_source_correction_used']=False
            result=self.development.custom_frontend(self._call(project_id),context,output)
            self._verify_quality_checkpoint(run_id,300+context['repair_attempt'],records)
            if any(next((file.content for file in result.files if file.path==path),None)!=content
                   for path,content in frozen.items()):
                raise ProviderError('Frontend recovery must preserve every passed backend and independent test byte')
            return result
        retry = context.pop('backend_retry', None)
        if not retry:
            ready,_=self.sandbox.readiness()
            if not ready:
                raise ProviderError('Custom backend sandbox is unavailable; no generation request was sent')
        call=self._call(project_id)
        independent=next((SourceFile(**f) for f in context.get('current_files',[]) if f['path']=='tests/test_app.py'),None)
        while True:
            context['_source_correction_used']=False
            attempt=context['repair_attempt']
            if retry:
                output, records = retry
                independent = next(f for f in output.files if f.path == 'tests/test_app.py')
                retry = None
            else:
                with self.sessions() as db:
                    self._custom_allowance(db,6 if independent else 7)
                output=self.development.custom_backend(call,context)
                try:
                    if independent:
                        output.files.append(independent)
                    else:
                        output=self.quality.custom_backend_tests(call,context,output)
                        independent=next(f for f in output.files if f.path=='tests/test_app.py')
                except ProviderError as error:
                    rejected=list(output.files)
                    cases=getattr(error,'rejected_quality_cases',None)
                    if cases:
                        rejected.append(SourceFile(path='REJECTED_QUALITY_CASES.json',content=json.dumps({
                            'classification':'rejected inert Quality data; not accepted tests', 'cases':cases},ensure_ascii=False)))
                    self._retain_rejected_custom(project_id,run_id,context['repair_attempt'],rejected)
                    raise
                records=self.store.write(run_id,300+attempt,output.files)
            self._verify_quality_checkpoint(run_id, 300 + attempt, records)
            with self.lock,self.sessions.begin() as db:
                run=db.get(Run,run_id)
                project=self._project(db,project_id)
                self._approved(db,project)
                self._move(db,run,project,'testing','Quality','Checking backend API before generating browser files.')
            result=self.quality.test(self.sandbox,self.store.directory(run_id,300+attempt),records)
            self._verify_quality_checkpoint(run_id, 300 + attempt, records)
            review=None
            failed_cases=[]
            if result.status=='failed' and result.executed:
                failed_cases=(approved_repair_cases(context['plan'],result.log)
                              +backend_repair_cases(independent.content,result.log))[:4]
            if result.status=='failed' and result.executed and attempt<2 and context.get('_oracle_reviews',0)<2:
                # Quality's own extra oracle may disagree with the implementation; at most two reviews per build.
                try:
                    review=review_disputed_oracle(call,context['plan'],
                        next(f.content for f in output.files if f.path=='tests/test_app.py'),result.log)
                except (ProviderError,ValueError):
                    review={'decision':'unavailable'}
                context['_oracle_reviews']=context.get('_oracle_reviews',0)+(review is not None)
            infrastructure_block = result.status == 'blocked' and not result.executed
            with self.lock,self.sessions.begin() as db:
                run=db.get(Run,run_id)
                project=self._project(db,project_id)
                self._approved(db,project)
                db.add(Event(project_id=project_id,run_id=run_id,agent='Quality',
                    message='Backend-only API check: '+result.status+'. Browser acceptance remains pending.',
                    output={'backend_quality':{'attempt':attempt,'checkpoint_attempt':300+attempt,
                        'files':records,'scope':'backend_only','browser_executed':False,
                        'failed_backend_cases':failed_cases,
                        'plan_version':run.plan_version,'plan_digest':self._plan(db,project).digest,
                        'retryable_backend':infrastructure_block,
                        **result.model_dump()}}))
                if infrastructure_block:
                    self._move(db,run,project,'blocked','Quality',
                               'Backend infrastructure blocked; restore Docker and explicitly retry this checkpoint.')
                    run.error = 'Backend checks did not execute. Retry isolated backend checks after restoring Docker.'
                    return None
                if review:
                    db.add(Event(project_id=project_id,run_id=run_id,agent='Quality',message=ORACLE_REVIEW[review['decision']],
                                 output={'oracle_review':{**{k:v for k,v in review.items() if k!='tests'},
                                                         'advisory_only':True,'tests_unchanged':True}}))
                # A model vote is diagnostic evidence, never permission to replace an accepted oracle.
                review_required=bool(review) and review['decision'] in {'oracle_error','unresolved','mixed'}
                if result.status=='passed' and result.executed:
                    self._move(db,run,project,'generating','Development','Backend checks passed; generating UI against the approved API.')
                elif result.status=='failed' and result.executed and run.repairs<2 and not review_required:
                    run.repairs+=1
                    context['repair_attempt']=run.repairs
                    context['quality']=result.model_dump()
                    context['quality']['failed_backend_cases']=failed_cases
                    if review and review.get('values'):
                        for verdict in ('implementation_defect',):
                            fields=', '.join(f"case {v['case']} {v['field']}" for v in review['values'] if v['verdict']==verdict)
                            if fields:
                                context['quality']['findings'].append({'severity':'info','message':ORACLE_REPAIR_NOTE[verdict].format(fields=fields)})
                    context['current_files']=[f.model_dump() for f in output.files]
                    self._move(db,run,project,'repairing','Development','Repairing backend defects before frontend work; shared two-repair limit applies.')
                halt=not (result.status=='passed' and result.executed) and not (result.status=='failed' and result.executed and context['repair_attempt']>attempt)
            if halt:
                if review_required:
                    raise ProviderError(ORACLE_HALT[review['decision']])
                raise ProviderError('Backend API tests did not pass within the shared repair/runtime limits; no frontend generation was allowed')
            with self.sessions() as db:
                self._custom_allowance(db,5 if result.status=='passed' else 6)
            if result.status=='passed' and result.executed:
                return self.development.custom_frontend(call,context,output)

    def _retain_rejected_custom(self, project_id, run_id, attempt, files):
        # Quarantine has NO Artifact DB records: recovery, ZIP, preview and tests cannot select it.
        # Path and credential scanning still apply. Never execute or import these draft files.
        with self.sessions() as db:
            frontend_retry=db.scalar(select(Event.id).where(Event.run_id==run_id,
                Event.message=='Explicit frontend-only source recovery requested.')) is not None
        checkpoint_attempt=(210 if frontend_retry else 200)+attempt
        try:
            records = self.store.write(run_id, checkpoint_attempt, files)
        except ValueError:
            records = []
        with self.sessions.begin() as db:
            db.add(Event(project_id=project_id,run_id=run_id,agent='Controller',
                         message='Rejected custom source retained for local engineering inspection only.' if records else
                                 'Rejected source could not be retained under artifact controls; no execution allowed.',
                         output={'rejected_source':{'checkpoint_attempt':checkpoint_attempt,'files':records,
                                                   'executable':False,'exported':False}}))

    def _verify_quality_checkpoint(self, run_id, attempt, records):
        if not records:
            raise Conflict("Tested source checkpoint is missing")
        # Reuse the same safe reads and SHA-256 checks as documentation and downloads.
        try:
            self.store.archive(run_id, attempt, records)
        except OSError:
            raise Conflict("Tested source checkpoint is missing or unreadable") from None
        directory = self.store.directory(run_id, attempt)
        entries = list(directory.rglob("*"))
        if any(path.is_symlink() for path in entries) or {
            path.relative_to(directory).as_posix() for path in entries if path.is_file()
        } != {record["path"] for record in records}:
            raise Conflict("Tested source checkpoint does not match its recorded files")

    def _acceptance_retry_checkpoint(self, db, project, run):
        quality = db.scalar(select(QualityRecord).where(
            QualityRecord.run_id == run.id, QualityRecord.attempt == run.repairs))
        if (run.state not in {'blocked', 'queued'} or project.active_run != run.id
                or project.plan_version != run.plan_version or not 0 <= run.repairs <= 2
                or not quality or quality.result.get('status') != 'blocked'
                or quality.result.get('executed') is not False):
            raise Conflict('Acceptance recovery requires a current unexecuted infrastructure block')
        records = [{'path': a.path, 'sha256': a.sha256} for a in db.scalars(select(Artifact).where(
            Artifact.run_id == run.id, Artifact.attempt == run.repairs))]
        self._verify_quality_checkpoint(run.id, run.repairs, records)

    def test(self, run_id):
        with self.sessions.begin() as db:
            run = db.get(Run, run_id)
            project = self._project(db, run.project_id)
            self._approved(db, project)
            attempt = run.repairs
            if run.state == 'queued' and db.scalar(select(QualityRecord.id).where(
                    QualityRecord.run_id == run.id, QualityRecord.attempt == attempt)):
                self._acceptance_retry_checkpoint(db, project, run)
            if run.state == "testing":
                existing = db.scalar(
                    select(QualityRecord).where(
                        QualityRecord.run_id == run_id,
                        QualityRecord.attempt == attempt,
                    )
                )
                if existing is not None:
                    raise Conflict("Quality result already recorded for this attempt")
                if project.active_run != run.id or project.plan_version != run.plan_version:
                    raise Conflict("Run is not bound to the current approved plan version")
            else:
                self._move(
                    db, run, project, "testing", "Quality",
                    "Checking generated files in an isolated sandbox."
                )
            artifact_rows = db.scalars(
                select(Artifact).where(
                    Artifact.run_id == run_id,
                    Artifact.attempt == attempt,
                )
            ).all()
            tested_artifacts = [
                {"path": row.path, "sha256": row.sha256}
                for row in artifact_rows
            ]
            self._verify_quality_checkpoint(run_id, attempt, tested_artifacts)
        result = self.quality.test(self.sandbox, self.store.directory(run_id, attempt), tested_artifacts)
        self._verify_quality_checkpoint(run_id, attempt, tested_artifacts)
        evidence=result.model_dump()
        evidence["defect_report"] = build_defect_report(
            evidence,
            run_id=run_id,
            attempt=attempt,
            artifacts=tested_artifacts,
        )
        if self._custom_api_enabled(project.id):
            evidence.update(scope='backend_and_static_source',browser_executed=False)
        with self.sessions.begin() as db:
            run = db.get(Run, run_id)
            project = self._project(db, run.project_id)
            # A blocked runtime can be retried at the same attempt without consuming a repair cycle.
            db.execute(
                delete(QualityRecord).where(QualityRecord.run_id == run_id, QualityRecord.attempt == attempt)
            )
            db.add(QualityRecord(run_id=run_id, attempt=attempt, result=evidence))
            db.add(
                Event(
                    project_id=project.id,
                    run_id=run.id,
                    agent="Quality",
                    message=f"Quality result: {result.status}; executed: {result.executed}.",
                    output=evidence,
                )
            )
            if result.status == "blocked":
                self._move(
                    db, run, project, "blocked", "Quality", "Sandbox unavailable; tests have not passed."
                )
                run.error = result.findings[0].message if result.findings else "Sandbox unavailable"
                return {"outcome": "blocked"}
            if result.status == "passed":
                return {"outcome": "passed"}
            if project.web_profile == 'application' and result.executed:
                message = (
                    'Reviewed runtime acceptance checks failed. Repeating generation would reproduce the same files. '
                    'Review the reported defect in the runtime, or revise and approve a new application plan.'
                )
                self._move(db, run, project, 'needs_review', 'Quality', message)
                run.error = message
                return {'outcome': 'needs_review'}
            if attempt >= 2:
                self._move(
                    db,
                    run,
                    project,
                    "needs_review",
                    "Quality",
                    "Two repairs exhausted; human review required.",
                )
                run.error = "Acceptance checks still fail after the initial build and two repair cycles."
                return {"outcome": "needs_review"}
            return {"outcome": "repair"}

    def document(self, run_id):
        with self.sessions.begin() as db:
            run = db.get(Run, run_id)
            project = self._project(db, run.project_id)
            plan = self._approved(db, project)
            quality = db.scalar(
                select(QualityRecord).where(
                    QualityRecord.run_id == run.id, QualityRecord.attempt == run.repairs
                )
            )
            reviewed_checkpoint = None
            if run.state == 'documenting':
                recovery = db.scalar(select(Event.output).where(
                    Event.run_id == run.id, Event.message == self.DOCUMENTATION_RECOVERY_EVENT,
                ).order_by(Event.created_at.desc(), Event.id.desc()).limit(1))
                reviewed_checkpoint = (recovery or {}).get('reviewed_guide_checkpoint')
            if run.state != "documenting":
                self._move(
                    db, run, project, "documenting", "Quality", "Passing checks verified; preparing final guides."
                )
            attempt = run.repairs
            artifacts = list(
                db.scalars(select(Artifact).where(Artifact.run_id == run.id, Artifact.attempt == attempt))
            )
            if not quality or quality.result.get('status') != 'passed' or not quality.result.get('executed'):
                raise Conflict('Documentation requires executed passing checks for the current attempt')
            if not artifacts:
                raise Conflict('Tested source checkpoint is missing')
            records = [{'path': a.path, 'sha256': a.sha256} for a in artifacts]
            self.store.archive(run_id, attempt, records)
            if reviewed_checkpoint is not None:
                selected = self._reviewed_guide_checkpoint(run, self._plan(db, project).digest, quality.result, records)
                if project.web_profile != 'application' or selected != reviewed_checkpoint:
                    raise Conflict('The tested application checkpoint changed after guide recovery was queued.')
            files = [{"path": a.path, "content": self.store.read(run_id, attempt, a.path, expected_sha256=a.sha256)}
                     for a in artifacts]
            prior_review=db.scalar(select(Event).where(Event.run_id==run.id,Event.agent=='Quality',
                Event.message=='Quality recorded its source and guide consistency review; browser approval remains human.')
                .order_by(Event.created_at.desc()).limit(1))
            previous_consistency_review=None
            if prior_review:
                review=prior_review.output.get('custom_quality_review',{})
                if not review.get('ready') or review.get('blockers'):
                    previous_consistency_review={
                        'scope':'diagnostic_only_recheck_against_unchanged_source',
                        'blockers':[redact(str(item))[:1000] for item in review.get('blockers',[])[:8]]}
        context = {
            "plan": plan.model_dump(),
            "quality": quality.result,
            "files": files,
            "provider": run.provider,
            "tested_checkpoint": {
                "source_digest": fingerprint(records), "attempt": attempt,
                "status": quality.result['status'], "executed": quality.result['executed'],
                "backend": quality.result.get('backend'), "exit_code": quality.result.get('exit_code'),
                "scope": quality.result.get('scope', 'isolated_tests'),
                "browser_executed": False,
            },
            **({'previous_consistency_review':previous_consistency_review} if previous_consistency_review else {}),
        }
        if reviewed_checkpoint is not None:
            try:
                guides = self.quality.review_application_guides(context)
            except (KeyError, ValueError):
                raise Conflict('The saved files do not match the exact reviewed application runtime for guide recovery.') from None
        else:
            guides = self.quality.document(self._call(project.id), context)
        # Documentation checkpoint is separate from immutable tested source.
        doc_attempt = attempt + 100
        records = self.store.write(
            run_id,
            doc_attempt,
            [
                SourceFile(path="USER_GUIDE.md", content=guides.user_guide),
                SourceFile(path="DEVELOPER_GUIDE.md", content=guides.developer_guide),
                SourceFile(path="QUALITY.json", content=json.dumps(quality.result, indent=2)),
                SourceFile(path="APPROVED_PLAN.json", content=json.dumps(plan.model_dump(), indent=2)),
            ],
        )
        with self.sessions.begin() as db:
            db.add_all([Artifact(run_id=run_id, attempt=doc_attempt, **record) for record in records])
            run = db.get(Run, run_id)
            project = self._project(db, run.project_id)
            if reviewed_checkpoint is not None:
                db.add(Event(project_id=project.id, run_id=run.id, agent='Quality',
                             message='Quality prepared the final guides from the exact tested application files.',
                             output={'guide_provenance': {'method': 'reviewed_application', 'model_calls': 0,
                                                          **reviewed_checkpoint}}))
            self._move(
                db,
                run,
                project,
                "completed",
                "Quality",
                "Tested source and final guides are ready to download.",
            )
        return {"outcome": "completed"}

    def provider_status(self):
        """Read existing evidence only; configured credentials do not imply a successful AI response."""
        with self.sessions() as db:
            local = self.provider.name == "ollama"
            used = db.scalar(select(func.count()).select_from(ProviderCall).where(
                ProviderCall.provider == "ollama" if local else ProviderCall.provider.notin_(["mock", "ollama"])))
            project_ids = select(Project.id).where(self._owner_filter())
            matching = (
                ProviderCall.provider == self.provider.name,
                ProviderCall.model == self.provider.model,
                ProviderCall.project_id.in_(project_ids),
            )
            succeeded = db.scalar(select(func.count()).select_from(ProviderCall).where(
                *matching, ProviderCall.outcome == "validated",
            ))
            latest = db.scalar(select(ProviderCall).where(*matching).order_by(
                ProviderCall.created_at.desc(), ProviderCall.id.desc(),
            ).limit(1))
            latest_active = bool(latest and db.get(Project, latest.project_id).state in ACTIVE)
            mine = self._owner_usage(db)
        limit = self.settings.local_call_limit if local else self.settings.live_call_limit
        remaining = max(0, limit - used)
        state, message = "unverified", "Live AI is configured; no validated response has been received for this model."
        if local:
            message = "Local model configured; no validated response has been received yet. No external AI request fees."
        if self.provider.name == "mock":
            state, message = "mock", "Deterministic fixture; no AI requests or provider charges."
        elif not local and paused(self.settings.live_control_path):
            state, message = "paused", "Live AI is paused while billing is resolved. Existing projects and files remain available."
        elif not local and not self.settings.openai_api_key.strip():
            state, message = "missing_key", "Add the API key locally; do not send it in chat."
        elif not limit:
            state, message = "disabled", "Model calls are disabled by the configured attempt limit."
        elif not remaining:
            state = "exhausted"
            message = ("The local experiment attempt limit is reached. Review the local ledger before adding a bounded batch. No cloud balance was consumed."
                       if local else "The live attempt limit is reached. Review usage before changing it.")
        elif latest and latest.outcome == "failed":
            state, message = "last_request_failed", "The latest AI attempt failed. Review its project error before trying again."
        elif latest and latest.outcome == "reserved":
            if latest_active:
                state, message = "in_progress", "An AI request is in progress; its result has not been validated."
            else:
                state, message = "interrupted", "A previous request was interrupted. Review its checkpoint; the reserved attempt still counts."
        elif succeeded:
            state, message = "response_received", "A validated AI response has been received; each generated project still needs approval and tests."
        if mine is not None and self.provider.name != "mock" and state in {"unverified", "last_request_failed", "response_received", "interrupted"}                 and mine >= self.settings.user_call_limit:
            state, message = "exhausted", "Your account has used its AI attempt allowance. Existing projects remain available."
        account = None if mine is None else {"attempts_used": mine, "attempt_limit": self.settings.user_call_limit,
                                             "attempts_remaining": max(0, self.settings.user_call_limit - mine)}
        return {
            "provider": self.provider.name, "model": self.provider.model, "state": state, "message": message,
            "account": account,
            "live_attempts_used": used, "live_attempt_limit": limit,
            "live_attempts_remaining": remaining,
            "validated_responses": succeeded if self.provider.name != "mock" else 0,
            "can_call": self.provider.name == "mock" or state in {"unverified", "last_request_failed", "response_received", "interrupted"},
            "paid_requests_sent_by_status": 0,
            "execution_mode": "local_model" if local else "mock" if self.provider.name == "mock" else "cloud",
            "request_elapsed_seconds": max(0, int((now() - latest.created_at).total_seconds()))
            if latest and latest.outcome == "reserved" and latest_active else None,
        }

    def update_project(self, project_id, request):
        with self.lock, self.sessions.begin() as db:
            project = self._project(db, project_id)
            changes = {}
            if "display_name" in request.model_fields_set and project.display_name != request.display_name:
                changes["display_name"] = request.display_name
            if request.archived is not None and project.archived != request.archived:
                if project.state in ACTIVE or project.active_run in self.pending:
                    raise Conflict("Wait for the active workflow to finish before archiving or restoring it")
                changes["archived"] = request.archived
            for field, value in changes.items():
                setattr(project, field, value)
            if changes:
                db.add(Event(project_id=project.id, run_id=project.active_run, agent="Controller",
                             message="Project organization updated; approved plan and files were preserved.",
                             output=changes))
        return self.snapshot(project_id)

    def list_projects(self, query="", kind=None, state=None, archived=False, offset=0, limit=100):
        with self.sessions() as db:
            statement = select(Project).where(
                self._owner_filter(), Project.archived == archived, Project.state != "deleted")
            if query:
                statement = statement.where(or_(Project.idea.contains(query, autoescape=True),
                                                Project.display_name.contains(query, autoescape=True)))
            if kind:
                statement = statement.where(Project.kind == kind)
            if state:
                statement = statement.where(Project.state == state)
            return [
                {
                    "id": p.id,
                    "idea": p.idea,
                    "display_name": p.display_name,
                    "archived": p.archived,
                    "kind": p.kind,
                    "state": p.state,
                    "created_at": p.created_at.isoformat() + "Z",
                }
                for p in db.scalars(statement.order_by(Project.created_at.desc(), Project.id.desc())
                                    .offset(offset).limit(limit))
            ]

    def delete_project(self, project_id):
        with self.lock:
            with self.sessions.begin() as db:
                project = self._project(db, project_id, include_deleted=True)
                runs = list(db.scalars(select(Run).where(Run.project_id == project_id)))
                run_ids = [run.id for run in runs]
                if project.state in ACTIVE or any(run.state in ACTIVE or run.id in self.pending for run in runs):
                    raise Conflict("Wait for the active workflow to finish before deleting this project")
                for model in (Artifact, QualityRecord):
                    db.execute(delete(model).where(model.run_id.in_(run_ids)))
                for model in (Approval, PlanRecord, Event):
                    db.execute(delete(model).where(model.project_id == project_id))
                for run in runs:
                    run.error = ""
                # Keep a redacted parent for provider usage accounting and retryable file cleanup.
                project.state = "deleted"
                project.idea = ""
                project.display_name = None
                project.active_run = None
            try:
                for run_id in run_ids:
                    self.store.remove_run(run_id)
            except (OSError, ValueError):
                raise Conflict("Project was removed from the workspace, but file cleanup failed. Retry deletion.") from None
            with self.sessions.begin() as db:
                db.execute(delete(Run).where(Run.project_id == project_id))
        return {"deleted": True}

    def snapshot(self, project_id, run_id=None):
        with self.sessions() as db:
            project = self._project(db, project_id)
            run = db.get(Run, run_id or project.active_run)
            if run is None or run.project_id != project.id:
                raise NotFound("Run was not found in this project")
            plan = db.scalar(
                select(PlanRecord).where(
                    PlanRecord.project_id == project.id, PlanRecord.version == run.plan_version
                )
            )
            approvals = list(
                db.scalars(
                    select(Approval).where(
                        Approval.project_id == project.id, Approval.version == run.plan_version
                    )
                )
            )
            runs = list(
                db.scalars(select(Run).where(Run.project_id == project.id).order_by(Run.plan_version))
            )
            plan_rows = list(db.scalars(select(PlanRecord).where(
                PlanRecord.project_id == project.id
            ).order_by(PlanRecord.version.desc()).limit(6)))
            conversation = []
            previous = None
            for item in reversed(plan_rows):
                output = item.output
                turn = {
                    'version': item.version,
                    'message': item.feedback or (project.idea if item.version == 1 else ''),
                    'reply': output.get('summary', ''),
                }
                if previous is not None:
                    before = {row['id']: row for row in previous.get('requirements', [])}
                    after = {row['id']: row for row in output.get('requirements', [])}
                    turn['changes'] = {
                        'requirements': sorted(key for key in before.keys() | after.keys()
                                               if before.get(key) != after.get(key)),
                        'design': previous.get('design') != output.get('design'),
                        'questions': output.get('clarifications', []),
                    }
                conversation.append(turn)
                previous = output
            quality = list(
                db.scalars(
                    select(QualityRecord)
                    .where(QualityRecord.run_id == run.id)
                    .order_by(QualityRecord.attempt)
                )
            )
            files = list(
                db.scalars(
                    select(Artifact)
                    .where(Artifact.run_id == run.id)
                    .order_by(Artifact.attempt, Artifact.path)
                )
            )
            event_rows = list(db.scalars(select(Event).where(
                Event.project_id == project.id, Event.run_id == run.id,
            ).order_by(Event.created_at)))
            source_count = sum(a.attempt == run.repairs for a in files)
            approved = bool(plan) and {a.stage for a in approvals if a.digest == plan.digest} == {'requirements', 'design'}
            pending_questions = plan.output.get('clarifications', []) if plan else []
            clarification_review = {'questions': []}
            if plan and project.web_profile in {'application', 'custom'}:
                try:
                    findings = (plan_contract_findings(approved_application_spec(plan.output), plan.output)
                                if project.web_profile == 'application' else plan_findings(plan.output))
                    clarification_review['questions'] = [
                        {'question': q, 'reviewable': q not in findings} for q in pending_questions]
                except ValueError:
                    clarification_review['questions'] = [{'question': q, 'reviewable': False} for q in pending_questions]
            recovery = None
            if run.state == 'blocked':
                backend_only = self._uses_custom_api(db, project.id) and not source_count
                recovery = {'phase': 'backend' if backend_only else 'acceptance', 'retryable': True}
                try:
                    self._approved(db, project)
                    if run.provider != self.provider.name or project.archived:
                        raise Conflict('Restore the current provider/project before recovery')
                    if backend_only:
                        self._backend_retry_checkpoint(db, project, run)
                    else:
                        self._acceptance_retry_checkpoint(db, project, run)
                except (ValueError, OSError):
                    recovery['retryable'] = False
                recovery['message'] = (
                    'Restore Docker, then retry the same backend checkpoint. Frontend generation continues only after backend checks pass and model allowance is available.'
                    if backend_only and recovery['retryable'] else
                    'Backend recovery is unavailable. Review approvals, checkpoint integrity and repair usage; request a new plan when needed.'
                    if backend_only else
                    'Restore Docker, then retry acceptance checks on the existing source checkpoint. Retesting needs no model calls; repairs and guides still require model allowance.'
                    if recovery['retryable'] else
                    'Acceptance recovery is unavailable. Review approvals and restore the recorded source checkpoint.'
                )
            backend_checks = [e.output['backend_quality'] for e in event_rows if 'backend_quality' in e.output]
            backend_current = next((q for q in reversed(backend_checks) if q.get('attempt') == run.repairs), None)
            backend_present = bool(backend_current and backend_current.get('files'))
            frontend_recovery = None
            if run.state=='needs_review' and project.web_profile=='custom' and self._uses_custom_api(db,project.id):
                rejected_frontend=any(e.output.get('rejected_source',{}).get('checkpoint_attempt')==200+run.repairs
                    and any(r.get('path','').startswith('static/') for r in e.output.get('rejected_source',{}).get('files',[]))
                    for e in event_rows)
                frontend_phase=any(e.agent=='Development' and
                    e.message=='Backend checks passed; generating UI against the approved API.' for e in event_rows)
                retryable=bool(approved and not project.archived and run.id==project.active_run
                    and run.provider==self.provider.name and 0<=run.repairs<=2 and not files and backend_current
                    and backend_current.get('status')=='passed' and backend_current.get('executed') is True
                    and backend_current.get('scope')=='backend_only' and backend_current.get('plan_version')==run.plan_version
                    and backend_current.get('plan_digest')==plan.digest and (rejected_frontend or frontend_phase)
                    and not any(e.message=='Explicit frontend-only source recovery requested.' for e in event_rows))
                frontend_recovery={'retryable':retryable,'requires_checkpoint_verification':True,
                    'message':'One explicit frontend source retry may reuse the passed backend after checkpoint verification; all final acceptance and source-review gates remain.'
                    if retryable else 'Frontend source recovery is unavailable; review approvals, prior recovery usage and backend evidence.'}
            current_quality = next((q.result for q in quality if q.attempt == run.repairs), {})
            passed = bool(source_count and current_quality.get('status') == 'passed' and current_quality.get('executed') is True)
            guide_attempt = max((a.attempt for a in files if a.attempt in {run.repairs + 100, run.repairs + 101}),
                                default=None)
            guides_ready = passed and FINAL_GUIDE_FILES <= {a.path for a in files if a.attempt == guide_attempt}
            delivery_ready = bool(approved and guides_ready and run.state in {'completed', 'superseded'})
            progress = {'phase': 'planning', 'completed': [], 'scope': 'none'}
            if plan and not pending_questions:
                progress.update(phase='approval', completed=['planning'])
                if approved:
                    progress.update(phase='development', completed=['planning', 'approval'])
                    if source_count:
                        progress.update(phase='quality', scope='full_source')
                        progress['completed'].append('development')
                    elif backend_present:
                        progress.update(phase='development' if run.state in {'generating', 'repairing'} else 'quality', scope='backend_only')
                    if passed:
                        progress['completed'].append('quality')
                        progress['phase'] = 'delivery'
                    if delivery_ready:
                        progress['completed'].append('delivery')
            latest_actor = next((e.agent for e in reversed(event_rows)
                                 if e.agent in {"Planning", "Development", "Quality"}), None)
            agent_evidence = [
                {"name": "Planning", "role": "Requirements and design",
                 "status": ('needs_review' if pending_questions else 'ready' if approved else 'awaiting_approval')
                 if plan else "working" if run.state == "planning" else "needs_review",
                 "output": (f"{len(plan.output['requirements'])} requirements + separate design"
                            + (f" · {len(pending_questions)} unresolved questions" if pending_questions else '')) if plan else "No accepted plan yet"},
                {"name": "Development", "role": "Approved code and bounded repairs",
                 "status": "working" if run.state in {"generating", "repairing"} else "needs_review"
                 if latest_actor == "Development" and run.state == "needs_review" else "ready" if source_count else 'partial' if backend_present else "waiting",
                 "output": (f"{source_count} source files · {run.repairs} / 2 repairs" if source_count or not backend_present
                            else f"Backend prepared · frontend pending · {run.repairs} / 2 repairs")},
                {"name": "Quality", "role": "Docker checks and final guides",
                 "status": "working" if run.state in {"testing", "documenting"} else "ready" if guides_ready
                 else "blocked" if run.state == "blocked" else "needs_review" if latest_actor == "Quality"
                 and run.state == "needs_review" else "waiting",
                 "output": f"{len(backend_checks)} backend checks · {len(quality)} acceptance checks · guides {'ready' if guides_ready else 'pending'}"},
            ]
            for agent in agent_evidence:
                agent["event_count"] = sum(e.agent == agent["name"] for e in event_rows)
                agent["skills"] = list({item["id"]: item for event in event_rows if event.agent == agent["name"]
                                        for item in event.output.get("expertise", {}).get("skills", [])}.values())
            browser_review = None
            browser_checks = {}
            if project.web_profile == 'custom':
                digest = fingerprint([{'path':file.path,'sha256':file.sha256} for file in files if file.attempt == run.repairs])
                browser_review = {'digest':digest, 'reviewed':any(event.output.get('browser_source_review',{}).get('reviewed')
                    and event.output['browser_source_review'].get('digest') == digest for event in event_rows)}
                if browser_review['reviewed']:
                    for key in ('list_browser_evidence', 'quiz_browser_evidence'):
                        for event in reversed(event_rows):
                            check = event.output.get(key, {})
                            if check.get('digest') == digest and check.get('run_id') == run.id:
                                browser_checks[key] = {
                                    **check, 'origin': event.output.get('browser_check_origin', 'legacy_record'),
                                    'recorded_at': event.created_at.isoformat() + 'Z',
                                }
                                break
            recovery_plan = (self._previous_plan(db, project) if plan is None and run.id == project.active_run
                             and project.state == 'needs_review' and not project.archived
                             and self._uses_custom_api(db, project.id) else None)
            return {
                "id": project.id,
                "idea": project.idea,
                "display_name": project.display_name,
                "archived": project.archived,
                "project_state": project.state,
                "state": run.state,
                "is_current": run.id == project.active_run,
                "kind": project.kind,
                "plan_version": run.plan_version,
                "plan": plan.output if plan else None,
                "plan_digest": plan.digest if plan else None,
                "api_edit_base": ({"plan": recovery_plan.output, "plan_digest": recovery_plan.digest}
                                  if recovery_plan else None),
                "conversation": conversation,
                "approved": approved,
                "provider": run.provider,
                "web_profile": project.web_profile,
                'custom_api_contract':self._uses_custom_api(db,project.id),
                'custom_planning':self._custom_planning_mode(db,project.id),
                "run_id": run.id,
                "repairs": run.repairs,
                "error": run.error,
                "recovery": recovery,
                "frontend_recovery": frontend_recovery,
                "documentation_recoveries_remaining": max(0, self.DOCUMENTATION_RECOVERY_LIMIT - sum(
                    event.message == self.DOCUMENTATION_RECOVERY_EVENT for event in event_rows)),
                "progress": progress,
                "guide_attempt": guide_attempt,
                "delivery_ready": delivery_ready,
                "clarification_review": clarification_review,
                "quality": [{"attempt": q.attempt, **q.result} for q in quality],
                'backend_quality':[e.output['backend_quality'] for e in event_rows if 'backend_quality' in e.output],
                'planning_checkpoints':[e.output['planning_checkpoint'] for e in event_rows if 'planning_checkpoint' in e.output],
                "files": [
                    {"id": a.id, "path": a.path, "attempt": a.attempt, "size": a.size, "sha256": a.sha256}
                    for a in files
                ],
                "runs": [
                    {"id": r.id, "version": r.plan_version, "state": r.state, "repairs": r.repairs}
                    for r in runs
                ],
                "agents": agent_evidence,
                "browser_source_review": browser_review,
                "browser_check_mode": browser_scenario(plan.output) if plan and browser_review else None,
                "list_browser_check_pending": bool(
                    plan and run.state == 'completed' and browser_review and browser_scenario(plan.output)
                    and 'list_browser_evidence' not in browser_checks
                ),
                "list_browser_evidence": browser_checks.get('list_browser_evidence'),
                "quiz_browser_evidence": browser_checks.get('quiz_browser_evidence'),
                "build_strategy": next((event.output.get("build_strategy", "direct") for event in reversed(event_rows)
                                        if event.agent == "Development" and "files" in event.output), "direct"),
                "events": [
                    {"agent": e.agent, "message": e.message, "time": e.created_at.isoformat() + "Z",
                     **({'guide_provenance': e.output['guide_provenance']} if 'guide_provenance' in e.output else {}),
                     **({"expertise": e.output["expertise"]} if "expertise" in e.output else {}),
                     **({"planning_review": e.output["planning_review"]} if "planning_review" in e.output else {}),
                     **({'frontend_interaction':e.output['frontend_interaction']} if 'frontend_interaction' in e.output else {}),
                     **({"custom_quality_review": e.output["custom_quality_review"]} if "custom_quality_review" in e.output else {}),
                     **({"clarification_answers": e.output["clarification_answers"]} if "clarification_answers" in e.output else {}),
                     **({"rejected_source": e.output["rejected_source"]} if "rejected_source" in e.output else {}),
                     **({"backend_quality": e.output["backend_quality"]} if "backend_quality" in e.output else {}),
                     **({"oracle_review": e.output["oracle_review"]} if "oracle_review" in e.output else {}),
                     **({"browser_source_review": e.output["browser_source_review"]} if "browser_source_review" in e.output else {})}
                    for e in event_rows
                ],
                "calls": [
                    {
                        "agent": c.agent,
                        "provider": c.provider,
                        "model": c.model,
                        "tokens": c.tokens,
                        "latency_ms": c.latency_ms,
                        "outcome": c.outcome,
                    }
                    for c in db.scalars(select(ProviderCall).where(ProviderCall.project_id == project.id)
                                        .order_by(ProviderCall.created_at, ProviderCall.id))
                ],
            }

    def artifact(self, artifact_id):
        with self.sessions() as db:
            record = db.scalar(select(Artifact).join(Run, Artifact.run_id == Run.id)
                .join(Project, Run.project_id == Project.id).where(
                    Artifact.id == artifact_id, self._owner_filter(), Project.state != "deleted"))
            if not record:
                raise NotFound("Artifact not found")
            try:
                return self.store.read(record.run_id, record.attempt, record.path, expected_sha256=record.sha256)
            except (ValueError, OSError):
                raise Conflict("Artifact integrity verification failed. Restore the recorded checkpoint before viewing this file.") from None

    def download_mobile(self, project_id, run_id=None):
        """Explicit, hash-recorded engineering derivative; never alter approved source/preview."""
        import io
        import zipfile
        from app.pwa_delivery import build

        snapshot = self.snapshot(project_id, run_id)
        if snapshot['state'] not in {'completed', 'superseded'} or snapshot['build_strategy'] != 'custom' or not snapshot['custom_api_contract']:
            raise Conflict('Mobile export requires a completed custom API application')
        if not any(q['attempt'] == snapshot['repairs'] and q['status'] == 'passed' and q['executed'] for q in snapshot['quality']):
            raise Conflict('Mobile export requires executed passing source tests')
        if not snapshot['delivery_ready']:
            raise Conflict('Mobile export requires a complete accepted final guide checkpoint; superseded failed reviews are not deliveries')
        with zipfile.ZipFile(io.BytesIO(self._download_snapshot(snapshot))) as source:
            files = {path: source.read(path) for path in source.namelist()}
        try:
            derivative = build(files, snapshot['plan'])
        except ValueError:
            raise Conflict('Mobile adaptation requires bounded custom source with one HTML head and no existing manifest or reserved mobile paths. Review the normal source ZIP first.') from None
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as archive:
            for path, content in derivative.items():
                archive.writestr(path, content)
        return stream.getvalue()

    def download(self, project_id, run_id=None):
        return self.download_package(project_id, run_id)[1]

    def download_package(self, project_id, run_id=None):
        snapshot = self.snapshot(project_id, run_id)
        return snapshot['run_id'], self._download_snapshot(snapshot)

    def _download_snapshot(self, snapshot):
        import io
        import zipfile

        if not snapshot["files"]:
            raise Conflict("No generated files are available yet")
        attempts = {snapshot["repairs"]}
        # Superseded completed runs retain their tested source and final guides.
        # Approval of the old plan never authorizes the project's new active run.
        passed = any(
            q["attempt"] == snapshot["repairs"] and q["status"] == "passed" and q["executed"]
            for q in snapshot["quality"]
        )
        if passed and snapshot["state"] in {"completed", "superseded"} and snapshot['guide_attempt'] is not None:
            attempts.add(snapshot['guide_attempt'])
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
            for attempt in sorted(attempts):
                files = [f for f in snapshot["files"] if f["attempt"] == attempt]
                data = self.store.archive(snapshot["run_id"], attempt, files)
                with zipfile.ZipFile(io.BytesIO(data)) as source:
                    for path in source.namelist():
                        archive.writestr(path, source.read(path))
                    if attempt == snapshot['repairs'] and snapshot['delivery_ready'] and snapshot['build_strategy'] == 'custom':
                        from app.frontend_engineering import review
                        contents={path:source.read(path).decode('utf-8') for path in source.namelist() if path.startswith('static/') and path.endswith(('.html','.css','.js'))}
                        report=review(contents)
                        report.update(run_id=snapshot['run_id'],plan_version=snapshot['plan_version'])
                        archive.writestr('FRONTEND_REVIEW.json',json.dumps(report,indent=2))
                        from app.pwa_preparation import kit
                        for path,content in kit(snapshot['plan']).items():
                            archive.writestr(path,content)
            archive.writestr(
                "WORKFLOW_STATUS.json",
                json.dumps(
                    {
                        "state": snapshot["state"],
                        "delivery_ready": snapshot["delivery_ready"],
                        "provider": snapshot["provider"],
                        "plan_version": snapshot["plan_version"],
                        "repairs": snapshot["repairs"],
                        "quality": snapshot["quality"],
                        "error": snapshot["error"],
                    },
                    indent=2,
                ),
            )
            archive.writestr("AGENT_EVIDENCE.json", json.dumps({
                "run_id": snapshot["run_id"], "plan_version": snapshot["plan_version"],
                "plan_digest": snapshot["plan_digest"], "approved": snapshot["approved"],
                "provider": snapshot["provider"], "build_strategy": snapshot["build_strategy"], "agents": snapshot["agents"],
                "quality": snapshot["quality"], "note": "Exactly three product identities; Controller events are infrastructure.",
                "events": snapshot["events"],
                "browser_acceptance": {
                    "scope": "original_tested_source",
                    "source_review": snapshot["browser_source_review"],
                    "list_check": snapshot["list_browser_evidence"],
                    "quiz_check": snapshot["quiz_browser_evidence"],
                },
                "provider_calls": snapshot["calls"], "provider_calls_scope": "All versions of this project",
                "source_files": [file for file in snapshot["files"] if file["attempt"] == snapshot["repairs"]],
            }, indent=2))
            if snapshot['delivery_ready']:
                archive.writestr("RUNNING_SAFELY.md", (
                    "# Running the delivered prototype\n\n"
                    "Use the AI Agent Team workspace's Web preview for interactive WSGI applications. "
                    "Generated Python runs in disposable non-root Docker containers with no network, "
                    "read-only source, no API credentials and bounded resources.\n\n"
                    "Startup/test commands in the model-written guides describe entry points to use inside "
                    "an approved isolated container. Do not execute untrusted generated source on the host. "
                    "Collection previews keep temporary JSON data for ten minutes/forty requests; interactive stores and general applications for one hour/240 backend requests. "
                    "downloaded source and its approved plan are separate from this temporary data.\n\n"
                    f"Project link: http://127.0.0.1:8000/?project={snapshot['id']}\n\n"
                    "Check APPROVED_PLAN.json, QUALITY.json, WORKFLOW_STATUS.json and AGENT_EVIDENCE.json "
                    "for the exact version, actual test evidence and three-agent workflow. "
                    "This delivery is a local prototype, without production authentication or deployment.\n"
                ))
        return stream.getvalue()
