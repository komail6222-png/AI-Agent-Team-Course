from contextlib import asynccontextmanager
from inspect import iscoroutinefunction
from pathlib import Path
from re import fullmatch
from threading import Lock
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field
from fastapi.staticfiles import StaticFiles
from sqlalchemy import inspect
from sqlalchemy.exc import SQLAlchemyError
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.concurrency import run_in_threadpool

from app.artifacts import ArtifactIntegrityError
from app.auth import Accounts, AuthError
from app.codespace import forwarded_origin
from app.config import Settings
from app.db import Base, database
from app.runtime import RuntimeKeeper, wait_database
from app.sandbox import DockerSandbox
from app.sandbox_worker import UnixSandbox
from app.schemas import ApprovePlan, CreateProject, PreviewRequest, RevisePlan, State, UpdateProject, ReviseRequirements, ResolveClarifications, ReviewBrowserSource, SourceFile, RetryFrontendRequest, QuizBrowserEvidence, ListBrowserEvidence
from app.schemas import DocumentationRecoveryRequest, WorkflowRequest
from app.preview import PreviewError, PreviewManager
from app.preview_gateway import PreviewGateway, ORIGIN
from app.storefront import StorefrontSpec, compile_storefront
from app.commerce import ShopSpec, approved_shop_spec, compile_shop, has_shop_contract, product_svg
from app.web_application import ApplicationSpec, ReviseApplicationContract, compile_application
from app.samples import WEB_SAMPLE, STORE_SAMPLE, BOOKING_SAMPLE, TEAM_SAMPLE, CAR_WASH_SAMPLE, CUSTOM_SAMPLE
from app.service import Conflict, NotFound, ProjectService, WorkerUnavailable
from app.expertise import registry
from app.local_runtime import LocalRuntime, release_readiness
from app.custom_web import validate_sources
from app.providers import ProviderError
from app.custom_api import MARKER, ReviseCustomContract, approved_api
from app.browser_plan import create_list_check
from app.browser_acceptance import run as run_browser_acceptance, scenario as browser_scenario


def create_app(settings=None, service=None, *, authenticated_owner=None):
    """An injected authenticator must return a verified owner key or None."""
    settings = settings or Settings()
    workspace_origin = forwarded_origin(8000)
    preview_origin = forwarded_origin(8002) or ORIGIN
    local_runtime = LocalRuntime(settings)
    sandbox = (UnixSandbox(settings.sandbox_worker_socket, settings.sandbox_timeout_seconds + 25)
               if settings.sandbox_worker_socket else DockerSandbox(settings))
    previews = PreviewManager(settings, sandbox)
    gateway = PreviewGateway(previews)
    browser_check_lock = Lock()
    engine = None
    if service is None:
        settings.artifact_root.mkdir(parents=True, exist_ok=True)
        engine, sessions = database(settings.database_url)
        if settings.local_preview:
            # Explicitly labeled preview/test backend, never a hidden fallback from MySQL.
            Base.metadata.create_all(engine)
        service = ProjectService(sessions, settings, sandbox)
    accounts = Accounts(settings, service.sessions) if settings.auth_mode == "accounts" else None
    if accounts is not None and authenticated_owner is None:
        authenticated_owner = accounts.owner
    hosted = authenticated_owner is not None

    @asynccontextmanager
    async def lifespan(application):
        keeper = RuntimeKeeper(settings)
        keeper.start()
        try:
            if engine is not None:
                try:
                    wait_database(engine)
                    required = {"projects", "project_owners"} | ({"users", "user_sessions"} if accounts else set())
                    if not required <= set(inspect(engine).get_table_names()):
                        raise RuntimeError(
                            "Database is not migrated. Run uv run python -m alembic upgrade head."
                        )
                except SQLAlchemyError:
                    raise RuntimeError(
                        "MySQL is unavailable. Start the database and check local .env settings."
                    ) from None
            service.recover()
            if engine is not None:
                gateway.start()
            yield
        finally:
            service.close()
            gateway.close()
            keeper.close()
            if engine is not None:
                engine.dispose()

    docs = {} if not hosted else {"docs_url": None, "redoc_url": None, "openapi_url": None}
    application = FastAPI(title="AI Agent Team", version="0.1.0", lifespan=lifespan, **docs)
    application.state.service = service
    workspace_hosts = ["localhost", "127.0.0.1", "testserver"]
    if workspace_origin:
        workspace_hosts.append(urlsplit(workspace_origin).hostname)
    application.add_middleware(TrustedHostMiddleware, allowed_hosts=workspace_hosts)

    @application.middleware("http")
    async def headers(request: Request, call_next):
        origin = request.headers.get("origin")
        if (
            request.method in {"POST", "PUT", "PATCH", "DELETE"}
            and origin
            and origin != (workspace_origin or str(request.base_url).rstrip("/"))
        ):
            return JSONResponse({"detail": "Cross-origin changes are not permitted"}, status_code=403)
        path = request.url.path
        # Database accounts serve their own sign-in page; other authenticators keep every route private.
        public = accounts is not None and (path == "/login" or path.startswith(("/static/", "/api/auth/")))
        if authenticated_owner is None or public:
            response = await call_next(request)
        else:
            if iscoroutinefunction(authenticated_owner):
                owner_key = await authenticated_owner(request)
            else:
                owner_key = await run_in_threadpool(authenticated_owner, request)
            if not isinstance(owner_key, str) or not fullmatch(r"[0-9a-f]{64}", owner_key):
                if accounts is not None and request.method == "GET" and not path.startswith("/api/"):
                    return RedirectResponse("/login", status_code=303)
                return JSONResponse({"detail": "Authentication required"}, status_code=401)
            with service.as_owner(owner_key):
                response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
        if settings.session_cookie_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        response.headers.setdefault("Content-Security-Policy", (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            f"img-src 'self' data:; frame-src 'self' {preview_origin}; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        ))
        response.headers["Cache-Control"] = "no-store"
        return response

    @application.exception_handler(Conflict)
    async def conflict(request, error):
        return JSONResponse({"detail": str(error)}, status_code=409)

    @application.exception_handler(NotFound)
    async def missing(request, error):
        return JSONResponse({"detail": str(error)}, status_code=404)

    @application.exception_handler(WorkerUnavailable)
    async def worker_unavailable(request, error):
        return JSONResponse({"detail": str(error), "code": "worker_unavailable"}, status_code=503)

    @application.exception_handler(SQLAlchemyError)
    async def database_error(request, error):
        return JSONResponse(
            {"detail": "Database unavailable. Check MySQL, configuration and migrations."}, status_code=503
        )

    @application.exception_handler(ValueError)
    async def invalid(request, error):
        return JSONResponse(
            {"detail": "Invalid artifact or workflow input; operation stopped safely."}, status_code=422
        )

    @application.exception_handler(FileNotFoundError)
    async def artifact_missing(request, error):
        return JSONResponse(
            {"detail": "Artifact storage is missing. Restore the checkpoint before downloading."},
            status_code=409,
        )

    @application.exception_handler(ArtifactIntegrityError)
    async def checkpoint_integrity_error(request, error):
        return JSONResponse({"detail": str(error)}, status_code=409)

    @application.get("/api/meta")
    def metadata():
        ready, message = service.sandbox.readiness()
        return {
            "provider": service.provider.name,
            "model": service.provider.model,
            "database": "SQLite local preview" if settings.local_preview else "MySQL",
            "sandbox_ready": ready,
            "sandbox_message": message,
            "repair_limit": 2,
            "web_build_mode": settings.web_build_mode if service.provider.name != "mock" else "fixture",
        }

    @application.get("/api/projects")
    def projects(q: str = Query("", max_length=200), kind: Literal["cli", "web"] | None = None,
                 state: State | None = None, archived: bool = False,
                 offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=100)):
        return service.list_projects(q.strip(), kind, state, archived, offset, limit)

    @application.get("/api/provider-status")
    def provider_status():
        return service.provider_status()

    @application.get("/api/studio")
    def agent_studio():
        return {"expertise": registry().catalog(), "runtime": local_runtime.inspect(),
                "allowance": service.provider_status(), "release": release_readiness()}

    @application.get("/api/samples")
    def samples():
        return [{"name": "StudyBoard web app", "kind": "web", "web_profile":"collection", "idea": WEB_SAMPLE},
                {'name':'GameVault interactive store','kind':'web','web_profile':'storefront','idea':STORE_SAMPLE},
                {'name':'StudioBook appointments','kind':'web','web_profile':'application','idea':BOOKING_SAMPLE},
                {'name':'LaunchDesk project board','kind':'web','web_profile':'application','idea':TEAM_SAMPLE},
                {'name':'ShineFlow car wash','kind':'web','web_profile':'application','idea':CAR_WASH_SAMPLE},
                {'name':'RatioLab idea-to-code','kind':'web','web_profile':'custom','idea':CUSTOM_SAMPLE}]

    @application.post("/api/projects", status_code=201)
    def create(request: CreateProject):
        project_id, created = service.create(request, dispatch=True)
        return {"id": project_id, "created": created}

    @application.get("/api/projects/{project_id}")
    def project(project_id: str, run_id: str | None = None):
        return service.snapshot(project_id, run_id)

    @application.get("/api/projects/{project_id}/catalogue/{index}.svg", include_in_schema=False)
    def catalogue_image(project_id: str, index: int, run_id: str | None = None):
        # Original illustration for a proposed catalogue product, shown before approval.
        plan = service.snapshot(project_id, run_id).get("plan")
        if not plan or not has_shop_contract(plan):
            raise NotFound("This plan has no store catalogue")
        products = approved_shop_spec(plan).products
        if not 1 <= index <= len(products):
            raise NotFound("Catalogue product was not found")
        return Response(product_svg(products[index - 1]), media_type="image/svg+xml",
                        headers={"Cache-Control": "no-store", "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})

    @application.post("/api/projects/{project_id}/organize")
    def organize(project_id: str, request: UpdateProject):
        return service.update_project(project_id, request)

    @application.post("/api/projects/{project_id}/delete")
    def delete_project(project_id: str):
        return service.delete_project(project_id)

    @application.post("/api/projects/{project_id}/revise")
    def revise(project_id: str, request: RevisePlan):
        run_id = service.revise(project_id, request, dispatch=True)
        return {"run_id": run_id}

    @application.post("/api/projects/{project_id}/approve")
    def approve(project_id: str, request: ApprovePlan):
        service.approve(project_id, request)
        return {"approved": True}

    @application.post('/api/projects/{project_id}/revise-application-contract')
    def revise_application_contract(project_id: str, request: ReviseApplicationContract):
        return {'run_id':service.revise_application_contract(project_id, request), 'needs_approval':True}

    @application.post('/api/projects/{project_id}/revise-requirements')
    def revise_requirements(project_id: str, request: ReviseRequirements):
        return {'run_id':service.revise_requirements(project_id,request),'needs_approval':True}

    @application.post('/api/projects/{project_id}/revise-custom-contract')
    def revise_custom_contract(project_id: str, request: ReviseCustomContract):
        return {'run_id':service.revise_custom_contract(project_id, request), 'needs_approval':True, 'ai_calls':0}

    @application.post('/api/projects/{project_id}/resolve-clarifications')
    def resolve_clarifications(project_id: str, request: ResolveClarifications):
        return {'run_id': service.resolve_clarifications(project_id, request), 'needs_approval': True}

    @application.post("/api/projects/{project_id}/build")
    def build(project_id: str, request: WorkflowRequest | None = None):
        run_id, queued = service.queue(project_id, checkpoint=request.checkpoint if request else None, dispatch=True)
        return {"run_id": run_id, "queued": queued}

    @application.post('/api/projects/{project_id}/retry-frontend')
    def retry_frontend(project_id: str, request: RetryFrontendRequest):
        run_id, queued = service.queue_frontend(project_id, request, dispatch=True)
        return {'run_id': run_id, 'queued': queued}

    @application.post('/api/projects/{project_id}/review-browser-source')
    def review_browser_source(project_id: str, request: ReviewBrowserSource):
        return service.review_browser_source(project_id, request)

    @application.post('/api/projects/{project_id}/quiz-browser-evidence')
    def record_quiz_browser_evidence(project_id: str, request: QuizBrowserEvidence):
        return service.record_browser_evidence(project_id, request, 'quiz_browser_evidence')

    @application.post('/api/projects/{project_id}/list-browser-evidence')
    def record_list_browser_evidence(project_id: str, request: ListBrowserEvidence):
        if request.mode == 'create_list':
            raise Conflict('Plan-driven browser evidence must be recorded by the workspace Chromium runner')
        return service.record_browser_evidence(project_id, request, 'list_browser_evidence')

    @application.post("/api/projects/{project_id}/resume-documentation")
    def resume_documentation(project_id: str, request: DocumentationRecoveryRequest | None = None):
        run_id = service.queue_documentation(project_id, checkpoint=request.checkpoint if request else None,
                                             use_reviewed_guides=request.use_reviewed_guides if request else False,
                                             dispatch=True)
        return {"run_id": run_id, "queued": True}

    @application.post("/api/projects/{project_id}/review-guides")
    def review_guides(project_id: str):
        return {"run_id": service.review_guided_documentation(project_id), "reviewed": True}

    @application.get('/api/projects/{project_id}/mobile-download')
    def mobile_download(project_id: str, run_id: str | None = None):
        return Response(service.download_mobile(project_id, run_id), media_type='application/zip',
                        headers={'Content-Disposition': f'attachment; filename="mobile-{project_id}.zip"'})

    @application.get("/api/projects/{project_id}/download")
    def download(project_id: str, run_id: str | None = None):
        downloaded_run, data = service.download_package(project_id, run_id)
        return Response(
            data,
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="project-{downloaded_run}.zip"'
            },
        )

    @application.get("/api/files/{artifact_id}")
    def file(artifact_id: str):
        return {"content": service.artifact(artifact_id)}

    @application.exception_handler(PreviewError)
    async def preview_error(request, error):
        return JSONResponse({"detail": str(error)}, status_code=409)

    @application.post("/api/projects/{project_id}/preview")
    def start_preview(project_id: str, request: PreviewRequest):
        snapshot = service.snapshot(project_id, request.run_id)
        owner = service.current_owner()
        if snapshot["kind"] != "web" or snapshot["state"] not in {"completed", "superseded"}:
            raise Conflict("Web preview requires a completed, tested web project")
        if not any(q["attempt"] == snapshot["repairs"] and q["status"] == "passed" and q["executed"]
                   for q in snapshot["quality"]):
            raise Conflict("Executed passing Quality evidence is required for preview")
        if not snapshot['delivery_ready']:
            raise Conflict('Preview requires a complete final guide checkpoint')
        files = [f for f in snapshot["files"] if f["attempt"] == snapshot["repairs"]]
        if not files:
            raise Conflict('Preview requires the tested source checkpoint')
        run, attempt = snapshot['run_id'], snapshot['repairs']
        directory = service.store.directory(run, attempt)
        manifest = {f['path']: f['sha256'] for f in files}
        contents = {path: service.store.read(run, attempt, path, expected_sha256=digest)
                    for path, digest in manifest.items()}
        if snapshot['build_strategy'] in {'storefront', 'application', 'custom'}:
            if not gateway.ready:
                raise Conflict('Separate preview origin unavailable on port 8002. Restart the workspace after resolving the port conflict.')
            if snapshot['build_strategy'] == 'custom':
                if not snapshot.get('browser_source_review',{}).get('reviewed'):
                    raise Conflict('Explicit review of the current tested AI-authored browser source is required')
                try:
                    validate_sources([SourceFile(path=path,content=content) for path,content in contents.items()],plan=snapshot['plan'])
                except ProviderError as error:
                    raise Conflict(str(error)) from None
                expected = None
            elif snapshot['build_strategy'] == 'application':
                spec=ApplicationSpec.model_validate_json(contents['APPLICATION_SPEC.json'])
                expected=compile_application(spec,snapshot['plan'])
            elif has_shop_contract(snapshot['plan']):
                spec=ShopSpec.model_validate_json(contents['STORE_SPEC.json'])
                expected=compile_shop(spec,snapshot['plan'])
            else:
                spec=StorefrontSpec.model_validate_json(contents['STORE_SPEC.json'])
                expected=compile_storefront(spec,snapshot['plan'])
            if expected is not None and (set(contents) != {f.path for f in expected.files} or any(contents.get(f.path)!=f.content for f in expected.files)):
                raise Conflict('Interactive preview only permits exact tested reviewed application assets')
            key = previews.create(directory, interactive=True, manifest=manifest, owner=owner)
            return {'session_id':key,'url':f'{preview_origin}/sessions/{key}/view/','expires_in_seconds':3600,'interactive':True,'request_limit':240}
        key = previews.create(directory, manifest=manifest, owner=owner)
        return {"session_id": key, "url": f"/api/previews/{key}/view/", "expires_in_seconds": 600,'interactive':False,'request_limit':40}

    @application.post("/api/projects/{project_id}/run-browser-check")
    def run_browser_check(project_id: str, request: PreviewRequest):
        snapshot = service.snapshot(project_id, request.run_id)
        review = snapshot.get('browser_source_review') or {}
        mode = browser_scenario(snapshot['plan'])
        if not (mode and snapshot['is_current'] and snapshot['state'] == 'completed' and review.get('reviewed')):
            raise Conflict('Browser checks require a supported current build with reviewed source')
        if not browser_check_lock.acquire(blocking=False):
            raise Conflict('A browser check is already running')
        try:
            plan = snapshot['plan']
            planned = create_list_check(plan['design'].split(MARKER)[0], approved_api(plan)) if mode == 'create_list' else None
            session = start_preview(project_id, PreviewRequest(run_id=snapshot['run_id']))
            try:
                try:
                    status, check = run_browser_acceptance(session['url'], mode, planned)
                except ImportError:
                    raise Conflict('Install the development Playwright dependency and Chromium to run browser checks') from None
                except Exception as error:
                    from playwright.sync_api import Error
                    if isinstance(error, Error):
                        raise Conflict('Chromium could not complete the isolated preview session') from None
                    raise
            finally:
                previews.close(session['session_id'])
            requirements = None
            if planned:
                descriptor, _ = planned
                requirements = ([descriptor.save_requirement, descriptor.reject_requirement] if status == 'passed'
                                else [descriptor.reject_requirement if check in {'rejection', 'preservation'}
                                      else descriptor.save_requirement])
            evidence = ListBrowserEvidence(run_id=snapshot['run_id'], digest=review['digest'],
                                           mode=mode, status=status, check=check, requirements=requirements)
            service.record_browser_evidence(project_id, evidence, 'list_browser_evidence', workspace_runner=True)
            return evidence
        finally:
            browser_check_lock.release()

    @application.post("/api/previews/{session_id}/close")
    def close_preview(session_id: str):
        if not previews.close(session_id, owner=service.current_owner()):
            raise NotFound("Preview session was not found")
        return {"closed": True}

    @application.api_route("/api/previews/{session_id}/view/{path:path}", methods=["GET", "POST"])
    async def preview_view(session_id: str, path: str, request: Request):
        if not previews.owned(session_id, service.current_owner()):
            raise NotFound("Preview session was not found")
        raw = bytearray()
        if request.method == "POST":
            if not request.headers.get("content-type", "").startswith("application/x-www-form-urlencoded"):
                return JSONResponse({"detail": "Only URL-encoded demo forms are supported"}, status_code=415)
            async for chunk in request.stream():
                raw.extend(chunk)
                if len(raw) > 16000:
                    return JSONResponse({"detail": "Preview form is too large"}, status_code=413)
        try:
            body = raw.decode("utf-8")
        except UnicodeDecodeError:
            return JSONResponse({"detail": "Invalid form encoding"}, status_code=400)
        status, mime, content, location = await run_in_threadpool(
            previews.render, session_id, request.method, path, request.url.query, body,
        )
        headers = {"Content-Security-Policy": "default-src 'none'; script-src 'none'; style-src 'self' 'unsafe-inline'; "
                   "img-src data:; form-action 'self'; base-uri 'none'; frame-ancestors 'self'; sandbox allow-forms allow-same-origin allow-downloads"}
        if location:
            headers["Location"] = location
        if mime == "text/csv":
            headers["Content-Disposition"] = 'attachment; filename="preview-export.csv"'
        return Response(content, status_code=status, media_type=mime, headers=headers)

    class Credentials(BaseModel):
        username: str = Field(max_length=64)
        password: str = Field(max_length=256)
        invite_code: str = Field(default="", max_length=128)

    def account_response(token, user, status=200):
        response = JSONResponse({"username": user.username}, status_code=status)
        accounts.set_cookie(response, token)
        return response

    def require_accounts():
        if accounts is None:
            raise NotFound("Accounts are not enabled in this workspace")

    @application.exception_handler(AuthError)
    async def auth_failure(request, error):
        return JSONResponse({"detail": str(error)}, status_code=error.status)

    @application.get("/api/auth/config")
    def auth_config():
        return {"accounts": accounts is not None,
                "registration": settings.registration if accounts is not None else "closed"}

    @application.get("/api/auth/me")
    def auth_me(request: Request):
        if accounts is None:
            return {"accounts": False, "username": None}
        user = accounts.user_for(request)
        if user is None:
            return JSONResponse({"detail": "Authentication required"}, status_code=401)
        return {"accounts": True, "username": user.username}

    @application.post("/api/auth/register", status_code=201)
    def auth_register(request: Request, body: Credentials):
        require_accounts()
        token, user = accounts.register(request, body.username, body.password, body.invite_code)
        return account_response(token, user, 201)

    @application.post("/api/auth/login")
    def auth_login(request: Request, body: Credentials):
        require_accounts()
        token, user = accounts.login(request, body.username, body.password)
        return account_response(token, user)

    @application.post("/api/auth/logout")
    def auth_logout(request: Request):
        require_accounts()
        accounts.logout(request)
        response = JSONResponse({"signed_out": True})
        accounts.clear_cookie(response)
        return response

    static = Path(__file__).parent / "static"
    application.mount("/static", StaticFiles(directory=static), name="static")

    @application.get("/", include_in_schema=False)
    def home():
        return FileResponse(static / "index.html")

    @application.get("/login", include_in_schema=False)
    def login_page(request: Request):
        if accounts is None or accounts.user_for(request) is not None:
            return RedirectResponse("/", status_code=303)
        return FileResponse(static / "login.html")

    return application
