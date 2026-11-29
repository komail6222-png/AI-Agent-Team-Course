import pytest

from app.quality_test_contract import prepare_backend_tests, validate_backend_test_contract

FIXTURE='''import pytest
@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
'''


def test_readonly_workspace_mistake_is_rejected_before_docker_or_development_repair():
    with pytest.raises(ValueError,match='isolate each test'):
        validate_backend_test_contract('def test_state():\n    assert True\n')
    with pytest.raises(ValueError,match='isolate each test'):
        validate_backend_test_contract(FIXTURE.replace('autouse=True','autouse=False')+'def test_state():\n    assert True\n')


def test_per_test_isolation_is_valid_without_changing_test_bytes():
    source='def test_state(tmp_path, monkeypatch):\n    monkeypatch.chdir(tmp_path)\n    assert True\n'
    validate_backend_test_contract(source)
    validate_backend_test_contract(FIXTURE+'def test_state():\n    assert True\n')


@pytest.mark.parametrize('assertion',['assert payload == {}','assert {} == payload'])
def test_sparse_expected_values_are_not_exact_empty_response_requirements(assertion):
    with pytest.raises(ValueError,match='no response equality'):
        validate_backend_test_contract(FIXTURE+'def test_input():\n    status, payload = request("/api/scale")\n    '+assertion+'\n')


def test_empty_nested_domain_objects_are_not_confused_with_whole_response():
    validate_backend_test_contract(FIXTURE+'def test_input():\n    status, payload = request("/api/state")\n    assert payload["records"] == {}\n')


def test_new_draft_gets_platform_setup_without_changing_independent_assertions():
    from app.custom_web import validate_piece
    from app.custom_api import validate_test_isolation
    from test_custom_web import TESTS
    source=TESTS.replace('@pytest.fixture(autouse=True)\ndef isolated(tmp_path,monkeypatch):\n    monkeypatch.chdir(tmp_path)\n','')
    prepared=prepare_backend_tests(source)
    assert prepared.startswith(source)
    validate_backend_test_contract(prepared)
    validate_piece('tests/test_app.py',prepared)
    validate_test_isolation(prepared)
    with pytest.raises(ValueError,match='reserved'):
        prepare_backend_tests(prepared)


def test_existing_pytest_import_is_preserved_and_bad_assertions_still_rejected():
    source='import pytest\ndef test_bad():\n    status, payload = request("/api/state")\n    assert payload == {}\n'
    prepared=prepare_backend_tests(source)
    assert prepared.count('import pytest')==1
    with pytest.raises(ValueError,match='no response equality'):
        validate_backend_test_contract(prepared)
