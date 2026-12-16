import logging
from typing import Literal

from fastapi import Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from knowledge_hub.core.config import AuthSettings, get_auth_settings
from knowledge_hub.core.db import get_db
from knowledge_hub.modules.identidade import service

logger = logging.getLogger("knowledge_hub.identidade")

NAO_AUTENTICADO = "Não autenticado."
ACESSO_NEGADO = "Acesso negado."
CREDENCIAL_MAX = 512
PREFIXO_TOKEN_API = "khub_"


class UsuarioAutenticado(BaseModel, frozen=True):
    id: int
    email: str
    nome: str
    papel: Literal["usuario", "admin"]
    via: Literal["jwt", "token_api"]
    token_api_id: int | None = None


def _nao_autenticado() -> HTTPException:
    return HTTPException(status_code=401, detail=NAO_AUTENTICADO, headers={"WWW-Authenticate": "Bearer"})


def _extrair_bearer(authorization: str | None) -> str:
    if not authorization:
        raise _nao_autenticado()
    esquema, _, credencial = authorization.partition(" ")
    credencial = credencial.strip()
    if esquema.lower() != "bearer" or not credencial or len(credencial) > CREDENCIAL_MAX:
        raise _nao_autenticado()
    return credencial


def usuario_atual(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> UsuarioAutenticado:
    """JWT ou token de API. O formato (`khub_`) decide o caminho; todas as falhas dao o mesmo 401."""
    credencial = _extrair_bearer(authorization)
    if credencial.startswith(PREFIXO_TOKEN_API):
        try:
            usuario, token, precisa_commit = service.resolver_token_api(db, credencial)
        except service.NaoAutenticado:
            raise _nao_autenticado() from None
        if precisa_commit:
            db.commit()  # unica gravacao feita fora da rota (C1): so ultimo_uso_em
        return UsuarioAutenticado(
            id=usuario.id,
            email=usuario.email,
            nome=usuario.nome,
            papel=usuario.papel,
            via="token_api",
            token_api_id=token.id,
        )
    try:
        usuario = service.resolver_jwt(db, settings, credencial)
    except service.NaoAutenticado:
        raise _nao_autenticado() from None
    return UsuarioAutenticado(
        id=usuario.id, email=usuario.email, nome=usuario.nome, papel=usuario.papel, via="jwt"
    )


def _acesso_negado(atual: UsuarioAutenticado, motivo: str) -> HTTPException:
    logger.info("acesso_negado usuario_id=%s motivo=%s", atual.id, motivo)
    return HTTPException(status_code=403, detail=ACESSO_NEGADO)


def usuario_atual_jwt(atual: UsuarioAutenticado = Depends(usuario_atual)) -> UsuarioAutenticado:
    """So JWT: token de API valido e autenticado, mas sem permissao (403)."""
    if atual.via != "jwt":
        raise _acesso_negado(atual, "token_api_em_rota_jwt")
    return atual


def exigir_admin(atual: UsuarioAutenticado = Depends(usuario_atual_jwt)) -> UsuarioAutenticado:
    if atual.papel != "admin":
        raise _acesso_negado(atual, "nao_admin")
    return atual
