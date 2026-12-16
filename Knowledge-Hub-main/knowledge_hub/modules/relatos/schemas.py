import json
import math
import re
from datetime import datetime
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

Visibilidade = Literal["privado", "colecao", "publico"]
Metadados = dict[str, str | int | float | bool | None]

TITULO_MAX = 200
CONTEUDO_MAX = 50_000
METADADOS_MAX_CHAVES = 30
METADADOS_CHAVE_MAX = 50
METADADOS_TEXTO_MAX = 1_000
METADADOS_BYTES_MAX = 16 * 1024
TRECHO_MAX = 280
_CHAVE_RE = re.compile(r"[A-Za-z0-9_]+")
CHAVE_EXTERNA_MAX = 120
# Usada sempre com fullmatch: `$` aceitaria uma quebra de linha no fim.
_CHAVE_EXTERNA_RE = re.compile(r"[A-Za-z0-9._:-]{1,120}")


def chave_externa_valida(v: str) -> bool:
    return _CHAVE_EXTERNA_RE.fullmatch(v) is not None


class _Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _titulo(v: str) -> str:
    v = v.strip()
    if not 1 <= len(v) <= TITULO_MAX:
        raise ValueError("titulo fora do tamanho permitido")
    return v


def _conteudo(v: str) -> str:
    if not v.strip() or len(v) > CONTEUDO_MAX:
        raise ValueError("conteudo fora do tamanho permitido")
    return v


def _metadados(v: Metadados) -> Metadados:
    if len(v) > METADADOS_MAX_CHAVES:
        raise ValueError("metadados com chaves demais")
    for chave, valor in v.items():
        if not 1 <= len(chave) <= METADADOS_CHAVE_MAX or not _CHAVE_RE.fullmatch(chave):
            raise ValueError("chave de metadados invalida")
        if isinstance(valor, str) and len(valor) > METADADOS_TEXTO_MAX:
            raise ValueError("texto de metadados longo demais")
        if isinstance(valor, float) and not math.isfinite(valor):
            raise ValueError("numero de metadados invalido")
    if len(json.dumps(v, ensure_ascii=False).encode("utf-8")) > METADADOS_BYTES_MAX:
        raise ValueError("metadados grandes demais")
    return v


class RelatoCriarIn(_Entrada):
    titulo: str
    conteudo: str
    visibilidade: Visibilidade = "privado"
    ocorrido_em: AwareDatetime | None = None
    metadados: Metadados | None = None
    chave_externa: str | None = None

    _v_titulo = field_validator("titulo")(_titulo)
    _v_conteudo = field_validator("conteudo")(_conteudo)

    @field_validator("metadados")
    @classmethod
    def _v_metadados(cls, v: Metadados | None) -> Metadados | None:
        return None if v is None else _metadados(v)

    @field_validator("chave_externa")
    @classmethod
    def _v_chave_externa(cls, v: str | None) -> str | None:
        if v is not None and not chave_externa_valida(v):
            raise ValueError("chave_externa invalida")
        return v


class RelatoAlterarIn(_Entrada):
    """Parcial: omitir mantem; `ocorrido_em` e `metadados` aceitam null para limpar."""

    titulo: str | None = None
    conteudo: str | None = None
    visibilidade: Visibilidade | None = None
    ocorrido_em: AwareDatetime | None = None
    metadados: Metadados | None = None

    @model_validator(mode="after")
    def _parcial(self) -> "RelatoAlterarIn":
        enviados = self.model_fields_set
        if not enviados:
            raise ValueError("corpo vazio")
        for campo in ("titulo", "conteudo", "visibilidade"):
            if campo in enviados and getattr(self, campo) is None:
                raise ValueError("campo nao aceita null")
        if self.titulo is not None:
            self.titulo = _titulo(self.titulo)
        if self.conteudo is not None:
            self.conteudo = _conteudo(self.conteudo)
        if self.metadados is not None:
            _metadados(self.metadados)
        return self


class AutorOut(BaseModel):
    id: int
    nome: str


class RelatoOut(BaseModel):
    id: int
    autor: AutorOut
    titulo: str
    conteudo: str
    visibilidade: Visibilidade
    fonte: Literal["manual", "integracao", "migracao"]
    ocorrido_em: datetime | None
    metadados: dict[str, Any] | None
    criado_em: datetime
    atualizado_em: datetime
    pode_alterar: bool


class RelatoResumoOut(BaseModel):
    id: int
    autor: AutorOut
    titulo: str
    trecho: str
    visibilidade: Visibilidade
    criado_em: datetime
    atualizado_em: datetime


class PaginaRelatosOut(BaseModel):
    itens: list[RelatoResumoOut]
    proximo_antes_de_id: int | None = None
