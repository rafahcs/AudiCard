from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from knowledge_hub.core import security
from knowledge_hub.core.security import criar_jwt
from knowledge_hub.modules.identidade import service
from knowledge_hub.modules.identidade.models import Usuario


def test_criar_usuario_guarda_hash_e_normaliza_email(db_session, auth_settings):
    senha = "uma-senha-bem-longa"
    u = service.criar_usuario(db_session, auth_settings, email="  Ana@Example.COM ", nome=" Ana ", senha=senha)
    assert u.email == "ana@example.com" and u.nome == "Ana" and u.papel == "usuario"
    bruto = db_session.execute(text("SELECT senha_hash FROM usuarios WHERE id=:i"), {"i": u.id}).scalar_one()
    assert bruto.startswith("$argon2id$") and senha not in bruto
    assert u.senha_hash not in repr(u)


def test_email_duplicado_com_caixa_diferente(db_session, auth_settings, criar_usuario_teste):
    criar_usuario_teste(email="dup@example.com")
    with pytest.raises(service.EmailJaCadastrado):
        service.criar_usuario(db_session, auth_settings, email="DUP@example.com", nome="X", senha="outra-senha-longa")


@pytest.mark.parametrize("email", ["legado@knowledge-hub.invalid", "a@sub.knowledge-hub.invalid", "A@KNOWLEDGE-HUB.INVALID"])
def test_dominio_reservado_recusado(db_session, auth_settings, email):
    with pytest.raises(service.EmailReservado):
        service.criar_usuario(db_session, auth_settings, email=email, nome="X", senha="outra-senha-longa")


def test_autenticar_ok_atualiza_ultimo_login(db_session, auth_settings, criar_usuario_teste):
    u, senha = criar_usuario_teste()
    assert u.ultimo_login_em is None
    ok = service.autenticar(db_session, auth_settings, email=u.email.upper(), senha=senha)
    assert ok.id == u.id and ok.ultimo_login_em is not None
    assert ok.ultimo_login_em <= datetime.now(UTC) + timedelta(seconds=1)


def test_autenticar_rehash(db_session, auth_settings, criar_usuario_teste, monkeypatch):
    u, senha = criar_usuario_teste()
    antigo = u.senha_hash
    monkeypatch.setenv("ARGON2_TIME_COST", "2")
    from knowledge_hub.core.config import get_auth_settings

    get_auth_settings.cache_clear()
    novo = get_auth_settings()
    service.autenticar(db_session, novo, email=u.email, senha=senha)
    assert u.senha_hash != antigo and "t=2" in u.senha_hash


def test_causas_de_falha_mesma_excecao_e_argon2_sempre(db_session, auth_settings, criar_usuario_teste, monkeypatch):
    certo, senha = criar_usuario_teste()
    desativado, senha_d = criar_usuario_teste()
    desativado.ativo = False
    sem_senha = Usuario(email="semsenha@example.com", nome="S", senha_hash=None)
    sistema = Usuario(email="sis@knowledge-hub.invalid", nome="Sis", senha_hash=certo.senha_hash, sistema=True)
    db_session.add_all([sem_senha, sistema])
    db_session.flush()

    chamadas = []
    real = security.verificar_senha
    monkeypatch.setattr(
        service, "verificar_senha", lambda *a, **k: (chamadas.append(1), real(*a, **k))[1]
    )
    casos = [
        (certo.email, "senha-errada-123"),
        ("inexistente@example.com", senha),
        (desativado.email, senha_d),
        (sem_senha.email, "qualquer-senha-123"),
        (sistema.email, senha),
    ]
    for email, pw in casos:
        with pytest.raises(service.CredenciaisInvalidas):
            service.autenticar(db_session, auth_settings, email=email, senha=pw)
    assert len(chamadas) == len(casos)


def test_resolver_jwt(db_session, auth_settings, criar_usuario_teste):
    u, _ = criar_usuario_teste()
    token, _ = criar_jwt(u.id, u.versao_token, auth_settings)
    assert service.resolver_jwt(db_session, auth_settings, token).id == u.id


def test_resolver_jwt_recusas(db_session, auth_settings, criar_usuario_teste):
    u, _ = criar_usuario_teste()
    token, _ = criar_jwt(u.id, u.versao_token, auth_settings)
    antigo, _ = criar_jwt(u.id, u.versao_token + 1, auth_settings)
    inexistente, _ = criar_jwt(99999999, 0, auth_settings)
    for ruim in ("lixo", antigo, inexistente):
        with pytest.raises(service.NaoAutenticado):
            service.resolver_jwt(db_session, auth_settings, ruim)
    u.ativo = False
    with pytest.raises(service.NaoAutenticado):
        service.resolver_jwt(db_session, auth_settings, token)
    u.ativo = True
    u.sistema = True
    with pytest.raises(service.NaoAutenticado):
        service.resolver_jwt(db_session, auth_settings, token)
