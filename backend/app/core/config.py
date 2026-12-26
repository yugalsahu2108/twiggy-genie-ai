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

    GEMINI_API_KEY: SecretStr | None = None
    GEMINI_MODEL: str = "gemini-3.5-flash"
    GROQ_API_KEY: SecretStr | None = None
    GROQ_MODEL: str = "openai/gpt-oss-120b"
    OPENROUTER_API_KEY: SecretStr | None = None
    OPENROUTER_MODEL: str = "openrouter/free"

    # Accept legacy .env fields without routing Genie requests to OpenAI.
    OPENAI_API_KEY: SecretStr | None = None
    OPENAI_MODEL: str = "gpt-4o-mini"
    OPENAI_BASE_URL: str = "https://api.openai.com/v1"


    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        hide_input_in_errors=True,
        )


settings = Setting()

