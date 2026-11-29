"""Script-enabled, capability-scoped preview origin. No controller/database/provider endpoints."""

import socket
from threading import Thread
from time import monotonic, sleep

from fastapi import FastAPI, Request
from fastapi.responses import Response, JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware
import uvicorn

from app.preview import PreviewError

ORIGIN = "http://127.0.0.1:8002"
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
    "font-src 'none'; object-src 'none'; worker-src 'none'; base-uri 'none'; form-action 'self'; "
    "frame-src 'none'; frame-ancestors http://127.0.0.1:8000 http://localhost:8000; "
    "sandbox allow-scripts allow-same-origin allow-forms allow-downloads"
)


def gateway_app(manager):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])

    @app.middleware("http")
    async def headers(request, call_next):
        if request.method == "POST" and request.headers.get("origin") not in {
            ORIGIN,
            "http://localhost:8002",
        }:
            return JSONResponse({"detail": "Cross-origin preview mutation refused"}, status_code=403)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.exception_handler(PreviewError)
    async def failure(request, error):
        return JSONResponse({"detail": str(error)}, status_code=409)

    @app.api_route("/sessions/{session}/view/{path:path}", methods=["GET", "POST"])
    async def view(session, path, request: Request):
        if request.method == "GET" and (path in {'','/'} or path.startswith("static/")):
            # Reviewed interactive profiles serve this exact hash-verified document at /. Reading it needs
            # no Python/container execution and cannot collide with the frame's initial backend requests.
            mime, body = manager.asset(session, 'static/index.html' if path in {'','/'} else path)
            return Response(body, media_type=mime)
        body = bytearray()
        if request.method == "POST":
            content_type = request.headers.get("content-type", "")
            if content_type and not content_type.startswith("application/x-www-form-urlencoded"):
                return JSONResponse({"detail": "Only URL-encoded forms accepted"}, status_code=415)
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > 16000:
                    return JSONResponse({"detail": "Form exceeds limit"}, status_code=413)
            # fetch('api/restart', {method:'POST'}) has no body or Content-Type. It is a valid approved
            # action with no form fields. A nonempty body still requires the explicit form media type.
            if body and not content_type:
                return JSONResponse({"detail": "Only URL-encoded forms accepted"}, status_code=415)
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError:
            return JSONResponse({"detail": "Invalid form encoding"}, status_code=400)
        status, mime, content, location = await run_in_threadpool(
            manager.render, session, request.method, path, request.url.query, text, True
        )
        headers = {"Location": location} if location else {}
        return Response(content, status_code=status, media_type=mime, headers=headers)

    return app


class PreviewGateway:
    def __init__(self, manager):
        self.manager = manager
        self.server = None
        self.thread = None
        self.ready = False

    def start(self):
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", 8002)) == 0:
                return  # Never attach to or replace an unknown listener.
        self.server = uvicorn.Server(
            uvicorn.Config(
                gateway_app(self.manager),
                host="127.0.0.1",
                port=8002,
                log_level="warning",
                lifespan="off",
                loop="asyncio",
            )
        )
        self.thread = Thread(target=self.server.run, daemon=True, name="isolated-preview-origin")
        self.thread.start()
        deadline = monotonic() + 5
        while monotonic() < deadline and self.thread.is_alive():
            if self.server.started:
                self.ready = True
                return
            sleep(0.05)

    def close(self):
        if self.server:
            self.server.should_exit = True
        if self.thread:
            self.thread.join(timeout=5)
        self.ready = False
