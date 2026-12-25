from pathlib import Path

from pydantic import HttpUrl,SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR=Path(__file__).resolve().parents[2]


class Setting(BaseSettings):
    # Application configuration
    APP_NAME: str
    APP_ENV: str
    DEBUG: bool = False

    # Database configuration
    DB_HOST: str
    DB_PORT: int
    DB_NAME: str
    DB_USER: str
    DB_PASSWORD: SecretStr


     # Supabase Authentication
    SUPABASE_URL: HttpUrl
    SUPABASE_PUBLISHABLE_KEY: SecretStr


    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        hide_input_in_errors=True,
        )


settings = Setting()

