"""Trusted, fixed check command. Source and tests execute only in the restricted container."""

import ast
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

root = Path("/workspace")
os.environ["PYTHONPATH"] = str(root)
os.environ["TMPDIR"] = "/tmp"
try:
    sources = list(root.rglob("*.py"))
    if not sources or not list((root / "tests").glob("test_*.py")):
        raise ValueError("No Python source or applicable tests found")
    for source in sources:
        ast.parse(source.read_text(encoding="utf-8"), filename=str(source.relative_to(root)))
except (SyntaxError, ValueError, UnicodeError) as error:
    print("Static source check failed:", error)
    sys.exit(1)
result = subprocess.run(
    [
        sys.executable,
        "-m",
        "pytest",
        "/workspace/tests",
        "-q",
        "-p",
        "no:cacheprovider",
        "--basetemp=/tmp/pytest",
        "--junitxml=/tmp/quality.xml",
    ],
    cwd="/workspace",
    timeout=280,
)
if result.returncode == 0:
    try:
        suites = list(ET.parse("/tmp/quality.xml").getroot().iter("testsuite"))
        tests = sum(int(s.get("tests", "0")) for s in suites)
        incomplete = sum(int(s.get(k, "0")) for s in suites for k in ("skipped", "errors", "failures"))
        if tests < 1 or incomplete:
            raise ValueError(
                "All collected acceptance checks must actually run and pass; skipped checks are not accepted"
            )
        print(f"Quality verified: {tests} acceptance checks passed with no skipped/failed checks.")
    except (OSError, ET.ParseError, ValueError) as error:
        print("Quality evidence check failed:", error)
        sys.exit(1)
sys.exit(result.returncode)
