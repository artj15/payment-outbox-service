from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    postgres_host: str = Field(default="localhost")
    postgres_port: int = Field(default=5432)
    postgres_db: str = Field(default="payments")
    postgres_user: str = Field(default="postgres")
    postgres_password: str = Field(default="postgres")

    rabbit_url: str = Field(default="amqp://guest:guest@localhost:5672/")
    api_key: str = Field(default="dev")

    outbox_poll_interval_sec: float = 1.0
    payments_exchange: str = "payments"
    payments_routing_key: str = "payments.new"
    payments_dlq_queue: str = "payments.new.dlq"
    payments_test_queue: str = "payments.new.test"

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
