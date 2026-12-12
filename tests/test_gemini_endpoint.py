import pytest

from app.config import GEMINI_OPENAI_ENDPOINT, Settings
from app.providers import OpenAIProvider


def settings(**values):
    return Settings(_env_file=None, provider="openai", **values)


def test_openai_adapter_defaults_to_openai():
    provider = OpenAIProvider(settings())
    assert provider.name == "openai" and provider.base_url == "https://api.openai.com/v1"


def test_reviewed_gemini_endpoint_is_recorded_as_gemini():
    provider = OpenAIProvider(settings(openai_base_url=GEMINI_OPENAI_ENDPOINT, openai_model="gemini-test"))
    assert provider.name == "gemini" and provider.base_url == GEMINI_OPENAI_ENDPOINT
    assert provider.model == "gemini-test"


@pytest.mark.parametrize("url", ["https://example.com/v1", "http://generativelanguage.googleapis.com/v1beta/openai/",
                                 "https://generativelanguage.googleapis.com/v1beta/openai"])
def test_other_endpoints_are_refused(url):
    with pytest.raises(ValueError, match="OPENAI_BASE_URL"):
        settings(openai_base_url=url)


def test_calls_send_the_reviewed_base_url(monkeypatch):
    seen = {}

    class Client:
        def __init__(self, **options):
            seen.update(options)
            raise RuntimeError("stop before any request")

    monkeypatch.setattr("app.providers.OpenAI", Client)
    provider = OpenAIProvider(settings(openai_base_url=GEMINI_OPENAI_ENDPOINT, openai_api_key="test-key"))
    from app.schemas import Plan
    with pytest.raises(RuntimeError):
        provider.complete("plan", Plan, {"idea": "x"}, "system")
    assert seen["base_url"] == GEMINI_OPENAI_ENDPOINT
