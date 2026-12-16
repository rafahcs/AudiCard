"""Primitivos de seguranca: senha (Argon2id) e JWT (HS256). Sem banco nem FastAPI."""

import base64
import hashlib
import secrets
import string
import unicodedata
import uuid
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from knowledge_hub.core.config import AuthSettings

PREFIXO_TOKEN_API = "khub_"
ALFABETO_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
CODIGO_RECUPERACAO_TAMANHO = 20
_ALFABETO_ID = string.ascii_letters + string.digits
ALGORITMO_JWT = "HS256"
_CLAIMS_OBRIGATORIAS = ["sub", "iat", "exp", "iss", "tv", "jti"]


class TokenInvalido(Exception):
    """Erro unico para qualquer JWT recusado (adulterado, expirado, formato, emissor...)."""


def _normalizar(senha: str) -> str:
    return unicodedata.normalize("NFKC", senha)


@lru_cache
def _hasher(time_cost: int, memory_cost: int, parallelism: int) -> PasswordHasher:
    return PasswordHasher(
        time_cost=time_cost, memory_cost=memory_cost, parallelism=parallelism, hash_len=32, salt_len=16
    )


def _hasher_de(settings: AuthSettings) -> PasswordHasher:
    return _hasher(settings.argon2_time_cost, settings.argon2_memory_cost_kib, settings.argon2_parallelism)


def hash_senha(senha: str, settings: AuthSettings) -> str:
    return _hasher_de(settings).hash(_normalizar(senha))


def verificar_senha(senha: str, hash_guardado: str, settings: AuthSettings) -> bool:
    """True so se a senha confere; qualquer erro (hash malformado, etc.) vira False."""
    try:
        return _hasher_de(settings).verify(hash_guardado, _normalizar(senha))
    except (VerificationError, InvalidHashError, ValueError, TypeError):
        return False


def precisa_rehash(hash_guardado: str, settings: AuthSettings) -> bool:
    try:
        return _hasher_de(settings).check_needs_rehash(hash_guardado)
    except (InvalidHashError, ValueError, TypeError):
        return True


@lru_cache
def _hash_ficticio(time_cost: int, memory_cost: int, parallelism: int) -> str:
    return _hasher(time_cost, memory_cost, parallelism).hash(secrets.token_urlsafe(32))


def hash_ficticio(settings: AuthSettings) -> str:
    """Hash descartavel com os mesmos parametros, para igualar o tempo quando nao ha hash real."""
    return _hash_ficticio(settings.argon2_time_cost, settings.argon2_memory_cost_kib, settings.argon2_parallelism)


def _agora(agora: datetime | None) -> datetime:
    return agora if agora is not None else datetime.now(UTC)


def criar_jwt(
    usuario_id: int, versao_token: int, settings: AuthSettings, agora: datetime | None = None
) -> tuple[str, int]:
    """Devolve (jwt, expires_in em segundos)."""
    emitido = _agora(agora)
    expira = emitido + timedelta(minutes=settings.jwt_expire_minutes)
    claims = {
        "sub": str(usuario_id),
        "iat": int(emitido.timestamp()),
        "exp": int(expira.timestamp()),
        "iss": settings.jwt_issuer,
        "tv": versao_token,
        "jti": str(uuid.uuid4()),
    }
    token = jwt.encode(claims, settings.jwt_secret_key.get_secret_value(), algorithm=ALGORITMO_JWT)
    return token, settings.jwt_expire_minutes * 60


def decodificar_jwt(token: str, settings: AuthSettings, agora: datetime | None = None) -> dict[str, Any]:
    try:
        # exp e iat sao conferidos abaixo com o relogio injetavel.
        claims = jwt.decode(
            token,
            settings.jwt_secret_key.get_secret_value(),
            algorithms=[ALGORITMO_JWT],
            issuer=settings.jwt_issuer,
            options={"require": _CLAIMS_OBRIGATORIAS, "verify_exp": False, "verify_iat": False},
        )
        agora_ts = _agora(agora).timestamp()
        if not isinstance(claims["exp"], int | float) or claims["exp"] <= agora_ts:
            raise TokenInvalido
        if not isinstance(claims["iat"], int | float) or claims["iat"] > agora_ts + 60:
            raise TokenInvalido
        if not isinstance(claims["tv"], int) or isinstance(claims["tv"], bool):
            raise TokenInvalido
        int(claims["sub"])
    except TokenInvalido:
        raise
    except Exception as exc:  # qualquer falha da biblioteca ou de formato
        raise TokenInvalido from exc
    return claims


def gerar_token_api() -> tuple[str, str, bytes]:
    """Devolve (token, prefixo, hash). Formato `khub_<8 alfanumericos>_<43 base64url>`.

    O prefixo guardado (`khub_` + 8 caracteres) nao e secreto; o hash e o SHA-256 do token completo.
    """
    identificador = "".join(secrets.choice(_ALFABETO_ID) for _ in range(8))
    segredo = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
    token = f"{PREFIXO_TOKEN_API}{identificador}_{segredo}"
    return token, f"{PREFIXO_TOKEN_API}{identificador}", hash_token_api(token)


def hash_token_api(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


def gerar_codigo_recuperacao() -> tuple[str, bytes]:
    """Devolve (codigo exibido `XXXXX-XXXXX-XXXXX-XXXXX`, hash). 20 caracteres de Crockford = 100 bits."""
    bruto = "".join(secrets.choice(ALFABETO_CROCKFORD) for _ in range(CODIGO_RECUPERACAO_TAMANHO))
    exibido = "-".join(bruto[i : i + 5] for i in range(0, CODIGO_RECUPERACAO_TAMANHO, 5))
    return exibido, hash_codigo_recuperacao(exibido)


def normalizar_codigo_recuperacao(codigo: str) -> str:
    """Ignora caixa, espacos e hifens."""
    return "".join(c for c in codigo if not c.isspace() and c != "-").upper()


def hash_codigo_recuperacao(codigo: str) -> bytes:
    """SHA-256 do codigo normalizado."""
    return hashlib.sha256(normalizar_codigo_recuperacao(codigo).encode("utf-8")).digest()
