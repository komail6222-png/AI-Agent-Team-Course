"""Publish counts from successful JUnit runs without raw logs, credentials or local paths."""

import json
import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path
import xml.etree.ElementTree as ET

summaries = {}
docker_names = set()
for source in Path("tests").glob("test_*.py"):
    for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
            ast.unparse(decorator).startswith("pytest.mark.docker") for decorator in node.decorator_list
        ):
            docker_names.add(node.name)
docker_checks = 0
for name, command in {
    "unit": "uv run python -m scripts.checks",
    "mysql-docker": "uv run python -m scripts.checks --mysql --docker",
}.items():
    report = Path("test-results") / f"{name}.xml"
    suites = list(ET.parse(report).getroot().iter("testsuite"))
    counts = {
        key: sum(int(s.get(key, "0")) for s in suites) for key in ("tests", "failures", "errors", "skipped")
    }
    if not counts["tests"] or any(counts[k] for k in ("failures", "errors", "skipped")):
        raise SystemExit(f"Cannot publish success for {name}: report has failed, missing or skipped checks")
    summaries[name] = {
        "command": command,
        **counts,
        "elapsed_seconds": round(sum(float(s.get("time", "0")) for s in suites), 3),
    }
    if name == "mysql-docker":
        docker_checks = sum(
            case.get("name", "").split("[")[0] in docker_names
            for suite in suites
            for case in suite.findall("testcase")
        )
output = {
    "date": datetime.now(timezone(timedelta(hours=3), "Asia/Riyadh")).date().isoformat(),
    "timezone": "Asia/Riyadh",
    "suites": summaries,
    "actual_docker_integration_checks": docker_checks,
    "mock_provider_verified": True,
    "live_provider_verified": False,
    "live_provider_scope": "Cloud OpenAI only; local inference evidence is recorded separately in local-studyboard.json",
    "database": "MySQL 8.4.11; separate agent_team_test fixtures",
    "controller_test_double_note": "Unit/controller checks use a labeled sandbox double; Docker-marked checks execute real generated code only in containers.",
}
Path("docs/evidence/test-summary.json").write_text(json.dumps(output, indent=2), encoding="utf-8")
print(json.dumps(summaries, indent=2))
