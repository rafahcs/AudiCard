import unicodedata
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from knowledge_hub.modules.relatos.schemas import AutorOut, PaginaRelatosOut

TERMO_MAX = 100
DESCRICAO_MAX = 500
SINONIMOS_MAX = 49  # 50 termos por conceito, contando o preferido


class TermoInvalido(ValueError):
    pass


def normalizar_termo(valor: str) -> str:
    """NFKC, espacos internos reduzidos a um, sem espacos nas pontas. Mantem acento e caixa.

    Levanta `TermoInvalido` se ficar vazio, passar de 100 caracteres ou tiver caractere de controle.
    """
    texto = " ".join(unicodedata.normalize("NFKC", valor).split())
    if not 1 <= len(texto) <= TERMO_MAX:
        raise TermoInvalido("termo fora do tamanho permitido")
    if any(unicodedata.category(c).startswith("C") for c in texto):
        raise TermoInvalido("termo com caractere de controle")
    return texto


def chave_comparacao(termo: str) -> str:
    """Aproxima a collation utf8mb4_0900_ai_ci (sem acento, sem caixa) para detectar repeticao na mesma lista."""
    decomposto = unicodedata.normalize("NFKD", termo)
    return "".join(c for c in decomposto if not unicodedata.combining(c)).casefold()


def _descricao(v: str | None) -> str | None:
    if v is None:
        return None
    v = v.strip()
    if len(v) > DESCRICAO_MAX:
        raise ValueError("descricao longa demais")
    return v or None


class _Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConceitoCriarIn(_Entrada):
    termo_preferido: str
    sinonimos: list[str] = Field(default_factory=list, max_length=SINONIMOS_MAX)
    descricao: str | None = None

    _v_preferido = field_validator("termo_preferido")(normalizar_termo)
    _v_descricao = field_validator("descricao")(_descricao)

    @field_validator("sinonimos")
    @classmethod
    def _v_sinonimos(cls, v: list[str]) -> list[str]:
        return [normalizar_termo(t) for t in v]

    @model_validator(mode="after")
    def _sem_repeticao(self) -> "ConceitoCriarIn":
        chaves = [chave_comparacao(t) for t in [self.termo_preferido, *self.sinonimos]]
        if len(set(chaves)) != len(chaves):
            raise ValueError("termo repetido na lista")
        return self


class ConceitoAlterarIn(_Entrada):
    descricao: str | None = None

    _v_descricao = field_validator("descricao")(_descricao)

    @model_validator(mode="after")
    def _nao_vazio(self) -> "ConceitoAlterarIn":
        if not self.model_fields_set:
            raise ValueError("corpo vazio")
        return self


class TermoCriarIn(_Entrada):
    termo: str

    _v_termo = field_validator("termo")(normalizar_termo)


class VincularIn(_Entrada):
    conceito_id: int


class TermoOut(BaseModel):
    id: int
    termo: str
    preferido: bool


class ConceitoOut(BaseModel):
    id: int
    termo_preferido: str
    termos: list[TermoOut]
    descricao: str | None
    criado_por: AutorOut
    criado_em: datetime
    pode_editar: bool


class PaginaConceitosOut(BaseModel):
    itens: list[ConceitoOut]
    proximo_antes_de_id: int | None = None


class RelatosPorTermoOut(BaseModel):
    conceito: ConceitoOut | None
    relatos: PaginaRelatosOut
