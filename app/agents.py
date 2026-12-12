import re

from app import prompts
from app.schemas import CodeOutput, Documentation, Plan
from app.providers import ProviderError
from app.plan_review import PlanReview, REVIEW_PROMPT, normalize_scope, normalize_design_rationale, unresolved_questions
from app.brief_contract import requested_context, validate_brief, plan_contract_findings
from app.experience import EXPERIENCE_PROMPT
from app.traceability import TRACE_PROMPT
from app.custom_web import CONTRACT, generate_custom, prepare_tests, document_custom, plan_findings
from app.custom_api import APIPlan, API_PROMPT, embed, clarify_contract
from app import custom_v2
from app.web_blueprints import BLUEPRINT_PROMPT, WebBlueprint, compile_blueprint, reviewed_guides
from app.storefront import StorefrontSpec, STOREFRONT_PROMPT, compile_storefront, storefront_guides
from app.commerce import (CATALOGUE_PROMPT, ShopDraft, ShopSpec, approved_shop_spec, catalogue_findings, compile_shop,
                          complete_with_starter, has_shop_contract,
                          normalise_draft, shop_guides, shop_plan, starter_draft)
from app.web_application import ApplicationBuildReview, ApplicationDesignError, APPLICATION_CAPABILITIES, APPLICATION_PROMPT, SPEC_MARKER, approved_application_spec, application_design_schema, optional_application_fields, compile_application, application_guides


class PlanningAgent:
    name = "Planning"

    def clarify_custom(self, plan, request):
        return clarify_contract(plan, request)

    def clarify_application(self, plan, specification, design_narrative=None):
        """Validate a reviewer's exact clarification without an AI call or code generation."""
        if design_narrative is not None and SPEC_MARKER in design_narrative:
            raise ApplicationDesignError('Architecture explanation cannot contain another application contract')
        proposed = {**plan, 'design':design_narrative if design_narrative is not None else plan['design'].split(SPEC_MARKER)[0]}
        if SPEC_MARKER in plan['design']:
            old_findings = set(plan_contract_findings(approved_application_spec(plan), plan))
            resolved = old_findings - set(plan_contract_findings(specification, proposed))
            proposed['clarifications'] = [q for q in plan.get('clarifications', []) if q not in resolved]
        compile_application(specification, proposed)
        result = normalize_scope({**proposed, 'design':proposed['design'] + SPEC_MARKER + specification.model_dump_json(exclude_defaults=True)})
        compile_application(specification, result.model_dump())
        result = normalize_design_rationale(result.model_dump(), specification)
        return Plan.model_validate({**result.model_dump(),'clarifications':list(dict.fromkeys(result.clarifications+plan_contract_findings(specification,result.model_dump())))})

    def plan_store(self, call, context):
        """Online store plan: Planning proposes the catalogue; requirements describe the reviewed runtime."""
        idea = context.get("idea", "")
        composed = re.fullmatch(r"Build ([^\n]{1,80}), a web prototype for (.+?)(\.\nMain outcome: .+\nRequired actions and rules: .+)",
                                idea, flags=re.S)
        brand = composed.group(1).strip() if composed else None
        if composed:
            # A store name says nothing about what the store sells.
            idea = "Store purpose: " + composed.group(2) + composed.group(3)
        previous = context.get("previous_plan")
        catalogue_context = {"idea": idea, "feedback": context.get("feedback", ""),
                             "revision_history": context.get("revision_history", [])}
        if previous and has_shop_contract(previous):
            catalogue_context["previous_catalogue"] = approved_shop_spec(previous).model_dump(
                include={"title", "tagline", "hero_title", "variant_label", "categories", "products"})
        if context.get("previous_concepts") and not previous:
            catalogue_context["previous_concepts"] = context["previous_concepts"]
        prompt = CATALOGUE_PROMPT
        if catalogue_context.get("previous_catalogue"):
            prompt += ("\nRevise previous_catalogue by applying the latest feedback as a change; keep products and"
                       " wording the feedback does not change.")
        ids = [f"REQ-{i:02d}" for i in range(1, 8)]
        notes, finding, best = [], None, None
        for attempt in range(2):
            try:
                request = catalogue_context if finding is None else {**catalogue_context, "review_finding": finding}
                if best:
                    request["proposed_catalogue"] = best[1].model_dump(include={"categories", "products"})
                draft = call(self.name, "store_catalogue" if attempt == 0 else "store_catalogue_correction",
                             ShopDraft, request, prompt)
                spec = normalise_draft(draft, idea=context.get("idea", ""), requirement_ids=ids, brand=brand)
            except ProviderError as error:
                if not error.retryable:
                    raise
                finding = str(error)[:300]
                continue
            except ValueError as error:
                finding = str(error)[:300]
                continue
            findings = catalogue_findings(spec, context.get("idea", ""))
            if best is None or len(findings) < len(best[2]):
                best = (draft, spec, findings)
            if not findings:
                break
            # Bounded internal Planning review: one targeted correction, keeping the better proposal.
            finding = "Catalogue review: " + "; ".join(findings) + "."
        draft, spec = (best[0], best[1]) if best else (None, None)
        if best and best[2]:
            completed = complete_with_starter(spec, context.get("idea", ""), brand)
            if completed is not None:
                spec = ShopSpec.model_validate(completed.model_dump())
                notes.append("Planning kept the model's distinct products and completed the catalogue with reviewed starter "
                             "items after its review found: " + "; ".join(best[2]) + ". Request a revision to change any product.")
        if spec is None:
            draft = starter_draft(context.get("idea", ""), brand)
            if draft is None:
                raise ProviderError("Planning could not propose a valid store catalogue (" + (finding or "invalid output")
                                    + "). Request a revision describing the products you sell.")
            spec = normalise_draft(draft, idea=context.get("idea", ""), requirement_ids=ids, brand=brand)
            notes.append("The local model did not return a usable catalogue, so Planning used its reviewed starter clothing "
                         "catalogue. Request a revision to change products, prices or sizes before approval.")
        return shop_plan(spec, draft, notes=notes)

    def execute(self, call, context):
        if context.get('custom_api_contract'):
            if context.get('custom_planning') == 'constrained':
                from app.constrained_planning import constrained_plan
                return constrained_plan(call,context)
            if context.get('custom_planning') == 'staged':
                from app.custom_planning import staged_plan
                return staged_plan(call,context)
            proposed=call(self.name,'planning',APIPlan,context,prompts.GENERAL_PLANNING+'\n'+CONTRACT+'\n'+API_PROMPT)
            from app.browser_plan import preserve_requested_check
            design = preserve_requested_check(proposed.design.split('\n\nCustom API contract (custom-api-v2):\n')[0],
                                              context.get('idea',''))
            if design != proposed.design:
                proposed = APIPlan.model_validate({**proposed.model_dump(), 'design': design})
            plan=embed(proposed)
            return Plan.model_validate({**plan.model_dump(),'clarifications':list(dict.fromkeys(plan.clarifications+plan_findings(plan.model_dump())))})
        if context.get('build_strategy') == 'storefront':
            return self.plan_store(call, context)
        prompt = prompts.PLANNING
        if context.get('build_strategy') == 'custom':
            prompt = prompts.GENERAL_PLANNING + '\n' + CONTRACT + '\nPlan a compact, subject-specific interactive website with a real Python domain API. A backend IS provided. Canonical state persists in Python JSON, NOT localStorage. Every backend path begins /api/. Do not emit code or a fixed application-v1 collection contract. Prefer 4-6 testable requirements and no unnecessary clarifications. Human review approves both outputs.'
        if context.get('build_strategy') == 'application':
            # The generic legacy web prompt forbids JS; replace it for this profile.
            prompt = prompts.GENERAL_PLANNING + '\n' + APPLICATION_CAPABILITIES
        if context.get('build_strategy') == 'storefront':
            prompt += ('\nPlan a real interactive storefront: WSGI Python JSON API, separate JavaScript/CSS assets, '
                       '4-8 fictional seed games and original local SVG covers, product cards/details, search/filter/sort, '
                       'cart quantities, favourites, server-calculated SAR-cent totals, stock validation, demo checkout and orders. '
                       'JSON session persistence and independent tests. Explicit reviewed scaffold and isolated separate-origin preview. '
                       'No accounts, real payments, external integrations or production deployment. Preserve intent and identify unsupported requirements.')
        if context.get("build_strategy") == "guided":
            prompt += ("\nThis is an explicitly template-assisted guided web build. The supported scope is one "
                       "record collection with text/choice fields, CRUD, completion status, search/filtering, "
                       "counters, JSON persistence and CSV. State these limits and the reviewed scaffold in "
                       "the design/assumptions. Do not promise accounts, external services or unsupported logic.")
        if context.get("brief_occurrence") and not context.get("previous_plan"):
            prompt += ("\nThis is a separate project from the same brief. Preserve explicit constraints and domain, "
                       "but choose a different core workflow or user problem. Avoid previous_concepts. "
                       "A new name, palette or layout alone does not constitute a new concept.")
        # The brief composer puts a brand before the audience and workflow. Keep
        # that label out of domain selection, including the architecture stage.
        composed = re.fullmatch(r"Build ([^\n]{1,80}), a web prototype for (.+?)(\.\nMain outcome: .+\nRequired actions and rules: .+)",
                                context.get("idea", ""), flags=re.S)
        if composed and context.get("build_strategy") == "application":
            brand, audience, details = composed.groups()
            context = {**context, "idea": "Audience or purpose: " + audience + details}
            prompt += "\nDerive the product from the audience, outcome and requested actions, including when written in Arabic."
        else:
            brand = None
        plan = normalize_scope(call(self.name, "planning", Plan, context, prompt).model_dump())
        if context.get('build_strategy') == 'application':
            # A model may repeat a prior embedded contract during a revision. This candidate is
            # unapproved: retain its narrative but rebuild one fresh typed design below. Never
            # mistake the copied old contract for an approval constraint on the new version.
            plan = Plan.model_validate({**plan.model_dump(), 'design':plan.design.split(SPEC_MARKER, 1)[0]})
            idea,feedback = context.get('idea',''),context.get('feedback','')
            previous = context.get('previous_plan')
            previous_spec = approved_application_spec(previous) if previous and SPEC_MARKER in previous.get('design', '') else None
            revision_context = {'revision_history': context.get('revision_history', [])[-3:]}
            if previous:
                revision_context['previous_plan'] = previous
            requested = requested_context(plan.model_dump(), idea, feedback, previous_spec)
            spec_context = {'plan':plan.model_dump(), 'idea':idea, 'latest_feedback':feedback, 'build_strategy':'application',
                            **revision_context}
            schema = application_design_schema(requested, with_experience=True, with_traces=True)
            design_prompt = APPLICATION_PROMPT.replace('You are Development', 'You are Planning in the architecture/design stage') + EXPERIENCE_PROMPT + TRACE_PROMPT
            if previous:
                design_prompt += ('\nUse previous_plan as the revision baseline. Apply the latest feedback; preserve unchanged '
                                  'fields, rules and design choices. The original brief does not undo later reviewed decisions. '
                                  'Conflicting or unsupported changes require clarification; no approval is carried forward.')
            design_prompt += '\nIf validation_feedback is present, correct those schema failures before returning the complete design JSON.'
            optional = optional_application_fields(requested)
            if optional:
                design_prompt += '\nExplicit optional field names/labels (normalized): ' + ', '.join(sorted(optional)) + '. These MUST emit required=false.'
            spec = call(self.name, 'application_design', schema, spec_context, design_prompt)
            for correction in range(2):
                try:
                    compile_application(spec, requested)
                    validate_brief(spec, idea, feedback, previous_spec)
                    break
                except ValueError as error:
                    finding = str(error) if isinstance(error, ApplicationDesignError) else 'Invalid typed application design'
                    if correction == 1:
                        raise ProviderError('Application design review failed: ' + finding + '. Revise the plan before approval.') from None
                    spec = call(self.name, 'application_design_correction', schema,
                                {**spec_context, 'proposed_specification':spec.model_dump(), 'review_finding':finding},
                                design_prompt + '\nCorrect the exact review finding while preserving every requested field and rule.')
            try:
                pending = plan.clarifications
                if previous:
                    old_findings = set(plan_contract_findings(previous_spec, previous)) if previous_spec else set()
                    resolved = old_findings - set(plan_contract_findings(spec, plan.model_dump()))
                    pending = list(dict.fromkeys(q for q in previous.get('clarifications', []) + pending if q not in resolved))
                plan = Plan.model_validate({**plan.model_dump(), 'clarifications':pending,
                                            'design':plan.design + SPEC_MARKER + spec.model_dump_json(exclude_defaults=True)})
            except ValueError:
                raise ProviderError('Application design contradicts the requested theme, rules, supported scope or requirements. Revise the plan before approval.') from None
            plan = normalize_design_rationale(plan.model_dump(), spec)
            review = call(self.name, 'planning_review', PlanReview,
                          {'idea':idea, 'feedback':feedback, 'build_strategy':'application', 'requirements':[r.model_dump() for r in plan.requirements],
                           'design_narrative':plan.design.split(SPEC_MARKER, 1)[0],
                           'assumptions':plan.assumptions,'pending_questions':plan.clarifications,
                           'specification':spec.model_dump(), **revision_context}, REVIEW_PROMPT + '\n' + APPLICATION_CAPABILITIES)
            known = {item.id for item in plan.requirements}
            if not set(review.unsupported_requirement_ids) <= known:
                raise ProviderError('Planning review referred to unknown requirement IDs; request a clarified plan.')
            try:
                pending = unresolved_questions(plan.clarifications, review, idea, feedback)
            except ValueError:
                raise ProviderError('Planning could not verify its clarification-resolution evidence. Questions remain unresolved; request a reviewed revision.') from None
            findings = list(dict.fromkeys(pending + review.questions + review.contradictions))
            findings = list(dict.fromkeys(findings + plan_contract_findings(spec,plan.model_dump())))
            if review.unsupported_requirement_ids:
                findings.append('Clarify unsupported requested behavior: ' + ', '.join(review.unsupported_requirement_ids))
            plan = normalize_design_rationale({**plan.model_dump(), 'clarifications':findings}, spec)
        if brand:
            plan = Plan.model_validate({**plan.model_dump(), "title": brand if len(brand) >= 3 else plan.title})
        if context.get('build_strategy') == 'custom':
            plan = Plan.model_validate({**plan.model_dump(),'clarifications':list(dict.fromkeys(plan.clarifications+plan_findings(plan.model_dump())))})
        return plan


class DevelopmentAgent:
    name = "Development"

    def custom_backend(self,call,context):
        return custom_v2.backend(call,context)

    def custom_frontend(self,call,context,output):
        return custom_v2.frontend(call,context,output)

    def execute(self, call, context):
        if context.get('build_strategy') == 'custom':
            return generate_custom(call, context)
        if context.get('build_strategy') == 'application':
            try:
                spec = approved_application_spec(context['plan'])
                compile_application(spec, context['plan'])
                review = call(self.name, 'application_build_review', ApplicationBuildReview, context,
                              'You are Development. Review the immutable application-v1 contract embedded in the human-approved design. '
                              'Do not change fields, pages, theme, seeds or rules. Set ready=true only if the reviewed runtime supports every approved requirement. '
                              'Return every requirement ID exactly once and any unsupported blockers explicitly. '
                              'Scope exclusions (NO accounts/payment/hosting) are supported restrictions, not unsupported requirements. '
                              'The controller and Quality provide approval, isolated tests, preview, ZIP and final guides. '
                              'Exact-slot uniqueness including cancelled records is supported by unique_together. '
                              'Use this actual runtime capability description, not assumptions about a generic CRUD scaffold. JSON only.\n'
                              + APPLICATION_CAPABILITIES)
                if set(review.requirement_ids) != set(spec.requirement_ids) or len(review.requirement_ids) != len(spec.requirement_ids):
                    raise ProviderError('Development review did not trace every approved requirement exactly once. Review the plan before another build.')
                if not review.ready or review.blockers:
                    detail = '; '.join(review.blockers)[:1000] or 'The model did not confirm that the approved contract is supported.'
                    raise ProviderError('Development requires clarification before building: ' + detail)
                return compile_application(spec, context['plan'])
            except ValueError:
                raise ProviderError('Application specification contains unsupported requirements or contradicts the approved plan; review its pages, fields and rules.') from None
        if context.get('build_strategy') == 'storefront' and has_shop_contract(context['plan']):
            # The catalogue was proposed by Planning and approved by a human; compile it exactly.
            try:
                return compile_shop(approved_shop_spec(context['plan']), context['plan'])
            except ValueError:
                raise ProviderError('The approved store catalogue no longer matches its requirements; request a new plan version.') from None
        if context.get('build_strategy') == 'storefront':
            spec = call(self.name, 'storefront_blueprint', StorefrontSpec, context, STOREFRONT_PROMPT)
            try:
                return compile_storefront(spec, context['plan'])
            except ValueError:
                raise ProviderError('Storefront blueprint contradicts the approved plan or unsupported scope; review it before a new version.') from None
        if context.get("build_strategy") == "guided":
            spec = call(self.name, "web_blueprint", WebBlueprint, context, BLUEPRINT_PROMPT)
            try:
                return compile_blueprint(spec, context["plan"])
            except ValueError:
                raise ProviderError("The guided blueprint contradicts the approved plan or requests unsupported behavior. "
                                    "Review its fields, requirement IDs and single-collection scope.") from None
        prompt = prompts.DEVELOPMENT
        if context.get('plan', {}).get('kind') == 'web':
            prompt += prompts.WEB_DEVELOPMENT
        return call(self.name, "development", CodeOutput, context, prompt)


class QualityAgent:
    name = "Quality"

    def custom_backend_tests(self,call,context,output):
        return custom_v2.backend_tests(call,context,output)

    def test(self, sandbox, directory, manifest=None):
        if manifest is not None and hasattr(sandbox, "check_manifest"):
            return sandbox.check_manifest(directory, manifest)
        return sandbox.check(directory)

    def prepare_custom_tests(self, call, context, output):
        return prepare_tests(call, context, output)

    def review_application_guides(self, context):
        return application_guides(context)

    def document(self, call, context):
        if context["quality"]["status"] != "passed" or not context["quality"]["executed"]:
            raise ValueError("Documentation requires executed, passing quality checks")
        if any(f['path'] == 'CUSTOM_BUILD.json' for f in context['files']):
            return document_custom(call, context, prompts.DOCUMENTATION)
        if any(f['path'] == 'APPLICATION_SPEC.json' for f in context['files']):
            reviewed = self.review_application_guides(context)
            compact = {**context, 'files':[f for f in context['files'] if f['path']=='APPLICATION_SPEC.json'],
                       'verified_entry_points':reviewed.developer_guide}
            call(self.name, 'documentation', Documentation, compact, prompts.DOCUMENTATION)
            return reviewed
        if any(f['path'] == 'STORE_SPEC.json' for f in context['files']) and has_shop_contract(context['plan']):
            # Guides are compiled from the tested catalogue; no model prose is needed or trusted here.
            return shop_guides(context)
        if any(f['path'] == 'STORE_SPEC.json' for f in context['files']):
            reviewed = storefront_guides(context)
            compact = {**context, 'files':[f for f in context['files'] if f['path']=='STORE_SPEC.json'],
                       'verified_entry_points':reviewed.developer_guide}
            call(self.name, 'documentation', Documentation, compact, prompts.DOCUMENTATION)
            return reviewed
        draft = call(self.name, "documentation", Documentation, context, prompts.DOCUMENTATION)
        if any(f['path'] == 'APP_BLUEPRINT.json' for f in context['files']):
            return reviewed_guides(context)
        return draft
