
"""Regression checks for Quality repair orchestration contracts."""

import ast
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def methods():
    source = Path("app/service.py").read_text(encoding="utf-8-sig")
    tree = ast.parse(source)
    result = {}

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name in {"generate", "test", "_generate_custom_api"}:
                result[node.name] = ast.get_source_segment(source, node)

    assert len(result) == 3
    return result


def test_01_repair_limit_is_two(methods):
    assert "run.repairs >= 2" in methods["generate"]


def test_02_repair_count_increases(methods):
    assert "run.repairs += 1" in methods["generate"]


def test_03_previous_quality_is_loaded(methods):
    assert "QualityRecord" in methods["generate"]
    assert "previous.result if previous else None" in methods["generate"]


def test_04_repair_context_contains_attempt(methods):
    assert '"repair_attempt": attempt' in methods["generate"]


def test_05_previous_files_are_archived(methods):
    assert "self.store.archive(" in methods["generate"]


def test_06_previous_files_are_passed_to_development(methods):
    assert 'context["current_files"]' in methods["generate"]
    assert "self.store.read(" in methods["generate"]


def test_07_quality_evidence_is_persisted(methods):
    assert "build_defect_report(" in methods["test"]
    assert "QualityRecord(" in methods["test"]


def test_08_blocked_is_a_separate_outcome(methods):
    assert 'result.status == "blocked"' in methods["test"]
    assert '"outcome": "blocked"' in methods["test"]


def test_09_exhausted_repairs_require_review(methods):
    assert "attempt >= 2" in methods["test"]
    assert '"outcome": "needs_review"' in methods["test"]


def test_10_custom_api_shares_repair_limit(methods):
    source = methods["_generate_custom_api"]
    assert "run.repairs<2" in source or "run.repairs < 2" in source
    assert "run.repairs+=1" in source or "run.repairs += 1" in source
