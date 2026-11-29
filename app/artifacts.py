import hashlib
import io
import shutil
import re
import zipfile
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from time import sleep

from app.schemas import CodeOutput


FORBIDDEN = {".env", ".git", "__pycache__", "node_modules", "secrets", "credentials"}
SECRET = re.compile(
    r"(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"sk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}|-----BEGIN .*PRIVATE KEY-----)"
)


def safe_path(value: str) -> str:
    if "\\" in value or ":" in value or "\x00" in value:
        raise ValueError("Paths must be portable relative POSIX paths")
    path = PurePosixPath(value)
    if path.is_absolute() or any(p in {"", ".", ".."} for p in value.split("/")):
        raise ValueError("Absolute paths, empty segments and traversal are forbidden")
    if any(p.lower() in FORBIDDEN or p.lower().startswith(".env") for p in path.parts):
        raise ValueError("Sensitive paths are forbidden")
    if not re.fullmatch(r"[A-Za-z0-9_./-]+", value) or any(
        p.split(".")[0].upper()
        in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(10)), *(f"LPT{i}" for i in range(10))}
        or p.endswith(".")
        for p in path.parts
    ):
        raise ValueError("Unsafe or reserved file path")
    if path.suffix.lower() not in {".py", ".txt", ".md", ".json", ".html", ".css", ".js", ".svg"}:
        raise ValueError("Unsupported generated file type")
    return str(path)


class ArtifactValidationError(ValueError):
    """Actionable fixed messages only; never include generated contents or credentials."""


class ArtifactIntegrityError(ValueError):
    def __init__(self):
        super().__init__("Artifact integrity verification failed. Restore the checkpoint before reopening or downloading.")


def read_artifact_bytes(directory, path, *, expected_sha256=None):
    target = directory / safe_path(path)
    try:
        if target.is_symlink() or directory.resolve() not in target.resolve().parents:
            raise ArtifactIntegrityError()
        content = target.read_bytes()
    except OSError:
        raise ArtifactIntegrityError() from None
    if expected_sha256 is not None and hashlib.sha256(content).hexdigest() != expected_sha256:
        raise ArtifactIntegrityError()
    return content


def _checkpoint_paths(files):
    paths = [safe_path(file.path) for file in files]
    if not paths:
        raise ValueError("An artifact checkpoint needs at least one file")
    file_names = {path.casefold() for path in paths}
    if len(file_names) != len(paths):
        raise ValueError("Duplicate artifact paths")
    directories = {}
    for path in paths:
        for parent in PurePosixPath(path).parents[:-1]:
            name = parent.as_posix()
            folded = name.casefold()
            if folded in file_names:
                raise ValueError("An artifact path cannot be both a file and a directory")
            if directories.setdefault(folded, name) != name:
                raise ValueError("Use consistent case for artifact directory names")
    return paths


def validate_code(code: CodeOutput, requirement_ids: set[str]):
    try:
        paths = _checkpoint_paths(code.files)
    except ValueError as error:
        raise ArtifactValidationError(str(error)) from None
    if "app.py" not in paths or not any(p.startswith("tests/test_") and p.endswith(".py") for p in paths):
        raise ArtifactValidationError("Generated project needs app.py and applicable acceptance tests")
    if {p.split("/")[0].casefold() for p in paths} & {
        "user_guide.md", "developer_guide.md", "quality.json", "agent_evidence.json",
        "workflow_status.json", "approved_plan.json",
        "running_safely.md",
    }:
        raise ArtifactValidationError("Final Quality outputs are reserved until tests pass")
    if sum(len(f.content.encode()) for f in code.files) > 1_000_000:
        raise ArtifactValidationError("Generated project exceeds the 1 MB limit")
    if set(code.requirement_ids) != requirement_ids:
        raise ArtifactValidationError("Generated output does not trace every approved requirement")
    if any(SECRET.search(f.content) for f in code.files):
        raise ArtifactValidationError("Potential credential in generated output")


class ArtifactStore:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def directory(self, run_id, attempt):
        if not re.fullmatch(r"[a-f0-9-]{36}", run_id) or not isinstance(attempt, int) or attempt < 0:
            raise ValueError("Invalid run or attempt")
        directory = self.root / run_id / str(attempt)
        if self.root not in directory.resolve().parents:
            raise ValueError("Artifact checkpoint escapes the designated root")
        return directory

    def write(self, run_id, attempt, files):
        paths = _checkpoint_paths(files)
        if any(SECRET.search(file.content) for file in files):
            raise ValueError("Potential credential in artifact output")
        directory = self.directory(run_id, attempt)
        if directory.exists() or directory.is_symlink():
            raise ValueError("Immutable artifact checkpoint already exists")
        directory.parent.mkdir(parents=True, exist_ok=True)
        records = []
        # Publish the completed directory on the same filesystem in a single rename.
        with TemporaryDirectory(prefix=f".{attempt}-", dir=directory.parent, ignore_cleanup_errors=True) as temporary:
            # Keep the final checkpoint's normal permissions when the sandbox mounts it as non-root.
            staging = Path(temporary) / "checkpoint"
            for file, path in zip(files, paths, strict=True):
                target = staging / path
                target.parent.mkdir(parents=True, exist_ok=True)
                data = file.content.encode("utf-8")
                if target.write_bytes(data) != len(data):
                    raise OSError("Artifact write did not complete")
                records.append({"path": file.path, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)})
            for delay in (0.05, 0.1, 0.2, 0.4, 0.8, None):
                try:
                    staging.rename(directory)
                    break
                except OSError as error:
                    if directory.exists() or directory.is_symlink():
                        raise ValueError("Immutable artifact checkpoint already exists") from None
                    # Windows file scanners can briefly hold an otherwise valid staged directory open.
                    if delay is None or getattr(error, "winerror", None) not in {5, 32}:
                        raise
                    sleep(delay)
        return records

    def remove_run(self, run_id):
        directory = self.directory(run_id, 0).parent
        if directory.resolve() != directory:
            raise ValueError("Invalid run directory")
        try:
            shutil.rmtree(directory)
        except FileNotFoundError:
            if directory.exists():
                raise

    def read(self, run_id, attempt, path, *, expected_sha256=None):
        directory = self.directory(run_id, attempt)
        content = read_artifact_bytes(directory, path, expected_sha256=expected_sha256)
        try:
            return content.decode("utf-8")
        except UnicodeDecodeError:
            raise ArtifactIntegrityError() from None

    def archive(self, run_id, attempt, records):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
            for record in records:
                content = self.read(run_id, attempt, record["path"], expected_sha256=record["sha256"])
                archive.writestr(safe_path(record["path"]), content)
        return stream.getvalue()
