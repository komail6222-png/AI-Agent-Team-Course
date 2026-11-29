
"""Quality evidence integration contract checks."""

import ast
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def source():
    text = Path("app/service.py").read_text(encoding="utf-8-sig")
    tree = ast.parse(text)
    functions = {}

    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            if node.name in {"generate", "test"}:
                functions[node.name] = ast.get_source_segment(text, node)

    return functions


def test_11_previous_quality_is_available(source):
    assert "previous.result if previous else None" in source["generate"]


def test_12_repair_attempt_is_in_context(source):
    assert '"repair_attempt": attempt' in source["generate"]


def test_13_previous_files_are_available(source):
    assert 'context["current_files"]' in source["generate"]


def test_14_previous_files_are_read_from_checkpoint(source):
    assert "self.store.read(" in source["generate"]


def test_15_previous_checkpoint_is_archived(source):
    assert "self.store.archive(" in source["generate"]


def test_16_quality_result_is_serialized(source):
    assert "result.model_dump()" in source["test"]


def test_17_artifact_hashes_are_collected(source):
    assert '"sha256": row.sha256' in source["test"]


def test_18_defect_report_is_created(source):
    assert "build_defect_report(" in source["test"]


def test_19_quality_record_is_saved(source):
    assert "QualityRecord(" in source["test"]


def test_20_quality_event_is_recorded(source):
    assert 'agent="Quality"' in source["test"]
