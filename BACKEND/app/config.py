from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import field_validator
from typing import List, Union, Any
import os
import json

DEFAULT_INSECURE_SECRET = "vigbot-super-secret-production-key-change-in-prod-12345"

class Settings(BaseSettings):
    APP_NAME: str = "VIGBOT API"
    APP_VERSION: str = "1.0.0"
    API_V1_PREFIX: str = "/api/v1"
    ENVIRONMENT: str = os.getenv("ENVIRONMENT", "development")

    # Security
    SECRET_KEY: str = os.getenv("SECRET_KEY", DEFAULT_INSECURE_SECRET)
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 24 hours
    REFRESH_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days
    AUTH_MAX_FAILED_ATTEMPTS: int = int(os.getenv("AUTH_MAX_FAILED_ATTEMPTS", "5"))
    AUTH_LOCKOUT_SECONDS: int = int(os.getenv("AUTH_LOCKOUT_SECONDS", "300"))
    CHAT_RATE_LIMIT_PER_MIN: int = int(os.getenv("CHAT_RATE_LIMIT_PER_MIN", "120"))
    AUTH_RATE_LIMIT_PER_MIN: int = int(os.getenv("AUTH_RATE_LIMIT_PER_MIN", "60"))
    MAX_REQUEST_BODY_BYTES: int = int(os.getenv("MAX_REQUEST_BODY_BYTES", str(1024 * 1024)))
    MAX_CHAT_BODY_BYTES: int = int(os.getenv("MAX_CHAT_BODY_BYTES", "65536"))
    # Learned feedback remediation governance switches
    ENABLE_LEARNED_REMEDIATIONS: bool = os.getenv("ENABLE_LEARNED_REMEDIATIONS", "true").strip().lower() == "true"
    REMEDIATION_REQUIRE_APPROVAL: bool = (
        os.getenv(
            "REMEDIATION_REQUIRE_APPROVAL",
            "true" if os.getenv("ENVIRONMENT", "development").strip().lower() in ("production", "prod") else "false",
        ).strip().lower()
        == "true"
    )
    REMEDIATION_DEFAULT_TTL_DAYS: int = int(os.getenv("REMEDIATION_DEFAULT_TTL_DAYS", "30"))
    ADMIN_USERNAME: str = os.getenv("ADMIN_USERNAME", "admin")
    ADMIN_PASSWORD_HASH: str = os.getenv("ADMIN_PASSWORD_HASH", "")

    @property
    def IS_PRODUCTION(self) -> bool:
        return (self.ENVIRONMENT or "").strip().lower() == "production"

    def get_migration_database_url(self) -> str:
        """
        Resolves DDL migration DB URL, strictly preferring DATABASE_URL_UNPOOLED over pooled DATABASE_URL.
        Normalizes postgres:// / postgresql:// for SQLAlchemy 2 + psycopg.
        """
        raw_url = (
            os.getenv("ALEMBIC_DATABASE_URL", "").strip()
            or (self.DATABASE_URL_UNPOOLED or "").strip()
            or (self.DATABASE_URL or "").strip()
            or "sqlite:///database/vigbot.db"
        )
        if raw_url.startswith("postgres://"):
            return "postgresql+psycopg://" + raw_url[len("postgres://"):]
        if raw_url.startswith("postgresql://") and "+psycopg" not in raw_url:
            return "postgresql+psycopg://" + raw_url[len("postgresql://"):]
        return raw_url

    # Database: pooled DATABASE_URL for runtime, DATABASE_URL_UNPOOLED for migrations
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///database/vigbot.db" if os.path.exists(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "database", "vigbot.db"))) else "sqlite:///database/vigbot.db")
    DATABASE_URL_UNPOOLED: str = os.getenv("DATABASE_URL_UNPOOLED", "")
    USE_IN_MEMORY_DB: bool = os.getenv("USE_IN_MEMORY_DB", "false").lower() in ("true", "1", "yes")
    ENABLE_DB_AUTO_SEED: bool = (
        os.getenv(
            "ENABLE_DB_AUTO_SEED",
            "false" if os.getenv("ENVIRONMENT", "development").strip().lower() in ("production", "prod") else "true",
        ).strip().lower()
        in ("true", "1", "yes")
    )

    # LLM Provider Configuration (Primary: Gemini, disabled when ENABLE_GEMINI is false)
    ENABLE_GEMINI: bool = os.getenv("ENABLE_GEMINI", "false").lower() in ("true", "1", "yes")
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")

    # LLM Fallback Provider (Groq, disabled when ENABLE_GROQ is false)
    ENABLE_GROQ: bool = os.getenv("ENABLE_GROQ", "false").lower() in ("true", "1", "yes")
    GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")
    GROQ_MODEL: str = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")

    # ML Intent Classifier Configuration (Default: True in Production)
    USE_INTENT_CLASSIFIER: bool = os.getenv("USE_INTENT_CLASSIFIER", "true").lower() in ("true", "1", "yes")
    ALLOW_PIPELINE_TEST_MODEL: bool = os.getenv("ALLOW_PIPELINE_TEST_MODEL", "false").lower() in ("true", "1", "yes")
    INTENT_MODEL_PATH: str = os.getenv("INTENT_MODEL_PATH", "artifacts/intent_model.joblib")
    INTENT_CONFIG_PATH: str = os.getenv("INTENT_CONFIG_PATH", "artifacts/intent_config.json")

    # CORS
    FRONTEND_ORIGINS: Union[List[str], str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8000"
    ]

    @field_validator("FRONTEND_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Any) -> List[str]:
        if isinstance(v, str):
            v_str = v.strip()
            if not v_str:
                return []
            if v_str.startswith("[") and v_str.endswith("]"):
                try:
                    parsed = json.loads(v_str)
                    if isinstance(parsed, list):
                        return [str(item).strip() for item in parsed if str(item).strip()]
                except Exception:
                    pass
            return [i.strip() for i in v_str.split(",") if i.strip()]
        if isinstance(v, (list, tuple, set)):
            return [str(i).strip() for i in v if str(i).strip()]
        return [str(v)]

    model_config = SettingsConfigDict(
        env_file=(
            os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".env")),
            ".env"
        ),
        extra="allow"
    )

    def validate_production_security(self):
        if self.IS_PRODUCTION:
            if not self.SECRET_KEY or self.SECRET_KEY == DEFAULT_INSECURE_SECRET or len(self.SECRET_KEY.strip()) < 32:
                raise RuntimeError(
                    "CRITICAL SECURITY ERROR: Production requires a strong SECRET_KEY (>= 32 chars) distinct from the default."
                )
            if not self.FRONTEND_ORIGINS or any(o == "*" for o in self.FRONTEND_ORIGINS):
                raise RuntimeError(
                    "CRITICAL SECURITY ERROR: FRONTEND_ORIGINS must specify explicit origins (not '*') in production."
                )

settings = Settings()
settings.validate_production_security()
