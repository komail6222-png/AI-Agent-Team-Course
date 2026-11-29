import os

import pytest

from app.artifacts import ArtifactStore, validate_code
from app.config import Settings
from app.db import uid
from app.sandbox import DockerSandbox
from app.web_blueprints import WebBlueprint, compile_blueprint, reviewed_guides


def blueprint():
    return WebBlueprint.model_validate({
        "title": "StudyBoard", "collection_label": "tasks", "primary_field": "title",
        "fields": [{"name": "title", "label": "Title"}, {"name": "course", "label": "Course"},
                   {"name": "priority", "label": "Priority", "type": "choice",
                    "choices": ["low", "normal", "high"], "default": "normal"}],
        "requirement_ids": ["REQ-001", "REQ-002", "REQ-003", "REQ-004", "REQ-005"],
    })


def plan():
    return {"title": "StudyBoard", "summary": "University task manager",
            "requirements": [{"id": f"REQ-00{index}"} for index in range(1, 6)]}


def test_compiler_preserves_ai_specification_and_requirement_trace():
    spec = blueprint()
    output = compile_blueprint(spec, plan())
    validate_code(output, set(spec.requirement_ids))
    assert [file.path for file in output.files] == ["app.py", "tests/test_app.py", "APP_BLUEPRINT.json"]
    assert WebBlueprint.model_validate_json(output.files[2].content) == spec


def test_compiler_refuses_dropped_requirements_or_unsupported_behavior():
    spec = blueprint()
    with pytest.raises(ValueError, match="trace"):
        compile_blueprint(spec.model_copy(update={"requirement_ids": ["REQ-001"]}), plan())
    with pytest.raises(ValueError, match="scope"):
        compile_blueprint(spec.model_copy(update={"unsupported_requirements": ["REQ-003"]}), plan())


def test_studyboard_contract_cannot_drop_course_or_priority_validation():
    spec = blueprint()
    with pytest.raises(ValueError, match="title, course and priority"):
        compile_blueprint(spec.model_copy(update={"fields": spec.fields[:1]}), plan())
    invalid = spec.model_copy(deep=True)
    invalid.fields[2].choices = ["unapproved"]
    with pytest.raises(ValueError, match="contradict"):
        compile_blueprint(invalid, plan())


def test_reviewed_guides_are_grounded_and_reject_modified_source():
    approved = plan()
    approved['requirements'] = [{**r,'description':'Manage tasks','acceptance':'Test the behavior'} for r in approved['requirements']]
    output = compile_blueprint(blueprint(), approved)
    context = {'plan':approved,'provider':'ollama','quality':{'status':'passed','executed':True},
               'files':[f.model_dump() for f in output.files]}
    guides = reviewed_guides(context)
    assert 'Web preview' in guides.user_guide
    assert 'data.json' in guides.developer_guide
    assert 'docker run -p' not in guides.user_guide
    assert all(r['id'] in guides.developer_guide for r in approved['requirements'])
    context['files'][0]['content'] += '\n# modified'
    with pytest.raises(ValueError,match='exact reviewed'):
        reviewed_guides(context)


@pytest.mark.docker
def test_actual_guided_web_acceptance_in_isolated_docker(tmp_path):
    if os.environ.get("RUN_DOCKER_TESTS") != "1":
        pytest.skip("Requires the trusted sandbox image")
    output = compile_blueprint(blueprint(), plan())
    store = ArtifactStore(tmp_path / "guided-artifacts")
    run_id = uid()
    store.write(run_id, 0, output.files)
    result = DockerSandbox(Settings()).check(store.directory(run_id, 0))
    assert result.executed and result.status == "passed", result.log
    assert "8 acceptance checks passed" in result.log
