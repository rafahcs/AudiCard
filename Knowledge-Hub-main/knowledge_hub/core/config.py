from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    database_url: str
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    environment: Literal["dev", "test", "prod"] = "dev"
    db_connect_timeout: int = Field(5, ge=1, le=30)
    db_read_timeout: int = Field(10, ge=1, le=300)
    health_db_timeout: float = Field(2, gt=0, le=10)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]


class AuthSettings(BaseSettings):
    """Autenticacao; separada de Settings para worker e Alembic nao exigirem o segredo."""

    model_config = SettingsConfigDict(env_file=None, extra="ignore", hide_input_in_errors=True)

    jwt_secret_key: SecretStr
    jwt_expire_minutes: int = Field(480, ge=1, le=1440)
    jwt_issuer: str = Field("knowledge-hub", min_length=1, max_length=64)
    argon2_time_cost: int = Field(3, ge=1, le=10)
    argon2_memory_cost_kib: int = Field(65536, ge=8192, le=1048576)
    argon2_parallelism: int = Field(4, ge=1, le=16)
    cadastro_aberto: bool = True
    tokens_api_max_ativos: int = Field(20, ge=1, le=1000)

    @field_validator("jwt_secret_key")
    @classmethod
    def _segredo_forte(cls, v: SecretStr) -> SecretStr:
        valor = v.get_secret_value()
        if len(valor) < 32:
            raise ValueError("JWT_SECRET_KEY deve ter ao menos 32 caracteres")
        if "CHANGE_ME" in valor:
            raise ValueError("JWT_SECRET_KEY nao pode conter o placeholder CHANGE_ME")
        return v


@lru_cache
def get_auth_settings() -> AuthSettings:
    return AuthSettings()  # type: ignore[call-arg]
