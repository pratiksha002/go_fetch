from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./gofetch.db"
    secret_key: str = "dev-only-change-me"
    token_minutes: int = 60 * 24 * 7
    auto_verify_email: bool = True        # set False in production
    admin_emails: str = ""                # comma separated
    upload_dir: str = "./uploads"
    max_upload_mb: int = 5
    resend_api_key: str = ""
    email_from: str = "Go Fetch <digest@example.com>"
    app_url: str = "http://localhost:8000"
    show_sample_data: bool = False        # dev only: include records flagged is_sample
    user_agent: str = "GoFetchBot/0.3 (+https://example.com/bot; contact: set-USER_AGENT)"
    http_retries: int = 3
    http_timeout: float = 20.0
    auto_sync: bool = True                # background fetch of all registered sources
    sync_interval_minutes: int = 180
    embeddings_enabled: bool = True
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_dim: int = 384


settings = Settings()
