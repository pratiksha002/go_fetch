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
    show_sample_data: bool = True         # dev only: include records flagged is_sample


settings = Settings()
