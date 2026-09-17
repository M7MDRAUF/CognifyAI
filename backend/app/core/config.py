"""Application settings loaded from environment variables.

Startup must fail fast when a required variable is missing or invalid,
so every field without a default below is mandatory (SDD section 12.2).
Values come from the process environment, with an optional ``.env`` file
as fallback; the environment always wins.
"""

import os
from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

VALID_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})

DEFAULT_ENV_FILE = Path(".env")


class AppEnv(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class LLMProviderName(StrEnum):
    OPENAI = "openai"
    DEEPSEEK = "deepseek"
    NVIDIA = "nvidia"
    GLM = "glm"
    KIMI = "kimi"
    FAKE = "fake"


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True)

    app_env: AppEnv
    app_log_level: str
    database_url: str
    qdrant_url: str
    qdrant_collection_name: str
    llm_provider: LLMProviderName
    llm_api_key: SecretStr
    llm_text_model_small: str
    llm_text_model_strong: str
    llm_embedding_model: str
    llm_embedding_dimensions: int = Field(gt=0)
    max_upload_size_mb: int = Field(gt=0)
    max_project_size_mb: int = Field(default=250, gt=0)
    upload_dir: str = "./data/uploads"
    cors_allowed_origin: str = "http://localhost:3000"
    llm_base_url: str | None = None

    # Per-provider configuration (all optional). Each provider gets an API key, base URL and
    # fast/powerful model override, read from LLM_<PROVIDER>_* env vars mechanically derived by
    # `_collect_raw_settings` below — no loader change needed to add these. The `LLM_` prefix on
    # every one is deliberate: `openai_api_key` would read `OPENAI_API_KEY`, the variable the
    # OpenAI SDK itself falls back to, which is a real credential-confusion risk.
    llm_openai_api_key: SecretStr | None = None
    llm_openai_base_url: str | None = None
    llm_openai_model_fast: str | None = None
    llm_openai_model_powerful: str | None = None
    llm_deepseek_api_key: SecretStr | None = None
    llm_deepseek_base_url: str | None = None
    llm_deepseek_model_fast: str | None = None
    llm_deepseek_model_powerful: str | None = None
    llm_nvidia_api_key: SecretStr | None = None
    llm_nvidia_base_url: str | None = None
    llm_nvidia_model_fast: str | None = None
    llm_nvidia_model_powerful: str | None = None
    llm_glm_api_key: SecretStr | None = None
    llm_glm_base_url: str | None = None
    llm_glm_model_fast: str | None = None
    llm_glm_model_powerful: str | None = None
    llm_kimi_api_key: SecretStr | None = None
    llm_kimi_base_url: str | None = None
    llm_kimi_model_fast: str | None = None
    llm_kimi_model_powerful: str | None = None
    llm_enabled_providers: str | None = None  # optional comma-separated allow-list
    llm_default_model: str | None = None  # an option id, e.g. "openai:gpt-4o"
    # Embeddings are pinned to their own provider, independent of the chat provider LLM_PROVIDER
    # names — see `app.integrations.llm.embeddings` for why only a verified subset is accepted.
    llm_embedding_provider: LLMProviderName = LLMProviderName.OPENAI

    @field_validator("app_log_level")
    @classmethod
    def validate_log_level(cls, value: str) -> str:
        upper = value.upper()
        if upper not in VALID_LOG_LEVELS:
            msg = f"APP_LOG_LEVEL must be one of {sorted(VALID_LOG_LEVELS)}, got {value!r}"
            raise ValueError(msg)
        return upper

    @property
    def max_upload_size_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024

    @property
    def max_project_size_bytes(self) -> int:
        return self.max_project_size_mb * 1024 * 1024

    # There used to be an `llm_is_live` property here (`llm_provider is not FAKE and
    # llm_api_key is non-blank`). It depended only on the legacy `LLM_API_KEY`, so a deployment
    # with that field blank and a real `LLM_OPENAI_API_KEY` (or any other per-provider key) still
    # resolved a working provider and billed it -- while this property reported `False`. Whether
    # *any* provider actually resolves can only be answered from `available_models`, which
    # requires importing the provider dialects -- an import this module must never make (the
    # dialects themselves import `LLMProviderName` *from* here, so the reverse would be
    # circular). That decision now lives in `app.integrations.llm.registry.is_live` (and
    # `LLMRouter.is_live`); `/llm/config` and `/health` both ask it instead.

    def provider_setting(self, provider: LLMProviderName, suffix: str) -> str | None:
        """Read a per-provider field such as ("deepseek", "base_url") without importing dialects.

        Returns None when the field is unset or blank. Secret fields are unwrapped here and
        nowhere else.
        """
        value: object = getattr(self, f"llm_{provider.value}_{suffix}", None)
        if isinstance(value, SecretStr):
            value = value.get_secret_value()
        if not isinstance(value, str):
            return None
        stripped = value.strip()
        return stripped if stripped else None


def parse_env_file(path: Path) -> dict[str, str]:
    """Parse a minimal KEY=VALUE dotenv file. Comments and blanks are skipped."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip("'\"")
    return values


def _collect_raw_settings(env_file: Path | None) -> dict[str, str]:
    file_values = parse_env_file(env_file) if env_file is not None else {}
    collected: dict[str, str] = {}
    for field_name in Settings.model_fields:
        env_name = field_name.upper()
        if env_name in file_values:
            collected[field_name] = file_values[env_name]
        if env_name in os.environ:
            collected[field_name] = os.environ[env_name]
    return collected


def load_settings(env_file: Path | None = DEFAULT_ENV_FILE) -> Settings:
    """Build Settings from the environment; raises ValidationError when incomplete."""
    return Settings.model_validate(_collect_raw_settings(env_file))


def read_database_url(env_file: Path | None = DEFAULT_ENV_FILE) -> str:
    """Resolve DATABASE_URL only (used by Alembic without full settings)."""
    url = os.environ.get("DATABASE_URL")
    if url is None and env_file is not None:
        url = parse_env_file(env_file).get("DATABASE_URL")
    if url is None:
        msg = "DATABASE_URL must be set in the environment or .env file."
        raise RuntimeError(msg)
    return url


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
