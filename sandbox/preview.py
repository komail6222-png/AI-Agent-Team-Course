"""Trusted one-request WSGI bridge. Generated Python never executes outside this container."""

import base64
from contextlib import redirect_stdout
import importlib
import io
import json
import os
from pathlib import Path
import re
import sys

work = Path("/tmp/preview")
work.mkdir()
os.chdir(work)
sys.path.insert(0, "/workspace")
output = sys.stdout


def data_path(path):
    if not re.fullmatch(r"[A-Za-z0-9_/-]+\.json", path) or ".." in path.split("/"):
        raise ValueError("Unsafe preview data path")
    target = work / path
    if work not in target.resolve().parents or target.is_symlink():
        raise ValueError("Preview data escapes scratch directory")
    return target


try:
    request = json.loads(sys.stdin.buffer.read(100000))
    for path, content in request.get("data", {}).items():
        json.loads(content)
        target = data_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    body = request.get("body", "").encode()
    environ = {
        "REQUEST_METHOD": request["method"], "PATH_INFO": request["path"],
        "QUERY_STRING": request.get("query", ""), "CONTENT_LENGTH": str(len(body)),
        "CONTENT_TYPE": "application/x-www-form-urlencoded", "SERVER_NAME": "localhost",
        "SERVER_PORT": "80", "SERVER_PROTOCOL": "HTTP/1.1", "wsgi.version": (1, 0),
        "wsgi.url_scheme": "http", "wsgi.input": io.BytesIO(body), "wsgi.errors": sys.stderr,
        "wsgi.multithread": False, "wsgi.multiprocess": False, "wsgi.run_once": True,
    }
    result = {}

    def start_response(status, headers, exc_info=None):
        result["status"] = int(status.split()[0])
        result["headers"] = headers

    with redirect_stdout(sys.stderr):
        module = importlib.import_module("app")
        response = module.application(environ, start_response)
        chunks, size = [], 0
        try:
            for chunk in response:
                if not isinstance(chunk, bytes):
                    raise ValueError("WSGI output must be bytes")
                size += len(chunk)
                if size > 262144:
                    raise ValueError("Preview response exceeds size limit")
                chunks.append(chunk)
        finally:
            if hasattr(response, "close"):
                response.close()
    data, total = {}, 0
    for path in work.rglob("*.json"):
        relative = path.relative_to(work).as_posix()
        data_path(relative)
        if path.stat().st_size > 65536:
            raise ValueError("Preview data file exceeds limit")
        content = path.read_text(encoding="utf-8")
        json.loads(content)
        total += len(content.encode())
        if total > 65536 or len(data) >= 8:
            raise ValueError("Preview data exceeds storage allowance")
        data[relative] = content
    result.update(body=base64.b64encode(b"".join(chunks)).decode(), data=data)
    output.write(json.dumps(result))
except Exception:
    output.write(json.dumps({"error": "Generated WSGI application failed inside isolated preview."}))
    sys.exit(1)
