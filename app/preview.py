"""Bounded ephemeral web preview through stdin/stdout; Docker networking stays disabled."""

import base64
import html
from html.parser import HTMLParser
import json
import posixpath
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Lock, Thread
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

from app.artifacts import ArtifactIntegrityError, read_artifact_bytes
from app.sandbox import DockerSandbox


class PreviewError(ValueError):
    pass


class SafeHTML(HTMLParser):
    blocked = {"script", "iframe", "object", "embed", "base", "meta"}
    void = {"input", "img", "br", "hr", "link", "meta", "area", "source", "wbr", "col"}

    def __init__(self, prefix, path):
        super().__init__(convert_charrefs=True)
        self.prefix, self.path, self.parts = prefix, path, []
        self.skip = 0
        self.in_style = False

    def url(self, value):
        if value.startswith("#"):
            return value
        parsed = urlsplit(value)
        if parsed.scheme or parsed.netloc:
            return "#"
        path = parsed.path or self.path
        if not path.startswith("/"):
            path = posixpath.join(posixpath.dirname(self.path), path)
        return self.prefix + posixpath.normpath("/" + path.lstrip("/")) + ("?" + parsed.query if parsed.query else "")

    def handle_starttag(self, tag, attrs):
        if self.skip or tag in self.blocked:
            if tag not in self.void:
                self.skip += 1
            return
        if tag == "style":
            self.in_style = True
        safe = []
        for name, value in attrs:
            if name.startswith("on") or name in {"target", "formtarget", "srcdoc", "http-equiv"}:
                continue
            if name in {"action", "formaction", "href", "src"}:
                value = self.url(value or "")
            safe.append(" " + name + ("=\"" + html.escape(value or "", quote=True) + "\"" if value is not None else ""))
        self.parts.append("<" + tag + "".join(safe) + ">")

    def handle_endtag(self, tag):
        if self.skip:
            if tag not in self.void:
                self.skip -= 1
            return
        if tag == "style":
            self.in_style = False
        if tag not in self.blocked:
            self.parts.append("</" + tag + ">")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data if self.in_style else html.escape(data))


class PreviewManager:
    def __init__(self, settings):
        self.sandbox = DockerSandbox(settings)
        self.sessions = {}
        self.lock = Lock()
        self.worker = Lock()

    def create(self, directory, interactive=False, manifest=None):
        with self.lock:
            self.sessions = {key: value for key, value in self.sessions.items() if monotonic() - value["created"] < value.get('ttl',600)}
            if len(self.sessions) >= 4:
                raise PreviewError("Four previews are open. Close one or wait for it to expire. Interactive previews can last up to one hour.")
            key = uuid4().hex
            self.sessions[key] = {"directory": directory, "created": monotonic(), "data": {}, "requests": 0,
                                  'interactive':interactive,'manifest':dict(manifest) if manifest is not None else None,
                                  'ttl':3600 if interactive else 600,
                                  'limit':240 if interactive else 40}
        return key

    def asset(self, key, path):
        """Read verified assets as bytes; never execute generated Python on the host."""
        with self.lock:
            session=self.sessions.get(key)
            if not session or not session['interactive'] or monotonic()-session['created']>session['ttl']:
                raise PreviewError('Interactive preview is unavailable or expired')
            relative=path.lstrip('/')
            manifest = session['manifest'] or {}
            if relative not in manifest or not relative.startswith('static/'):
                raise PreviewError('Asset is outside the tested manifest')
            try:
                content = read_artifact_bytes(session['directory'], relative, expected_sha256=manifest[relative])
            except ArtifactIntegrityError as error:
                raise PreviewError(str(error)) from None
            mime={'.js':'application/javascript','.css':'text/css','.svg':'image/svg+xml','.html':'text/html'}.get(Path(relative).suffix)
            if not mime or len(content)>150000:
                raise PreviewError('Unsupported asset')
            return mime,content

    def close(self, key):
        with self.lock:
            self.sessions.pop(key, None)

    def render(self, key, method, path, query="", body="", interactive=False):
        if method not in {"GET", "POST"} or len(body.encode()) > 16000 or len(query) > 4000 or len(path) > 500:
            raise PreviewError("Preview request exceeds the supported interface or size limits.")
        # A frame and its full-site tab can initialize together. WSL startup/cleanup often takes more than
        # three seconds; queue briefly instead of failing a valid page load. Execution stays serial and bounded.
        if not self.worker.acquire(timeout=30):
            raise PreviewError("Another isolated preview request is running. Try again shortly.")
        name, process = "agent-preview-" + uuid4().hex, None
        staged = None
        captured = bytearray()
        try:
            with self.lock:
                session = self.sessions.get(key)
                if not session or monotonic() - session["created"] > session.get('ttl',600) or session["requests"] >= session.get('limit',40):
                    raise PreviewError("Preview expired or exhausted. Open a fresh preview; demo data is temporary.")
                if interactive != session.get('interactive',False):
                    raise PreviewError('Interactive scripts require the separate preview origin')
                session["requests"] += 1
                data = dict(session["data"])
                directory = session["directory"]
                manifest = session['manifest']
            if manifest is not None:
                # Mount only the bytes whose hashes were verified, never the mutable original directory.
                staged = TemporaryDirectory(prefix='.preview-', dir=directory.parent, ignore_cleanup_errors=True)
                verified = Path(staged.name) / 'source'
                verified.mkdir()
                for relative, digest in manifest.items():
                    content = read_artifact_bytes(directory, relative, expected_sha256=digest)
                    target = verified / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if target.write_bytes(content) != len(content):
                        raise PreviewError('Could not stage the tested preview files')
                directory = verified
            ready, message = self.sandbox.readiness()
            if not ready:
                raise PreviewError(message)
            command = self.sandbox.command(directory, name)
            command.insert(len(self.sandbox.cli()) + 1, "--interactive")
            command[-3:] = ["python", "-I", "/opt/quality/preview.py"]
            payload = json.dumps({"method": method, "path": "/" + path.lstrip("/"), "query": query,
                                  "body": body, "data": data}).encode()
            if len(payload) > 100000:
                raise PreviewError("Preview state exceeds its bounded storage.")
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL)

            def drain():
                while chunk := process.stdout.read(4096):
                    captured.extend(chunk[:max(0, 524288 - len(captured))])

            reader = Thread(target=drain, daemon=True)
            reader.start()
            def send():
                try:
                    process.stdin.write(payload)
                    process.stdin.close()
                except OSError:
                    pass

            writer = Thread(target=send, daemon=True)
            writer.start()
            code = process.wait(timeout=20)
            writer.join(timeout=1)
            reader.join(timeout=2)
            if code or len(captured) >= 524288:
                raise PreviewError("Web preview stopped safely; the WSGI application did not produce a valid response.")
            value = json.loads(captured)
            response_body = base64.b64decode(value["body"], validate=True)
            if len(response_body) > 262144 or not 200 <= value["status"] <= 599:
                raise PreviewError("Invalid preview response size or status.")
            new_data = value["data"]
            if not isinstance(new_data, dict) or len(json.dumps(new_data).encode()) > 100000:
                raise PreviewError("Invalid preview storage state.")
            headers = {}
            for header in value["headers"]:
                if not isinstance(header, list) or len(header) != 2 or not all(isinstance(part, str) for part in header):
                    raise PreviewError("Invalid preview response headers.")
                header_name, header_value = header
                if header_name.lower() in {"content-type", "location"}:
                    headers[header_name.lower()] = header_value
            mime = headers.get("content-type", "text/html").split(";")[0]
            if mime not in {"text/html", "text/css", "text/plain", "text/csv", "application/json"}:
                mime = "text/plain"
            prefix = f"/api/previews/{key}/view"
            parser = SafeHTML(prefix, "/" + path.lstrip("/"))
            if mime == "text/html" and not interactive:
                parser.feed(response_body.decode("utf-8"))
                response_body = "".join(parser.parts).encode()
            location = parser.url(headers["location"]) if "location" in headers else None
            with self.lock:
                if key in self.sessions:
                    self.sessions[key]["data"] = new_data
            return value["status"], mime, response_body, location
        except PreviewError:
            raise
        except ArtifactIntegrityError as error:
            raise PreviewError(str(error)) from None
        except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
            if process and process.poll() is None:
                process.kill()
            raise PreviewError("Preview failed safely inside Docker. Review WSGI compatibility or restart the preview.") from None
        finally:
            if process is not None:
                try:
                    subprocess.run(self.sandbox.cli() + ["rm", "-f", name], capture_output=True, timeout=10)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            try:
                if staged is not None:
                    staged.cleanup()
            finally:
                self.worker.release()
