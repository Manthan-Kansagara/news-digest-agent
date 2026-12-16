"""Application settings loaded from environment variables and `.env`."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime configuration. Never hard-code secrets here."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "sqlite:///./newsdigest.db"

    # LLM configuration
    llm_provider: str = "openai"
    llm_model: str = "gpt-6-luna"
    llm_judge_model: str = "gpt-5.4-nano"
    llm_reasoning_effort: str = "low"
    llm_api_key: str = ""
    llm_max_input_chars: int = Field(default=12000, ge=500)
    max_articles_per_run: int = Field(default=15, ge=1)
    max_run_cost_usd: float = Field(default=0.10, gt=0)
    summary_style: str = "concise"
    prompt_version: str = "summary_v2"
    faithfulness_threshold: float = Field(default=0.75, ge=0.0, le=1.0)

    # Embeddings & story clustering
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = Field(default=1536, ge=64)
    cluster_similarity_threshold: float = Field(default=0.74, ge=0.0, le=1.0)
    cluster_time_window_hours: int = Field(default=48, ge=1)

    # Email configuration
    email_provider: str = "resend"
    resend_api_key: str = ""
    email_from: str = "onboarding@resend.dev"
    email_to: str = ""
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = Field(default=465, ge=1, le=65535)
    smtp_username: str = ""
    smtp_password: str = ""

        # Auth & API security
    jwt_secret_key: str = "dev-insecure-secret-change-me"
    jwt_algorithm: str = "HS256"
    jwt_access_minutes: int = Field(default=15, ge=1)
    jwt_refresh_days: int = Field(default=7, ge=1)
    cookie_secure: bool = False
    cors_origins: str = "http://localhost:5173"
    internal_run_secret: str = ""
    mcp_approval_secret: str = ""
    mcp_default_user_id: int = 1
    rag_top_k: int = Field(default=6, ge=1, le=20)

    # Telegram bot
    telegram_bot_token: str = ""
    telegram_bot_username: str = ""
    telegram_webhook_secret: str = ""
    telegram_chat_id: str = ""

    # Langfuse observability (supports both LANGFUSE_BASE_URL and legacy LANGFUSE_HOST)
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_base_url: str = ""
    langfuse_host: str = ""

    # Operational & failure backoff settings
    http_timeout_seconds: float = Field(default=15.0, gt=0)
    user_agent: str = "NewsDigestAgent/0.3 (+https://github.com/Manthan-Kansagara/news-digest-agent)"
    sources_file: Path = Path("sources.yaml")
    default_user_id: int = 1
    source_failure_threshold: int = Field(default=3, ge=1)
    log_level: str = "INFO"

    def cors_origin_list(self) -> list[str]:
        """Parse comma-separated CORS origins."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def resolved_langfuse_url(self) -> str:
        """Return LANGFUSE_BASE_URL if set, else fallback to legacy LANGFUSE_HOST."""
        return (self.langfuse_base_url or self.langfuse_host).strip()


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance so `.env` is read once per process."""
    return Settings()
