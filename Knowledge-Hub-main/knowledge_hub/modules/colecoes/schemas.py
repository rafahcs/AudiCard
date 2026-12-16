from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from knowledge_hub.modules.relatos.schemas import AutorOut

TipoColecao = Literal["pessoal", "coletiva"]
Papel = Literal["dono", "membro"]

NOME_MAX = 120
DESCRICAO_MAX = 2000
EMAIL_MAX = 254


class _Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _nome(v: str) -> str:
    v = v.strip()
    if not 1 <= len(v) <= NOME_MAX:
        raise ValueError("nome fora do tamanho permitido")
    return v


def _descricao(v: str | None) -> str | None:
    if v is not None and len(v) > DESCRICAO_MAX:
        raise ValueError("descricao longa demais")
    return v


class ColecaoCriarIn(_Entrada):
    nome: str
    descricao: str | None = None
    tipo: TipoColecao

    _v_nome = field_validator("nome")(_nome)
    _v_descricao = field_validator("descricao")(_descricao)


class ColecaoAlterarIn(_Entrada):
    """Parcial: omitir mantem; `descricao` aceita null para limpar. Tipo e dono nao sao alteraveis."""

    nome: str | None = None
    descricao: str | None = None

    @model_validator(mode="after")
    def _parcial(self) -> "ColecaoAlterarIn":
        enviados = self.model_fields_set
        if not enviados:
            raise ValueError("corpo vazio")
        if "nome" in enviados:
            if self.nome is None:
                raise ValueError("nome nao aceita null")
            self.nome = _nome(self.nome)
        _descricao(self.descricao)
        return self


class MembroIn(_Entrada):
    email: str

    @field_validator("email")
    @classmethod
    def _v_email(cls, v: str) -> str:
        v = v.strip()
        if not 1 <= len(v) <= EMAIL_MAX:
            raise ValueError("email fora do tamanho permitido")
        return v


class VinculoIn(_Entrada):
    relato_id: int


class ColecaoOut(BaseModel):
    id: int
    nome: str
    descricao: str | None
    tipo: TipoColecao
    dono: AutorOut
    meu_papel: Papel
    criado_em: datetime
    atualizado_em: datetime


class MembroOut(BaseModel):
    usuario: AutorOut
    papel: Papel
    adicionado_em: datetime


class ColecaoDoRelatoOut(BaseModel):
    id: int
    nome: str


class ColecaoNoCardOut(BaseModel):
    id: int
    nome: str
    tipo: TipoColecao


class ColecoesDoRelatoOut(BaseModel):
    relato_id: int
    colecoes: list[ColecaoNoCardOut]
