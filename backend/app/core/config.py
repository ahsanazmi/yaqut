"""Application settings, loaded from environment variables (and .env in development)."""

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    # --- general ---
    environment: Literal["development", "test", "staging", "production"] = "development"
    app_name: str = "YAQUT"
    public_site_url: str = "http://localhost:3000"
    api_prefix: str = "/api/v1"
    log_level: str = "INFO"
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["http://localhost:3000"])

    # --- database / cache ---
    database_url: str = "postgresql+asyncpg://calligraphy:calligraphy@localhost:5433/calligraphy"
    redis_url: str = "redis://localhost:6380/0"

    # --- auth ---
    jwt_secret: SecretStr = SecretStr("dev-only-change-me-dev-only-change-me")
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 15
    refresh_token_ttl_days: int = 30
    cookie_secure: bool = False
    cookie_domain: str | None = None

    # --- field-level encryption (Fernet key, urlsafe base64 32 bytes) ---
    data_encryption_key: SecretStr = SecretStr("ZGV2LW9ubHktZGF0YS1lbmNyeXB0aW9uLWtleS0zMmI=")

    # --- storage (S3-compatible) ---
    s3_endpoint_url: str | None = "http://localhost:8333"
    s3_region: str = "us-east-1"
    s3_access_key: SecretStr = SecretStr("devaccesskey")
    s3_secret_key: SecretStr = SecretStr("devsecretkey123")
    s3_public_bucket: str = "calligraphy-public"
    s3_private_bucket: str = "calligraphy-private"
    s3_public_base_url: str = "http://localhost:8333/calligraphy-public"
    max_image_bytes: int = 8 * 1024 * 1024
    max_document_bytes: int = 10 * 1024 * 1024

    # --- email ---
    email_from: str = "YAQUT <no-reply@localhost>"
    email_backend: Literal["smtp", "resend", "console"] = "smtp"
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_user: str | None = None
    smtp_password: SecretStr | None = None
    smtp_tls: bool = False
    resend_api_key: SecretStr | None = None

    # --- payments ---
    razorpay_key_id: str | None = None
    razorpay_key_secret: SecretStr | None = None
    razorpay_webhook_secret: SecretStr | None = None
    cod_enabled: bool = True
    checkout_reservation_minutes: int = 20

    # --- google oauth (optional) ---
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None

    @field_validator("database_url", mode="before")
    @classmethod
    def _use_asyncpg_driver(cls, v: object) -> object:
        # Managed Postgres providers (e.g. Render) hand out postgres:// or
        # postgresql:// URLs; SQLAlchemy async needs the asyncpg driver named.
        if isinstance(v, str):
            for prefix in ("postgres://", "postgresql://"):
                if v.startswith(prefix):
                    return "postgresql+asyncpg://" + v[len(prefix) :]
        return v

    @field_validator("data_encryption_key", mode="before")
    @classmethod
    def _urlsafe_fernet_key(cls, v: object) -> object:
        # Fernet needs urlsafe base64; some providers generate standard
        # base64 secrets, so re-encode those instead of failing at use.
        if isinstance(v, str) and ("+" in v or "/" in v):
            import base64

            try:
                raw = base64.b64decode(v, validate=True)
            except Exception:
                return v
            if len(raw) == 32:
                return base64.urlsafe_b64encode(raw).decode()
        return v

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, v: object) -> object:
        if isinstance(v, str) and not v.startswith("["):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def razorpay_enabled(self) -> bool:
        return bool(self.razorpay_key_id and self.razorpay_key_secret)

    def assert_production_safe(self) -> None:
        """Refuse to boot production with development secrets."""
        if not self.is_production:
            return
        problems = []
        if "dev-only" in self.jwt_secret.get_secret_value():
            problems.append("JWT_SECRET")
        if self.data_encryption_key.get_secret_value().startswith("ZGV2LW9ubHkt"):
            problems.append("DATA_ENCRYPTION_KEY")
        if not self.cookie_secure:
            problems.append("COOKIE_SECURE must be true")
        if problems:
            raise RuntimeError(f"Insecure production configuration: {', '.join(problems)}")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
