from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://nectivra:change-me@localhost:5432/nectivra_atlas"
    cors_origins: str = "http://localhost:5173"
    app_env: Literal["development", "staging", "production"] = "development"
    jwt_secret: str = "development-only-change-me"
    access_token_minutes: int = 15
    refresh_token_days: int = 30
    refresh_cookie_secure: bool = False
    refresh_cookie_samesite: Literal["lax", "strict", "none"] = "lax"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @model_validator(mode="after")
    def validate_environment(self) -> "Settings":
        if self.app_env == "production":
            if not self.jwt_secret or len(self.jwt_secret) < 32:
                raise ValueError("JWT_SECRET must be at least 32 characters in production")
            if self.jwt_secret in {"development-only-change-me", "change-me"}:
                raise ValueError("Insecure JWT_SECRET is not allowed in production")
            if not self.refresh_cookie_secure:
                raise ValueError("REFRESH_COOKIE_SECURE must be true in production")
            if self.refresh_cookie_samesite == "none" and not self.refresh_cookie_secure:
                raise ValueError("Secure cookies are required for SameSite=None")
        if not self.cors_origin_list:
            raise ValueError("CORS_ORIGINS must contain at least one explicit origin")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
