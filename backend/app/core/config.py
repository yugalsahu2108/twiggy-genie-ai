from pathlib import Path

from pydantic import Field, HttpUrl, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR=Path(__file__).resolve().parents[2]


class Setting(BaseSettings):
    # Application configuration
    APP_NAME: str
    APP_ENV: str
    DEBUG: bool = False
    CORS_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000"
    ORDER_SIMULATOR_STEP_SECONDS: int = Field(default=30, ge=0)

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

    # Free OpenRouter models can take longer to return tool calls than paid
    # providers. Keep these configurable so a slow provider does not trigger
    # Genie’s local fallback prematurely.
    GENIE_ACTION_TIMEOUT_SECONDS: float = 20.0
    GENIE_SEARCH_TIMEOUT_SECONDS: float = 15.0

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

