import re
import unicodedata
from datetime import datetime
from typing import Literal

from datetime import UTC

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

EMAIL_MAX = 254
SENHA_MIN = 5
SENHA_MAX = 128
CODIGO_MAX = 64
_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
EMAIL_RE = re.compile(rf"^[A-Za-z0-9.!#$%&'*+/=?^_`{{|}}~-]+@{_LABEL}(?:\.{_LABEL})+$")


def _email_valido(valor: str) -> str:
    valor = valor.strip()
    if len(valor) > EMAIL_MAX or not EMAIL_RE.fullmatch(valor):
        raise ValueError("e-mail invalido")
    return valor


class _Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CadastroIn(_Entrada):
    email: str
    nome: str = Field(min_length=1, max_length=120)
    senha: SecretStr

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        return _email_valido(v)

    @field_validator("nome")
    @classmethod
    def _nome(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("nome vazio")
        return v

    @model_validator(mode="after")
    def _senha(self) -> "CadastroIn":
        senha = self.senha.get_secret_value()
        if not SENHA_MIN <= len(senha) <= SENHA_MAX:
            raise ValueError("senha fora do tamanho permitido")
        normal = unicodedata.normalize("NFKC", senha).casefold()
        if normal == self.email.strip().casefold():
            raise ValueError("senha igual ao e-mail")
        return self


class LoginIn(_Entrada):
    # Sem regex de formato: qualquer e-mail mal formado cai no mesmo 401 do login.
    email: str = Field(max_length=EMAIL_MAX)
    senha: SecretStr

    @field_validator("senha")
    @classmethod
    def _senha(cls, v: SecretStr) -> SecretStr:
        if not 1 <= len(v.get_secret_value()) <= SENHA_MAX:
            raise ValueError("senha fora do tamanho permitido")
        return v


class TokenOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class UsuarioCriarIn(CadastroIn):
    """Criacao por um admin: igual ao cadastro, mais o papel (so a rota de admin aceita)."""

    papel: Literal["usuario", "admin"] = "usuario"


class SenhaTrocarIn(_Entrada):
    senha_atual: SecretStr
    senha_nova: SecretStr

    @field_validator("senha_atual")
    @classmethod
    def _atual(cls, v: SecretStr) -> SecretStr:
        if not 1 <= len(v.get_secret_value()) <= SENHA_MAX:
            raise ValueError("senha fora do tamanho permitido")
        return v

    @field_validator("senha_nova")
    @classmethod
    def _nova(cls, v: SecretStr) -> SecretStr:
        if not SENHA_MIN <= len(v.get_secret_value()) <= SENHA_MAX:
            raise ValueError("senha fora do tamanho permitido")
        return v


class RecuperarSenhaIn(_Entrada):
    # Sem regex de formato no e-mail nem no codigo: entrada mal formada cai no mesmo 400 de codigo errado.
    email: str = Field(max_length=EMAIL_MAX)
    codigo: SecretStr
    senha_nova: SecretStr

    @field_validator("codigo")
    @classmethod
    def _codigo(cls, v: SecretStr) -> SecretStr:
        if not 1 <= len(v.get_secret_value()) <= CODIGO_MAX:
            raise ValueError("codigo fora do tamanho permitido")
        return v

    @model_validator(mode="after")
    def _senha(self) -> "RecuperarSenhaIn":
        senha = self.senha_nova.get_secret_value()
        if not SENHA_MIN <= len(senha) <= SENHA_MAX:
            raise ValueError("senha fora do tamanho permitido")
        if unicodedata.normalize("NFKC", senha).casefold() == self.email.strip().casefold():
            raise ValueError("senha igual ao e-mail")
        return self


class CodigoRecuperacaoGerarIn(_Entrada):
    senha_atual: SecretStr

    @field_validator("senha_atual")
    @classmethod
    def _atual(cls, v: SecretStr) -> SecretStr:
        if not 1 <= len(v.get_secret_value()) <= SENHA_MAX:
            raise ValueError("senha fora do tamanho permitido")
        return v


class SenhaDefinirIn(_Entrada):
    senha_nova: SecretStr

    @field_validator("senha_nova")
    @classmethod
    def _nova(cls, v: SecretStr) -> SecretStr:
        if not SENHA_MIN <= len(v.get_secret_value()) <= SENHA_MAX:
            raise ValueError("senha fora do tamanho permitido")
        return v


class CodigoRecuperacaoOut(BaseModel):
    codigo_recuperacao: str


class UsuarioAtivoIn(_Entrada):
    ativo: bool


class TokenApiCriarIn(_Entrada):
    nome: str = Field(min_length=1, max_length=100)
    expira_em: AwareDatetime | None = None

    @field_validator("nome")
    @classmethod
    def _nome(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("nome vazio")
        return v

    @field_validator("expira_em")
    @classmethod
    def _futuro(cls, v: datetime | None) -> datetime | None:
        if v is not None and v.astimezone(UTC) <= datetime.now(UTC):
            raise ValueError("expira_em deve estar no futuro")
        return v


class TokenApiOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nome: str
    prefixo: str
    criado_em: datetime
    expira_em: datetime | None
    revogado_em: datetime | None
    ultimo_uso_em: datetime | None


class TokenApiCriadoOut(TokenApiOut):
    token: str  # unico lugar em que o token em claro aparece


class UsuarioOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    nome: str
    papel: Literal["usuario", "admin"]
    ativo: bool
    criado_em: datetime


class UsuarioCadastradoOut(UsuarioOut):
    codigo_recuperacao: str  # unico momento, alem das rotas de geracao, em que o codigo aparece


class UsuarioMeOut(UsuarioOut):
    tem_codigo_recuperacao: bool
