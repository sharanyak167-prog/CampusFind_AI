from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    DATABASE_URL: str = f"sqlite:///{(BASE_DIR / 'campusfind_ai.db').as_posix()}"
    SECRET_KEY: str = "campusfind-ai-dev-secret-key-change-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440

    UPLOAD_DIR: Path = BASE_DIR / "uploads"

    # AI Matching settings
    ENABLE_TRANSFORMER_MODELS: bool = True
    NLP_MODEL_NAME: str = "all-MiniLM-L6-v2"
    CLIP_MODEL_NAME: str = "openai/clip-vit-base-patch32"
    MIN_MATCH_THRESHOLD: float = 0.35


settings = Settings()
settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
