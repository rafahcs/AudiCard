"""Fase 1b.1: primitivos do token de API, modelo e migracao."""

import re
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from knowledge_hub.core.config import AuthSettings
from knowledge_hub.core.security import gerar_token_api, hash_token_api
from knowledge_hub.modules.identidade.models import TokenApi
from tests.conftest import alembic_config

FORMATO = re.compile(r"^khub_[A-Za-z0-9]{8}_[A-Za-z0-9_-]{43}$")


def test_formato_do_token():
    token, prefixo, hash_ = gerar_token_api()
    assert FORMATO.fullmatch(token)
    assert len(token) == 5 + 8 + 1 + 43
    assert prefixo == token[:13] and len(prefixo) == 13
    assert hash_ == hash_token_api(token)


def test_mil_geracoes_sem_repeticao():
    tokens, prefixos, hashes = set(), set(), set()
    for _ in range(1000):
        t, p, h = gerar_token_api()
        tokens.add(t)
        prefixos.add(p)
        hashes.add(h)
    assert len(tokens) == 1000 and len(hashes) == 1000
    assert len(prefixos) > 990  # 62**8 possibilidades: colisao praticamente impossivel


def test_hash_tem_32_bytes_e_nao_contem_o_token():
    token, _, hash_ = gerar_token_api()
    assert isinstance(hash_, bytes) and len(hash_) == 32
    assert token.encode() not in hash_
    assert hash_token_api(token + "x") != hash_


def test_config_limite_de_tokens(monkeypatch, auth_env):
    assert AuthSettings().tokens_api_max_ativos == 20
    monkeypatch.setenv("TOKENS_API_MAX_ATIVOS", "1000")
    assert AuthSettings().tokens_api_max_ativos == 1000
    for invalido in ("0", "1001", "abc"):
        monkeypatch.setenv("TOKENS_API_MAX_ATIVOS", invalido)
        with pytest.raises(ValueError):
            AuthSettings()


def _token(db, usuario, **extra):
    token, prefixo, hash_ = gerar_token_api()
    linha = TokenApi(usuario_id=usuario.id, nome="t", prefixo=prefixo, token_hash=hash_, **extra)
    db.add(linha)
    db.flush()
    return linha, token


def test_modelo_grava_e_le_datas_utc(db_session, criar_usuario_teste):
    u, _ = criar_usuario_teste()
    expira = datetime.now(UTC) + timedelta(days=1)
    linha, _ = _token(db_session, u, expira_em=expira)
    db_session.expire_all()
    lida = db_session.get(TokenApi, linha.id)
    assert lida.expira_em == expira and lida.expira_em.tzinfo is not None
    assert lida.revogado_em is None and lida.ultimo_uso_em is None
    assert lida.criado_em.tzinfo is not None


def test_repr_sem_hash(db_session, criar_usuario_teste):
    u, _ = criar_usuario_teste()
    linha, token = _token(db_session, u)
    texto = repr(linha)
    assert "token_hash" not in texto and linha.token_hash.hex() not in texto and token not in texto


def test_hash_unico(db_session, criar_usuario_teste):
    u, _ = criar_usuario_teste()
    linha, _ = _token(db_session, u)
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            db_session.add(TokenApi(usuario_id=u.id, nome="outro", prefixo="khub_xxxxxxxx", token_hash=linha.token_hash))
            db_session.flush()


def test_fk_exige_usuario_e_restringe_exclusao(db_session, criar_usuario_teste):
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            db_session.add(TokenApi(usuario_id=99999999, nome="x", prefixo="khub_xxxxxxxx", token_hash=b"\x01" * 32))
            db_session.flush()
    u, _ = criar_usuario_teste()
    _token(db_session, u)
    with pytest.raises(DBAPIError):
        with db_session.begin_nested():
            db_session.execute(text("DELETE FROM usuarios WHERE id = :i"), {"i": u.id})


def test_ciclo_downgrade_base_upgrade_head(engine, test_database_url):
    cfg = alembic_config(test_database_url)
    try:
        command.downgrade(cfg, "0009")
        with engine.connect() as conn:
            assert conn.execute(text("SHOW TABLES LIKE 'tokens_api'")).first() is None
        command.downgrade(cfg, "base")
        command.upgrade(cfg, "head")
        with engine.connect() as conn:
            assert conn.execute(text("SHOW TABLES LIKE 'tokens_api'")).first() is not None
            colunas = {r[0]: r[1] for r in conn.execute(text("SHOW COLUMNS FROM tokens_api"))}
            nomes_indices = {r[2] for r in conn.execute(text("SHOW INDEX FROM tokens_api"))}
    finally:
        command.upgrade(cfg, "head")
    assert colunas["token_hash"].startswith("binary(32)")
    assert {"uq_tokens_api_token_hash", "ix_tokens_api_usuario_id"} <= nomes_indices
