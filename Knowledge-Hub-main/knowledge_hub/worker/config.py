from pathlib import Path

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class WorkerSettings(BaseSettings):
    """Configuracao propria do worker; sem banco, para o healthcheck nao depender dele."""

    model_config = SettingsConfigDict(env_prefix="WORKER_", env_file=None, extra="ignore")

    poll_interval: float = Field(5, gt=0, le=60)
    heartbeat_file: Path = Path("/tmp/knowledge_hub_worker.heartbeat")
    # Deve passar de 2 * poll_interval mais o pior caso de um job (a chamada ao Ollama, ate
    # OLLAMA_TIMEOUT); o heartbeat e tocado entre um job e outro.
    heartbeat_max_age: float = Field(90, gt=0)
    # Job `executando` alem deste tempo e considerado preso e volta a `pendente` (fase 6, 6.4).
    job_lease: float = Field(600, gt=0)
    # Variavel sem prefixo (a mesma do cliente do Ollama); validada aqui so para o calculo acima.
    ollama_timeout: float = Field(60, ge=1, le=600, validation_alias=AliasChoices("OLLAMA_TIMEOUT"))

    @model_validator(mode="after")
    def _limites_coerentes(self) -> "WorkerSettings":
        if self.heartbeat_max_age <= 2 * self.poll_interval + self.ollama_timeout:
            raise ValueError("heartbeat_max_age deve ser maior que 2 * poll_interval + OLLAMA_TIMEOUT")
        if self.job_lease <= self.ollama_timeout:
            raise ValueError("job_lease deve ser maior que OLLAMA_TIMEOUT")
        return self
