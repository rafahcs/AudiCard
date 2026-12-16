import re
import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from knowledge_hub.core.config import get_auth_settings
from knowledge_hub.core.db import get_db
from knowledge_hub.modules.identidade.models import Usuario

CAD = "/api/v1/auth/cadastro"
LOGIN = "/api/v1/auth/login"
ME = "/api/v1/usuarios/me"
PROIBIDOS = ("senha_hash", "argon2", "Traceback", "sqlalchemy", "pymysql", "mysql+pymysql://")


def _dados(email=None, senha=None):
    return {
        "email": email or f"n{secrets.token_hex(4)}@example.com",
        "nome": "Pessoa",
        "senha": senha or secrets.token_urlsafe(16),
    }


def _sem_vazamento(r, segredo):
    for p in (*PROIBIDOS, segredo):
        assert p not in r.text


def test_fluxo_cadastro_login_me(client, auth_env):
    d = _dados()
    r = client.post(CAD, json=d)
    assert r.status_code == 201
    corpo = r.json()
    assert set(corpo) == {"id", "email", "nome", "papel", "ativo", "criado_em", "codigo_recuperacao"}
    assert corpo["papel"] == "usuario" and corpo["ativo"] is True and corpo["email"] == d["email"]
    _sem_vazamento(r, auth_env)

    r = client.post(LOGIN, json={"email": d["email"].upper(), "senha": d["senha"]})
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    tok = r.json()
    assert tok["token_type"] == "bearer" and tok["expires_in"] == 480 * 60
    _sem_vazamento(r, auth_env.replace(tok["access_token"], ""))

    r = client.get(ME, headers={"Authorization": f"Bearer {tok['access_token']}"})
    assert r.status_code == 200 and r.json()["id"] == corpo["id"]
    _sem_vazamento(r, auth_env)

    r = client.get(ME)
    assert r.status_code == 401 and r.json() == {"detail": "Não autenticado."}


def test_cadastro_duplicado_409(client):
    d = _dados()
    assert client.post(CAD, json=d).status_code == 201
    r = client.post(CAD, json={**d, "email": d["email"].upper()})
    assert r.status_code == 409 and r.json() == {"detail": "E-mail já cadastrado."}


def test_cadastro_papel_ou_extra_422_sem_eco(client, auth_env):
    d = _dados()
    for extra in ({"papel": "admin"}, {"autor_id": 1}):
        r = client.post(CAD, json={**d, **extra})
        assert r.status_code == 422
        assert d["senha"] not in r.text and "input" not in r.text
        _sem_vazamento(r, auth_env)


@pytest.mark.parametrize(
    "mudanca",
    [{"senha": "abcd"}, {"senha": "x" * 129}, {"email": "sem-arroba"}, {"email": "é@exemplo.com"}, {"nome": ""}],
)
def test_cadastro_validacoes_422(client, mudanca):
    r = client.post(CAD, json={**_dados(), **mudanca})
    assert r.status_code == 422
    assert mudanca.get("senha", "###") not in r.text


def test_cadastro_senha_de_5_caracteres_aceita(client):
    assert client.post(CAD, json=_dados(senha="abcde")).status_code == 201


def test_cadastro_senha_igual_ao_email_422(client):
    email = "mesmo-valor-12345@example.com"
    assert client.post(CAD, json=_dados(email=email, senha=email)).status_code == 422


def test_cadastro_dominio_reservado_422(client):
    r = client.post(CAD, json=_dados(email="legado@knowledge-hub.invalid"))
    assert r.status_code == 422


def test_cadastro_desativado_403(client, monkeypatch):
    monkeypatch.setenv("CADASTRO_ABERTO", "false")
    get_auth_settings.cache_clear()
    r = client.post(CAD, json=_dados())
    assert r.status_code == 403 and r.json() == {"detail": "Cadastro desativado."}


def test_login_falhas_corpos_identicos(client, db_session, criar_usuario_teste):
    ativo, senha = criar_usuario_teste()
    inativo, senha_i = criar_usuario_teste()
    inativo.ativo = False
    db_session.add(Usuario(email="semsenha@example.com", nome="S"))
    db_session.add(Usuario(email="s@knowledge-hub.invalid", nome="Sis", senha_hash=ativo.senha_hash, sistema=True))
    db_session.flush()
    casos = [
        {"email": ativo.email, "senha": "senha-errada-123"},
        {"email": "naoexiste@example.com", "senha": senha},
        {"email": inativo.email, "senha": senha_i},
        {"email": "semsenha@example.com", "senha": "qualquer-senha-123"},
        {"email": "s@knowledge-hub.invalid", "senha": senha},
        {"email": "formato invalido", "senha": "qualquer-senha-123"},
    ]
    rs = [client.post(LOGIN, json=c) for c in casos]
    for r in rs:
        assert r.status_code == 401
        assert r.json() == {"detail": "Credenciais inválidas."}
        assert r.headers["www-authenticate"] == "Bearer"
    assert len({r.text for r in rs}) == 1


def test_jwt_invalido_apos_versao_token_mudar(client, db_session, criar_usuario_teste):
    u, senha = criar_usuario_teste()
    tok = client.post(LOGIN, json={"email": u.email, "senha": senha}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    assert client.get(ME, headers=h).status_code == 200
    u.versao_token += 1
    db_session.flush()
    r = client.get(ME, headers=h)
    assert r.status_code == 401 and r.json() == {"detail": "Não autenticado."}


def test_login_campo_extra_422_sem_eco(client):
    senha = "senha-que-nao-pode-ecoar"
    r = client.post(LOGIN, json={"email": "a@example.com", "senha": senha, "x": 1})
    assert r.status_code == 422 and senha not in r.text


def test_erros_nao_vazam(app, auth_env):
    class Quebra:
        def __getattr__(self, nome):
            raise OperationalError("SELECT 1", {}, Exception("mysql+pymysql://u:p@h/db"))

    def _quebrado():
        yield Quebra()

    app.dependency_overrides[get_db] = _quebrado
    r = TestClient(app, raise_server_exceptions=False).post(LOGIN, json={"email": "a@example.com", "senha": "x"})
    assert r.status_code == 500 and r.json() == {"detail": "Erro interno."}
    _sem_vazamento(r, auth_env)


def test_docs_desligados_em_prod(monkeypatch, auth_env):
    from knowledge_hub.core.config import get_settings
    from knowledge_hub.main import create_app

    monkeypatch.setenv("ENVIRONMENT", "prod")
    get_settings.cache_clear()
    try:
        c = TestClient(create_app())
        assert c.get("/docs").status_code == 404 and c.get("/openapi.json").status_code == 404
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_docs_ligados_fora_de_prod(client):
    assert client.get("/openapi.json").status_code == 200


def test_cadastro_visivel_por_outra_conexao(app, engine, auth_env):
    """C1: commit de verdade, sem o savepoint da fixture; confere por conexao independente."""

    def _real():
        with Session(bind=engine, expire_on_commit=False) as s:
            yield s

    app.dependency_overrides[get_db] = _real
    d = _dados()
    try:
        r = TestClient(app).post(CAD, json=d)
        assert r.status_code == 201
        with engine.connect() as outra:
            achado = outra.execute(
                text("SELECT senha_hash FROM usuarios WHERE email = :e"), {"e": d["email"]}
            ).scalar_one_or_none()
        assert achado is not None and achado.startswith("$argon2id$")
        login = TestClient(app).post(LOGIN, json={"email": d["email"], "senha": d["senha"]})
        assert login.status_code == 200
        with engine.connect() as outra:
            assert outra.execute(
                text("SELECT ultimo_login_em FROM usuarios WHERE email = :e"), {"e": d["email"]}
            ).scalar_one() is not None
    finally:
        with engine.begin() as limpa:
            limpa.execute(text("DELETE FROM usuarios WHERE email = :e"), {"e": d["email"]})
