from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_HERE = Path(__file__).resolve()
ENV_FILES = (str(_HERE.parents[2] / ".env"), str(_HERE.parents[1] / ".env"), ".env")   # repo root, backend/, current folder


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILES, extra="ignore")

    database_url: str = "sqlite:///./gofetch.db"
    secret_key: str = "dev-only-insecure-key-set-SECRET_KEY-in-env-0123456789"
    token_minutes: int = 60 * 24 * 7
    auto_verify_email: bool = True        # set False in production
    admin_emails: str = ""                # comma separated
    upload_dir: str = "./uploads"
    max_upload_mb: int = 5
    resend_api_key: str = ""
    smtp_host: str = ""                           # e.g. smtp.gmail.com (Gmail needs an App Password, not your normal password)
    smtp_port: int = 587                          # 587 = STARTTLS, 465 = SSL
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_starttls: bool = True
    digest_max_items: int = 15                    # defaults; each user can change them in Settings
    digest_min_score: int = 35
    digest_first_lookback_days: int = 7
    digest_check_minutes: int = 10
    email_from: str = "Go Fetch <digest@example.com>"
    app_url: str = "http://localhost:8000"
    show_sample_data: bool = False        # dev only: include records flagged is_sample
    user_agent: str = "GoFetchBot/0.3 (+https://example.com/bot; contact: set-USER_AGENT)"
    http_retries: int = 3
    http_timeout: float = 20.0
    # aggregator providers (optional; a provider with no key is simply inactive)
    theirstack_api_key: str = ""
    theirstack_monthly_credit_cap: int = 200       # hard stop; 1 credit = 1 job returned. Raise it only after checking your plan.
    theirstack_max_results_per_run: int = 100
    theirstack_credit_price_usd: float = 0.0127    # $19 / 1,500 credits (official pricing page); estimates only, check your plan
    adzuna_app_id: str = ""
    adzuna_app_key: str = ""
    adzuna_terms_accepted: bool = False            # must be true: Adzuna's terms require a licence for commercial use
    jooble_api_key: str = ""
    jooble_host: str = "jooble.org"               # use in.jooble.org if your key was issued there (keys may be per country site)
    discovery_enabled: bool = True                 # find new company boards from listing URLs after each sync cycle
    auto_approve_discovered: bool = True           # known ATS boards that pass validation start syncing; False = admin approval first
    discovery_max_new_per_cycle: int = 15
    health_details: bool = True                    # /api/health shows which settings were loaded (no secrets). Set false in production.
    priority_country: str = "India"               # listings in this country are listed first (users can change or clear it in Settings)
    priority_bonus: float = 12.0                  # ordering points only; the match percentage shown is unchanged
    auto_sync: bool = True                # background fetch of all registered sources
    sync_interval_minutes: int = 180
    embeddings_enabled: bool = True
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_dim: int = 384


settings = Settings()
