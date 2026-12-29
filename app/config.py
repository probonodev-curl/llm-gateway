from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    provider: str = "ollama"
    ollama_url: str = "http://localhost:11434"
    default_model: str = "llama3.2:3b"
    cloud_base_url: str = ""
    cloud_api_key: str = ""
    cloud_model: str = ""
    redis_url: str = "redis://localhost:6379/0"
    database_url: str = "sqlite:///./gateway.db"
    rate_limit_per_minute: int = 10
    cache_ttl_seconds: int = 3600
    admin_secret: str = "change-me"

    model_config = {"env_file": ".env"}


settings = Settings()
