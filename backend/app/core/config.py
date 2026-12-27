import os
from typing import Any, List, Optional, Type, Union
from urllib.parse import urlparse
from pydantic import AnyHttpUrl, field_validator, model_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict


LOCAL_DB_HOSTS = {"", "localhost", "127.0.0.1", "::1", "db", "postgres", "host.docker.internal"}


def is_local_db_host(host: Optional[str]) -> bool:
    """Return True if database hostname refers to a local or Docker-compose development host."""
    if not host:
        return True
    normalized = host.strip().lower().strip("[]")
    return normalized in LOCAL_DB_HOSTS


def assert_safe_database_target(
    database_url: str,
    environment: str,
    allow_remote_dev: bool = False,
    exc_cls: Type[Exception] = RuntimeError,
) -> None:
    """
    Enforce environment-to-database isolation:
    - production: PostgreSQL required; SQLite is strictly prohibited.
    - development/testing: Remote/production PostgreSQL hosts are blocked to prevent
      accidental local writes against live production data.
    """
    env = (environment or "").strip().lower()
    clean_url = (database_url or "").strip().strip("'\"")

    if not clean_url:
        raise exc_cls("DATABASE_URL must be configured.")

    if env == "production":
        if clean_url.startswith("sqlite"):
            raise exc_cls(
                "FATAL CONFIGURATION ERROR: Attempting to run in production mode with a SQLite database. "
                "PostgreSQL is required in production. Set DATABASE_URL to a valid PostgreSQL connection URI."
            )
        return

    if env in ("development", "testing"):
        if clean_url.startswith("sqlite"):
            return
        parsed = urlparse(clean_url)
        host = parsed.hostname
        if not is_local_db_host(host):
            if env == "development" and allow_remote_dev:
                return
            raise exc_cls(
                f"FATAL ISOLATION GUARD: Refusing to connect '{env}' environment to remote database host '{host}'. "
                "Local development and automated tests must target a local database (SQLite or localhost PostgreSQL)."
            )

class Settings(BaseSettings):
    PROJECT_NAME: str = "Teakees Real Estate CRM"
    ENVIRONMENT: str = "development"
    # SECRET_KEY must be provided via environment in production; no safe default.
    SECRET_KEY: str = ""
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 120
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    DATABASE_URL: str = "sqlite:///./teakees_crm.db"
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 10
    DB_POOL_TIMEOUT: int = 30

    CORS_ORIGINS: Union[List[str], str] = [
        "https://teakeesestate-1.onrender.com",
        "https://crm.testate.in",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    PUBLIC_UPLOAD_DIR: str = "./uploads/public"
    PRIVATE_UPLOAD_DIR: str = "./uploads/private"
    # Base upload directory used for static file serving (public files). Private files are stored separately.
    UPLOAD_DIR: str = "./uploads"

    MAIL_USERNAME: str = "admin@testate.in"
    MAIL_PASSWORD: str = ""
    MAIL_FROM: str = "admin@testate.in"
    MAIL_PORT: int = 587
    MAIL_SERVER: str = "smtp.gmail.com"
    MAIL_FROM_NAME: str = "Teakees CRM"
    MAIL_STARTTLS: bool = True
    MAIL_SSL_TLS: bool = False
    USE_CREDENTIALS: bool = False
    FRONTEND_URL: str = "http://localhost:3000"

    @field_validator("CORS_ORIGINS", mode="before")
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        raw_list: List[str] = []
        if isinstance(v, str):
            v_str = v.strip()
            if v_str.startswith("[") and v_str.endswith("]"):
                import json
                try:
                    parsed = json.loads(v_str)
                    if isinstance(parsed, list):
                        raw_list = [str(item) for item in parsed]
                except Exception:
                    import ast
                    try:
                        parsed = ast.literal_eval(v_str)
                        if isinstance(parsed, (list, tuple, set)):
                            raw_list = [str(item) for item in parsed]
                    except Exception:
                        pass
            if not raw_list:
                raw_list = [i.strip() for i in v_str.split(",") if i.strip()]
        elif isinstance(v, (list, tuple, set)):
            raw_list = [str(item) for item in v]
        else:
            raw_list = ["*"]

        # Clean and normalize each origin (strip quotes, whitespace, trailing slashes)
        cleaned: List[str] = []
        for origin in raw_list:
            clean = origin.strip().strip("'\"").strip()
            # If origin is a full URL, strip trailing slash (browsers send Origin without trailing slash)
            if clean and clean != "*":
                clean = clean.rstrip("/")
            if clean and clean not in cleaned:
                cleaned.append(clean)

        return cleaned or ["*"]

    @property
    def is_production(self) -> bool:
        return (self.ENVIRONMENT or "").lower() == "production"

    @model_validator(mode="after")
    def validate_production_secret(self) -> "Settings":
        env = (self.ENVIRONMENT or "").lower()
        allow_remote = os.getenv("ALLOW_REMOTE_DB_IN_DEV", "").strip().lower() in ("1", "true", "yes")
        assert_safe_database_target(
            self.DATABASE_URL,
            env,
            allow_remote_dev=allow_remote,
            exc_cls=ValueError,
        )
        if env == "production":
            if not self.SECRET_KEY or not self.SECRET_KEY.strip():
                raise ValueError("FATAL SECURITY CONFIGURATION: SECRET_KEY must be set in production environment.")
            if len(self.SECRET_KEY) < 32:
                raise ValueError("FATAL SECURITY CONFIGURATION: SECRET_KEY must be at least 32 characters long in production.")
            weak_keywords = ["replace", "secret-key-2026", "secret", "password", "changeme", "admin123"]
            if any(weak in self.SECRET_KEY.lower() for weak in weak_keywords):
                raise ValueError(
                    "FATAL SECURITY CONFIGURATION: In production mode, a cryptographically random SECRET_KEY must be provided in the environment. Weak or development fallback secrets are strictly prohibited."
                )
        elif not self.SECRET_KEY and env in ("development", "testing"):
            # Safe predictable key for development / testing when env var omitted
            self.SECRET_KEY = "dev-secret-key-for-local-development-testing-purposes-min32chars"

        if self.UPLOAD_DIR and self.UPLOAD_DIR != "./uploads":
            if self.PUBLIC_UPLOAD_DIR == "./uploads/public":
                self.PUBLIC_UPLOAD_DIR = os.path.join(self.UPLOAD_DIR, "public")
            if self.PRIVATE_UPLOAD_DIR == "./uploads/private":
                self.PRIVATE_UPLOAD_DIR = os.path.join(self.UPLOAD_DIR, "private")
        return self

    model_config = SettingsConfigDict(
        env_file=(
            ".env",
            "backend/.env",
            os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "backend", ".env"),
            os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), ".env"),
        ),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore"
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Exclude local .env files during automated tests so test suites stay completely isolated."""
        env = os.getenv("ENVIRONMENT", "").strip().lower()
        if env == "testing" or os.getenv("PYTEST_CURRENT_TEST"):
            return init_settings, env_settings, file_secret_settings
        return init_settings, env_settings, dotenv_settings, file_secret_settings

settings = Settings()

