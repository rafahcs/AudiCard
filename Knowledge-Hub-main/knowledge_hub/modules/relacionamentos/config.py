"""Configuracao da geracao de sugestoes (fase 8, secao 5.4). Lida pelo worker."""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class RelacionamentosSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", hide_input_in_errors=True)

    # Cosseno minimo entre dois relatos para virar sugestao. Rascunho da spec; calibrado na aceitacao.
    sugestoes_similaridade_minima: float = Field(0.62, ge=0, le=1)
    # Maximo de sugestoes novas por relato a cada geracao.
    sugestoes_por_relato: int = Field(5, ge=1, le=20)
