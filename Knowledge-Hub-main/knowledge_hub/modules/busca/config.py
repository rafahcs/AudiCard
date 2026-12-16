"""Configuracao da busca (fase 7, secao 7).

O gerador de consultas usa a mesma `EmbeddingSettings` da fase 6 (lista fechada de hosts locais):
com `OLLAMA_BASE_URL` externa, `create_app()` falha e a API nao sobe.
"""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from knowledge_hub.modules.embeddings import service as embeddings
from knowledge_hub.modules.embeddings.config import EmbeddingSettings
from knowledge_hub.modules.embeddings.ollama import GeradorEmbeddings


class BuscaSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", hide_input_in_errors=True)

    busca_ollama_timeout: float = Field(15, ge=1, le=60)
    busca_similaridade_minima: float = Field(0.45, ge=0, le=1)  # calibrado com bge-m3 em 2026-12-11 (PLANO.md)
    busca_candidatos: int = Field(100, ge=10, le=500)


@lru_cache
def get_busca_settings() -> BuscaSettings:
    return BuscaSettings()


@lru_cache
def get_gerador_de_consulta() -> GeradorEmbeddings:
    """Cliente do Ollama para vetores de consulta, com o timeout proprio da busca."""
    return embeddings.criar_gerador_de_consulta(get_busca_settings().busca_ollama_timeout)


@lru_cache
def modelo_de_embedding() -> str:
    """Modelo dos vetores de relato (o mesmo da indexacao)."""
    return EmbeddingSettings().embedding_model
