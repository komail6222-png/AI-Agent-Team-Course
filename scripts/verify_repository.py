"""Validate source integrity, local links, Git exclusions and common credential formats without printing matches."""

import hashlib
from pathlib import Path
import re
import subprocess
from urllib.parse import unquote
import zipfile

root = Path(__file__).resolve().parents[1]
expected = {
    "AI_Agent_Team_SPMP_3_Agents.docx": "cca3f5e0795d513712478e416abd112e0649801e1cfa92fcce903b301ca24bb3",
    "Project Idea Form 2026 - Claude.docx": "1665afeae6c16e4cd974fd44ddab3d5b726646100fe2bfb04855f3b65a83c2b3",
    "Project_Proposal_Final_Updated_Timeline.docx": "966f4d88e6e6b74368aada4de4f180636740acdae3e187276b2b05f904d8495b",
}
for name, digest in expected.items():
    assert hashlib.sha256((root / name).read_bytes()).hexdigest() == digest, (
        f"Original source changed: {name}"
    )
for candidate in [
    ".env",
    ".env.local",
    ".venv/Scripts/python.exe",
    ".local/artifacts/example.py",
    "secrets/key.json",
    "project-example.zip",
]:
    assert subprocess.run(["git", "check-ignore", "-q", candidate], cwd=root).returncode == 0, candidate
files = (
    subprocess.check_output(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=root)
    .decode()
    .split("\0")
)
secret = re.compile(
    r"(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----)"
)
for name in set(files) - {""}:
    path = root / name
    if not path.is_file():
        continue
    if path.suffix == ".docx":
        with zipfile.ZipFile(path) as archive:
            text = "\n".join(archive.read(n).decode() for n in archive.namelist() if n.endswith(".xml"))
    elif path.suffix in {".py", ".md", ".txt", ".toml", ".yaml", ".js", ".css", ".html", ".example", ".json", ".ini", ".lock"}:
        text = path.read_text(encoding="utf-8")
    else:
        continue
    assert not secret.search(text), f"Possible credential in {name}; contents withheld"
    if path.suffix == ".md":
        # Code spans/blocks are examples, not links (e.g. `actions[index](render,messages)`).
        prose = re.sub(r"`[^`\n]*`", "", re.sub(r"```.*?```", "", text, flags=re.DOTALL))
        for link in re.findall(r"\]\(([^)]+)\)", prose):
            if not link.startswith(("http:", "https:", "#", "mailto:")):
                assert (path.parent / unquote(link.split("#")[0])).exists(), f"Broken relative link in {name}"
print(
    "Original DOCX hashes unchanged; sensitive paths ignored; reviewed files contain no common credential signatures; relative documentation links valid."
)
