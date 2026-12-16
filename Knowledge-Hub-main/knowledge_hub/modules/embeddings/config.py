"""Configuracao dos embeddings (fase 6, secao 5.4).

A lista fechada de hosts e a garantia de "nada sai do ambiente local": mesmo um `.env` errado
nao aponta o worker para fora. Mudar a lista exige mudar o codigo (e revisao).
"""

import re
from urllib.parse import urlsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

HOSTS_PERMITIDOS = frozenset({"host.docker.internal", "localhost", "127.0.0.1", "::1", "ollama"})
_MODELO_RE = re.compile(r"^[A-Za-z0-9._:-]{1,100}$")


class EmbeddingSettings(BaseSettings):
    # hide_input_in_errors: a URL configurada nunca aparece em mensagens de validacao.
    model_config = SettingsConfigDict(env_file=None, extra="ignore", hide_input_in_errors=True)

    ollama_base_url: str = "http://host.docker.internal:11434"
    embedding_model: str = "bge-m3"
    embedding_dimensao: int = Field(1024, ge=1, le=4096)
    embedding_contexto: int = Field(8192, ge=1)
    ollama_timeout: float = Field(60, ge=1, le=600)

    @field_validator("ollama_base_url")
    @classmethod
    def _url_local(cls, v: str) -> str:
        # Mensagens fixas: nunca repetem o valor recebido.
        try:
            partes = urlsplit(v)
            host = partes.hostname
            partes.port  # noqa: B018 - valida a porta (levanta ValueError se invalida)
        except ValueError:
            raise ValueError("OLLAMA_BASE_URL invalida") from None
        if partes.scheme not in ("http", "https"):
            raise ValueError("OLLAMA_BASE_URL deve usar http ou https")
        if host is None or host.lower() not in HOSTS_PERMITIDOS:
            raise ValueError("OLLAMA_BASE_URL deve apontar para um host local permitido")
        if partes.username is not None or partes.password is not None or "@" in partes.netloc:
            raise ValueError("OLLAMA_BASE_URL nao pode ter usuario ou senha")
        if partes.path not in ("", "/") or partes.query or partes.fragment or "?" in v or "#" in v:
            raise ValueError("OLLAMA_BASE_URL nao pode ter caminho, consulta ou fragmento")
        return v.rstrip("/")

    @field_validator("embedding_model")
    @classmethod
    def _modelo_valido(cls, v: str) -> str:
        if not _MODELO_RE.fullmatch(v):
            raise ValueError("EMBEDDING_MODEL invalido")
        return v
