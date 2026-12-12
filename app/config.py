from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

GEMINI_OPENAI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/openai/"
# The OpenAI-compatible adapter may only call these reviewed endpoints. An empty value means OpenAI.
OPENAI_COMPATIBLE_ENDPOINTS = {"": "openai", GEMINI_OPENAI_ENDPOINT: "gemini"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_errors=True)
    database_url: str = Field(
        default="mysql+pymysql://agent_team:replace_me@127.0.0.1:3306/agent_team", repr=False
    )
    local_preview: bool = False
    provider: str = "mock"
    openai_api_key: str = Field(default="", repr=False)
    openai_model: str = "gpt-4.1-mini"
    openai_base_url: str = ""
    live_call_limit: int = Field(default=0, ge=0, le=1000)
    live_input_max_bytes: int = Field(default=64000, ge=1024, le=256000)
    live_control_path: Path = Path(".local/live-control.json")
    provider_timeout_seconds: int = Field(default=45, ge=1, le=300)
    provider_retries: int = Field(default=1, ge=0, le=2)
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3.5:9b"
    ollama_timeout_seconds: int = Field(default=600, ge=1, le=600)
    ollama_context_tokens: int = Field(default=32768, ge=2048, le=32768)
    ollama_keep_alive_seconds: int = Field(default=900, ge=0, le=3600)
    ollama_batch_size: int = Field(default=256, ge=32, le=512)
    ollama_reasoning: bool = False
    ollama_cpu_threads: int = Field(default=0, ge=0, le=64)
    local_call_limit: int = Field(default=0, ge=0, le=1000)
    web_build_mode: str = "direct"
    artifact_root: Path = Path(".local/artifacts")
    sandbox_image: str = "ai-agent-team-sandbox:1"
    sandbox_worker_socket: Path | None = None
    docker_backend: str = "native"
    sandbox_timeout_seconds: int = Field(default=60, ge=1, le=300)
    sandbox_memory_mb: int = Field(default=256, ge=64, le=1024)
    sandbox_cpus: float = Field(default=1, gt=0, le=2)
    sandbox_pids: int = Field(default=64, ge=16, le=128)
    # Accounts: "none" keeps the single-user loopback workspace; "accounts" requires sign-in and
    # scopes every project, file, download and preview to the signed-in user.
    auth_mode: str = "none"
    registration: str = "invite"
    registration_code: str = Field(default="", repr=False)
    session_hours: int = Field(default=12, ge=1, le=168)
    session_cookie_secure: bool = False
    trust_proxy_headers: bool = False
    user_call_limit: int = Field(default=20, ge=0, le=1000)
    user_active_projects: int = Field(default=2, ge=1, le=10)
    user_project_limit: int = Field(default=40, ge=1, le=1000)

    @model_validator(mode="after")
    def validate_modes(self):
        if self.auth_mode not in {"none", "accounts"}:
            raise ValueError("AUTH_MODE must be none or accounts")
        if self.registration not in {"open", "invite", "closed"}:
            raise ValueError("REGISTRATION must be open, invite or closed")
        if self.auth_mode == "accounts" and self.registration == "invite" and len(self.registration_code) < 8:
            raise ValueError("REGISTRATION=invite requires a REGISTRATION_CODE of at least 8 characters")
        if self.local_preview and not self.database_url.startswith("sqlite"):
            raise ValueError("LOCAL_PREVIEW=true requires an explicit SQLite DATABASE_URL")
        if self.provider not in {"mock", "openai", "ollama"}:
            raise ValueError("PROVIDER must be mock, openai or ollama")
        if self.openai_base_url not in OPENAI_COMPATIBLE_ENDPOINTS:
            raise ValueError("OPENAI_BASE_URL must be empty (OpenAI) or the reviewed Gemini endpoint "
                             + GEMINI_OPENAI_ENDPOINT)
        if "cloud" in self.ollama_model.lower():
            raise ValueError("Ollama cloud models are not permitted for local inference")
        if self.web_build_mode not in {"direct", "guided"}:
            raise ValueError("WEB_BUILD_MODE must be direct or guided")
        local_url = urlsplit(self.ollama_url)
        if (local_url.scheme != "http" or local_url.hostname not in {"127.0.0.1", "localhost"}
                or local_url.username or local_url.password or local_url.path not in {"", "/"}
                or local_url.query or local_url.fragment):
            raise ValueError("Ollama must use a local loopback HTTP address without credentials or extra paths")
        if self.docker_backend not in {"native", "wsl"}:
            raise ValueError("DOCKER_BACKEND must be native or wsl")
        if not self.database_url.startswith("mysql+pymysql://"):
            if not (self.local_preview and self.database_url.startswith("sqlite")):
                raise ValueError("MySQL is required; SQLite needs explicit LOCAL_PREVIEW=true")
        return self
