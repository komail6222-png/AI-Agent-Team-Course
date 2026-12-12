import re
import shutil
import subprocess
from pathlib import Path
from threading import Thread
from uuid import uuid4

from app.schemas import Finding, QualityResult

# Adapted from Bandar's feature/quality-agent report sanitizer. Only unambiguous credential formats are redacted:
# generic words such as "password=" are kept, because a legitimate idea (a password-strength checker, say) needs
# its real assertion values in the log that Development repairs from. Best-effort, not a data-loss guarantee.
SECRET_FORMATS = re.compile(
    r"\b(?:sk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}"          # OpenAI / Anthropic style API keys
    r"|gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}"  # GitHub tokens
    r"|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}"            # AWS access key ID, Google API key
    r"|xox[abprs]-[A-Za-z0-9-]{10,})"                     # Slack tokens
    r"|(?<=Bearer )[A-Za-z0-9._~+/-]{16,}=*"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"
)


def redact(text):
    """Remove recognisable credentials from captured sandbox output before it is stored or fed to repairs."""
    return SECRET_FORMATS.sub("[REDACTED]", text)


class PreviewExecutionError(ValueError):
    """Fixed failure messages from the isolated preview runtime."""


class DockerSandbox:
    """Trusted controller. Generated containers receive only a read-only source mount."""

    def __init__(self, settings):
        self.settings = settings

    def cli(self):
        return ["wsl", "-u", "root", "-e", "docker"] if self.settings.docker_backend == "wsl" else ["docker"]

    def readiness(self):
        if not shutil.which(self.cli()[0]):
            return False, "Docker CLI is unavailable. Install/start Docker Desktop with Linux containers."
        try:
            result = subprocess.run(
                self.cli() + ["info", "--format", "{{.OSType}}"], capture_output=True, text=True, timeout=10
            )
            if result.returncode or result.stdout.strip() != "linux":
                return False, "Docker's Linux engine is not running. Start Docker Desktop."
            result = subprocess.run(
                self.cli() + ["image", "inspect", self.settings.sandbox_image],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if result.returncode:
                return False, "Sandbox image is missing. Run: docker build -t ai-agent-team-sandbox:1 sandbox"
            return True, "Linux Docker engine and sandbox image are ready."
        except (subprocess.TimeoutExpired, OSError):
            return False, "Docker did not respond within 10 seconds. Check the engine."

    def command(self, directory: Path, name: str):
        s = self.settings
        source = str(directory.resolve())
        if s.docker_backend == "wsl":
            translated = subprocess.run(
                ["wsl", "-u", "root", "-e", "wslpath", "-a", source],
                capture_output=True,
                text=True,
                timeout=10,
                check=True,
            )
            source = translated.stdout.strip()
        return self.cli() + [
            "run",
            "--name",
            name,
            "--log-driver",
            "none",
            "--network",
            "none",
            "--user",
            "65534:65534",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--memory",
            f"{s.sandbox_memory_mb}m",
            "--memory-swap",
            f"{s.sandbox_memory_mb}m",
            "--cpus",
            str(s.sandbox_cpus),
            "--pids-limit",
            str(s.sandbox_pids),
            "--ulimit",
            "fsize=1048576:1048576",
            "--ulimit",
            "nofile=128:128",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=64m,mode=1777",
            "--mount",
            f"type=bind,source={source},target=/workspace,readonly",
            "--workdir",
            "/workspace",
            "--env",
            "PYTHONDONTWRITEBYTECODE=1",
            "--env",
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD=1",
            s.sandbox_image,
            "python",
            "-I",
            "/opt/quality/runner.py",
        ]

    def check(self, directory):
        ready, message = self.readiness()
        if not ready:
            return QualityResult(
                status="blocked", executed=False, findings=[Finding(severity="high", message=message)]
            )
        name = "agent-quality-" + uuid4().hex
        process = None
        captured = bytearray()

        def drain(stream):
            # Continue draining after the retention limit so a noisy child cannot fill host disk/RAM.
            while chunk := stream.read(4096):
                captured.extend(chunk[: max(0, 16000 - len(captured))])

        try:
            process = subprocess.Popen(
                self.command(directory, name), stdout=subprocess.PIPE, stderr=subprocess.STDOUT
            )
            reader = Thread(target=drain, args=(process.stdout,), daemon=True)
            reader.start()
            code = process.wait(timeout=self.settings.sandbox_timeout_seconds)
            reader.join(timeout=2)
            output = redact(captured.decode("utf-8", errors="replace"))
            if code in {125, 126, 127}:
                return QualityResult(
                    status="blocked",
                    executed=False,
                    exit_code=code,
                    log=output,
                    findings=[
                        Finding(
                            severity="high",
                            message="Docker could not start the trusted check command. Check the runtime/image.",
                        )
                    ],
                )
            return QualityResult(
                status="passed" if code == 0 else "failed",
                executed=True,
                exit_code=code,
                log=output,
                findings=[]
                if code == 0
                else [
                    Finding(
                        severity="high",
                        message="Sandbox acceptance checks failed. Review the captured test log.",
                    )
                ],
            )
        except subprocess.TimeoutExpired:
            if process:
                process.kill()
                process.wait(timeout=5)
            return QualityResult(
                status="failed",
                executed=True,
                log="Sandbox time limit exceeded.",
                findings=[Finding(severity="high", message="Execution exceeded the sandbox timeout.")],
            )
        except (OSError, subprocess.SubprocessError):
            return QualityResult(
                status="blocked",
                executed=False,
                findings=[Finding(severity="high", message="Docker execution could not start.")],
            )
        finally:
            try:
                subprocess.run(self.cli() + ["rm", "-f", name], capture_output=True, timeout=10)
            except (subprocess.TimeoutExpired, OSError):
                pass

    def render(self, directory, payload):
        ready, message = self.readiness()
        if not ready:
            raise PreviewExecutionError(message)
        name = "agent-preview-" + uuid4().hex
        command = self.command(directory, name)
        command.insert(len(self.cli()) + 1, "--interactive")
        command[-3:] = ["python", "-I", "/opt/quality/preview.py"]
        process = None
        captured = bytearray()

        try:
            process = subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
            )

            def drain():
                while chunk := process.stdout.read(4096):
                    captured.extend(chunk[:max(0, 524288 - len(captured))])

            def send():
                try:
                    process.stdin.write(payload)
                    process.stdin.close()
                except OSError:
                    pass

            reader = Thread(target=drain, daemon=True)
            writer = Thread(target=send, daemon=True)
            reader.start()
            writer.start()
            code = process.wait(timeout=20)
            writer.join(timeout=1)
            reader.join(timeout=2)
            if code or len(captured) >= 524288:
                raise PreviewExecutionError(
                    "Web preview stopped safely; the WSGI application did not produce a valid response."
                )
            return bytes(captured)
        except (OSError, subprocess.SubprocessError):
            if process and process.poll() is None:
                process.kill()
            raise PreviewExecutionError("Preview failed safely inside Docker. Review WSGI compatibility or restart the preview.") from None
        finally:
            if process is not None:
                try:
                    subprocess.run(self.cli() + ["rm", "-f", name], capture_output=True, timeout=10)
                except (subprocess.TimeoutExpired, OSError):
                    pass
