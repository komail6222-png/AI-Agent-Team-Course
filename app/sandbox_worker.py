"""Bounded, Unix-socket-only Docker operations for the hosted controller."""

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from uuid import uuid4

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import Field, ValidationError
from starlette.concurrency import run_in_threadpool

from app.artifacts import ArtifactStore, read_artifact_bytes
from app.sandbox import DockerSandbox, PreviewExecutionError
from app.schemas import Finding, QualityResult, SourceFile, StrictModel


INVALID_JOB = "Invalid isolated execution request"
UNAVAILABLE = "The isolated execution worker is unavailable. Retry after it is restored."
WIRE_LIMIT = 6_200_000
SOURCE_LIMIT = 1_000_000
PREVIEW_LIMIT = 100_000
RESULT_LIMIT = 524_288


class SandboxJob(StrictModel):
    files: list[SourceFile] = Field(min_length=1, max_length=40)
    preview: str | None = Field(default=None, max_length=PREVIEW_LIMIT)


def blocked():
    return QualityResult(status="blocked", executed=False, findings=[Finding(severity="high", message=UNAVAILABLE)])


class UnixSandbox:
    """The controller never receives a Docker client or an arbitrary command method."""

    def __init__(self, socket_path: Path, timeout: int, transport=None):
        if not socket_path.is_absolute():
            raise ValueError("The worker socket path must be absolute")
        self.transport = transport
        self.socket_path = socket_path
        self.timeout = timeout

    def _call(self, method, path, job=None):
        transport = self.transport or httpx.HTTPTransport(uds=str(self.socket_path))
        with httpx.Client(transport=transport, base_url="http://sandbox", timeout=self.timeout, trust_env=False) as client:
            kwargs = {"json": job.model_dump()} if job is not None else {}
            with client.stream(method, path, **kwargs) as response:
                response.raise_for_status()
                body = bytearray()
                for chunk in response.iter_bytes():
                    if len(body) + len(chunk) > RESULT_LIMIT:
                        raise ValueError("Isolated response exceeded its limit")
                    body.extend(chunk)
        return bytes(body)

    def readiness(self):
        try:
            if self._call("GET", "/ready") == b"ready":
                return True, "The isolated Docker worker is ready."
        except (httpx.HTTPError, OSError, ValueError):
            pass
        return False, UNAVAILABLE

    def check_manifest(self, directory, records):
        files = [
            SourceFile(path=row["path"], content=read_artifact_bytes(
                directory, row["path"], expected_sha256=row["sha256"]).decode("utf-8"))
            for row in records
        ]
        try:
            return QualityResult.model_validate_json(self._call("POST", "/jobs", SandboxJob(files=files)))
        except (httpx.HTTPError, OSError, ValueError):
            return blocked()

    def render(self, directory, payload):
        try:
            files = [
                SourceFile(path=path.relative_to(directory).as_posix(),
                           content=read_artifact_bytes(directory, path.relative_to(directory).as_posix()).decode("utf-8"))
                for path in sorted(directory.rglob("*")) if path.is_file()
            ]
            return self._call("POST", "/jobs", SandboxJob(files=files, preview=payload.decode("utf-8")))
        except (httpx.HTTPError, OSError, ValueError):
            raise PreviewExecutionError("The isolated worker could not complete this preview request.") from None


def create_worker_app(settings, socket_path, *, staging_root=None, sandbox=None):
    sandbox = sandbox if sandbox is not None else DockerSandbox(settings)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    worker = Lock()

    @app.middleware("http")
    async def unix_socket_only(request, call_next):
        if request.scope.get("server") != (str(socket_path), None):
            return Response(status_code=403)
        return await call_next(request)

    @app.get("/ready")
    def ready():
        available, _ = sandbox.readiness()
        return Response("ready", status_code=200) if available else Response(status_code=503)

    def execute(job):
        with TemporaryDirectory(prefix="agent-job-", dir=staging_root) as temp:
            store = ArtifactStore(Path(temp))
            run = str(uuid4())
            store.write(run, 0, job.files)
            directory = store.directory(run, 0)
            if job.preview is None:
                return JSONResponse(sandbox.check(directory).model_dump())
            content = sandbox.render(directory, job.preview.encode("utf-8"))
            return Response(content, media_type="application/json")

    @app.post("/jobs")
    async def jobs(request: Request):
        if not worker.acquire(blocking=False):
            return JSONResponse({"detail": "Isolated worker is busy"}, status_code=503)
        try:
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > WIRE_LIMIT:
                    return JSONResponse({"detail": INVALID_JOB}, status_code=413)
                body.extend(chunk)
            try:
                job = SandboxJob.model_validate_json(body)
                if (sum(len(file.content.encode("utf-8")) for file in job.files) > SOURCE_LIMIT
                        or job.preview is not None and len(job.preview.encode("utf-8")) > PREVIEW_LIMIT):
                    return JSONResponse({"detail": INVALID_JOB}, status_code=413)
                return await run_in_threadpool(execute, job)
            except PreviewExecutionError:
                return JSONResponse({"detail": "Isolated preview execution failed"}, status_code=409)
            except (ValidationError, ValueError):
                return JSONResponse({"detail": INVALID_JOB}, status_code=422)
            except OSError:
                return JSONResponse({"detail": UNAVAILABLE}, status_code=503)
        finally:
            worker.release()

    return app
