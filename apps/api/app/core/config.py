"""Settings read from the environment. The API refuses to start in staging or
production if a required variable is missing."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

AppEnv = Literal["local", "test", "staging", "production"]

# Variables that must be set outside local and test.
# The Claude key is not required at start-up: without it the AI gateway refuses
# calls, and the rules-only parts of Imperium keep working.
REQUIRED_IN_DEPLOYED = (
    "database_url",
    "supabase_url",
    "supabase_secret_key",
    "internal_tick_secret",
    "audit_hash_key",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: AppEnv = "local"
    log_level: str = "info"
    cors_allowed_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    database_url: str | None = None
    database_url_direct: str | None = None
    supabase_url: str | None = None
    supabase_secret_key: str | None = None
    supabase_jwt_issuer: str | None = None
    supabase_jwks_url: str | None = None

    internal_tick_secret: str | None = None
    audit_hash_key: str | None = None

    anthropic_api_key: str | None = None
    ai_monthly_cap_usd: float = 100.0
    ai_live_calls: bool | None = None  # default: on when a key is set outside tests

    timezone: str = "Africa/Lagos"

    # Operaplex CRM Database Pool, written as the virtual user JoyV (Sales Intelligence).
    operaplex_base_url: str = "https://operaplex-crm.vercel.app"
    operaplex_joyv_username: str = "JoyV"
    operaplex_joyv_password: str | None = None

    # Zoho Mail (connected from the Settings screen). Without the three secrets email is simply off.
    zoho_client_id: str | None = None
    zoho_client_secret: str | None = None
    zoho_token_key: str | None = None  # encrypts the saved tokens
    zoho_redirect_uri: str = "https://imperium-api-klx4.onrender.com/api/v1/email/zoho/callback"
    email_from: str = "imperium@afroshineglobal.com"
    # Phone alerts. Any long random text; the signing key is worked out from it.
    web_push_key: str | None = None
    web_base_url: str = "https://imperium-nu-six.vercel.app"

    @model_validator(mode="after")
    def _check_required(self) -> "Settings":
        # Issuer and key URL follow from the project URL unless set explicitly.
        if self.supabase_url:
            base = self.supabase_url.rstrip("/")
            self.supabase_jwt_issuer = self.supabase_jwt_issuer or f"{base}/auth/v1"
            self.supabase_jwks_url = (
                self.supabase_jwks_url or f"{base}/auth/v1/.well-known/jwks.json"
            )
        if self.app_env in ("staging", "production"):
            missing = [n.upper() for n in REQUIRED_IN_DEPLOYED if not getattr(self, n)]
            if missing:
                raise ValueError(f"Missing required environment variables: {', '.join(missing)}")
        if self.ai_monthly_cap_usd > 100:
            raise ValueError("AI_MONTHLY_CAP_USD cannot exceed 100")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
