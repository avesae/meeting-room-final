from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://rooms:rooms@localhost:5432/rooms"
    calendar_base_url: str = "http://localhost:9000"
    jwt_secret: str = ""
    demo_seed: bool = True
    booking_expiry_seconds: int = 900
    cleanup_interval_seconds: float = 5


settings = Settings()
