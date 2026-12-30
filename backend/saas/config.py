"""Platform settings, all overridable through environment variables."""
from __future__ import annotations

from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class SaasSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: str = "local"
    # Owner account: needs CREATEROLE and CREATE on the database, not superuser.
    saas_database_url: str = "postgresql+psycopg2://sql_analyst:sql_analyst@localhost:5432/sql_analyst"
    redis_url: str = "redis://localhost:6379/0"
    secret_key: str = "dev-only-secret-change-me-please-32chars"
    access_token_minutes: int = 15
    refresh_token_days: int = 14
    cookie_secure: bool = False
    cors_origins: str = ""  # comma separated; empty means same origin only
    allow_registration: bool = True

    # Password reset emails. Both SMTP_HOST and PUBLIC_URL are needed to send them.
    public_url: str = ""  # e.g. https://analyst.example.com; links are never built from request headers
    smtp_host: str = ""
    smtp_port: int = 587  # 465 uses TLS from the start, other ports use STARTTLS
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True
    password_reset_minutes: int = 30

    upload_dir: str = "./uploads/platform"
    max_upload_mb: int = 200
    max_rows: int = 5_000_000
    max_columns: int = 200
    max_datasets_per_org: int = 50
    jobs_inline: bool = False  # tests only: ingest inside the request

    llm_provider: str = "fake"  # fake | gemini | anthropic | openai | ollama
    llm_model: str = ""
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_timeout_seconds: int = 60
    sql_repair_max_attempts: int = 2
    query_timeout_ms: int = 5000
    query_row_limit: int = 1000
    max_concurrent_questions: int = 16
    answer_cache_seconds: int = 300

    rate_limit_per_minute: int = 120
    auth_rate_limit_per_minute: int = 10
    # Per process. Keep pool + overflow above the 40 request threads, and set
    # PostgreSQL's max_connections to cover every process.
    db_pool_size: int = 10
    db_max_overflow: int = 40

    @model_validator(mode="after")
    def refuse_insecure_production(self) -> SaasSettings:
        if self.environment == "production":
            problems = []
            if self.secret_key.startswith("dev-only") or len(self.secret_key) < 32:
                problems.append("SECRET_KEY must be a random value of at least 32 characters")
            if not self.cookie_secure:
                problems.append("COOKIE_SECURE must be true")
            if self.llm_provider == "fake":
                problems.append("LLM_PROVIDER=fake is for tests and development only")
            if "*" in self.cors_origins:
                problems.append("CORS_ORIGINS must not contain *")
            if self.jobs_inline:
                problems.append("JOBS_INLINE must be false")
            if self.smtp_host and not self.public_url.startswith("https://"):
                problems.append("PUBLIC_URL must be an https address when SMTP_HOST is set")
            if self.smtp_host and not self.smtp_starttls and self.smtp_port != 465:
                problems.append("SMTP_STARTTLS must be true")
            if problems:
                raise ValueError("Insecure production settings: " + "; ".join(problems))
        return self


@lru_cache
def get_settings() -> SaasSettings:
    return SaasSettings()
