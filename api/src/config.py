from pydantic_settings import BaseSettings, SettingsConfigDict

PLAID_HOSTS = {
    "sandbox": "https://sandbox.plaid.com",
    "production": "https://production.plaid.com",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    plaid_client_id: str
    plaid_env: str = "sandbox"

    # Per-environment secrets so the production flip is just PLAID_ENV (no
    # secret juggling at the moment a permanent Item is on the line). Both can
    # live in .env permanently; only the one matching PLAID_ENV is used.
    plaid_secret_sandbox: str = ""
    plaid_secret_production: str = ""
    # Legacy single-secret fallback (used when the env-specific one is unset).
    plaid_secret: str = ""

    # New-item Link tokens are refused in production unless this is enabled.
    # Trial-plan Items are permanent; this prevents accidental slot burn.
    allow_production_link: bool = False

    db_path: str = "/data/finance.db"
    plaid_timeout_seconds: int = 90

    @property
    def plaid_base_url(self) -> str:
        return PLAID_HOSTS[self.plaid_env]

    @property
    def active_secret(self) -> str:
        env_specific = (
            self.plaid_secret_production
            if self.plaid_env == "production"
            else self.plaid_secret_sandbox
        )
        secret = env_specific or self.plaid_secret
        if not secret:
            raise ValueError(
                f"no Plaid secret configured for env '{self.plaid_env}'; "
                f"set PLAID_SECRET_{self.plaid_env.upper()} in .env"
            )
        return secret


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()  # type: ignore[call-arg]
    return _settings
