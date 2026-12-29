"""Runtime settings, read from environment variables (12-factor)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CLINIC_", extra="ignore")

    database_url: str | None = None          # None: in-memory store (tests, local demo)
    model_provider: str = "offline"          # "offline" or "bedrock"
    bedrock_model_id: str = "anthropic.claude-3-5-haiku-20241022-v1:0"
    aws_region: str = "us-east-1"
    token_secret: str = "local-dev-only-not-a-credential"   # verifies local demo tokens; a Cognito JWKS replaces it
    token_issuer: str = "local-dev"
    dev_tokens_enabled: bool = False         # True only for local demo: issues test tokens at /v1/dev/tokens
    session_idle_minutes: int = 15           # Requirement: agent sessions expire after 15 minutes of inactivity


@lru_cache
def get_settings() -> Settings:
    return Settings()
