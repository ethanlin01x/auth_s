from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Data Platform PDP API"
    app_env: str = "development"
    debug: bool = True

    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/permission_app"

    jwt_secret_key: str = "dev_jwt_secret_key_change_me_in_production_32b"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 480

    default_admin_username: str = "admin"
    default_admin_password: str = "admin123"

    spicedb_endpoint: str = "localhost:50051"
    spicedb_preshared_key: str = "dev_spicedb_secret_key_change_me"
    spicedb_insecure: bool = True

    cors_origins: list[str] = ["http://localhost:5173"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
