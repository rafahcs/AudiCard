"""Fase 1b.3: rotas de tokens de API, troca de senha e administracao de usuarios."""

import secrets
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from knowledge_hub.core.db import get_db
from knowledge_hub.main import create_app

LOGIN = "/api/v1/auth/login"
ME = "/api/v1/usuarios/me"
SENHA = "/api/v1/usuarios/me/senha"
TOKENS = "/api/v1/tokens-api"
USUARIOS = "/api/v1/usuarios"
PROIBIDOS = ("senha_hash", "token_hash", "argon2", "Traceback", "sqlalchemy", "pymysql", "mysql+pymysql://")


def _bearer(t):
    return {"Authorization": f"Bearer {t}"}


def _sem_vazamento(r, *segredos):
    for p in (*PROIBIDOS, *segredos):
        assert p not in r.text


@pytest.fixture
def admin(db_session, criar_usuario_teste, headers_de):
    u, senha = criar_usuario_teste(nome="Admin")
    u.papel = "admin"
    db_session.flush()
    return u, senha, headers_de(u)


@pytest.fixture
def comum(criar_usuario_teste, headers_de):
    u, senha = criar_usuario_teste(nome="Comum")
    return u, senha, headers_de(u)


def _criar_token(client, headers, nome="Audio-Transcriber", **extra):
    r = client.post(TOKENS, json={"nome": nome, **extra}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


# --- fluxo completo ------------------------------------------------------------------------------------------


def test_fluxo_completo(client, admin, auth_env):
    _, _, h_admin = admin
    novo = {"email": f"n{secrets.token_hex(3)}@example.com", "nome": "Nova", "senha": secrets.token_urlsafe(12)}
    r = client.post(USUARIOS, json=novo, headers=h_admin)
    assert r.status_code == 201 and r.json()["papel"] == "usuario"
    dono_id = r.json()["id"]
    jwt_ = client.post(LOGIN, json={"email": novo["email"], "senha": novo["senha"]}).json()["access_token"]

    criado = _criar_token(client, _bearer(jwt_))
    token = criado["token"]
    assert token.startswith("khub_") and criado["prefixo"] == token[:13]
    assert set(criado) == {"id", "nome", "prefixo", "criado_em", "expira_em", "revogado_em", "ultimo_uso_em", "token"}

    r = client.get(ME, headers=_bearer(token))
    assert r.status_code == 200 and r.json()["id"] == dono_id

    r = client.post("/api/v1/relatos", json={"titulo": "Via token", "conteudo": "texto"}, headers=_bearer(token))
    assert r.status_code == 201
    assert r.json()["autor"]["id"] == dono_id

    lista = client.get(TOKENS, headers=_bearer(token))  # a listagem aceita token de API
    assert lista.status_code == 200
    assert [t["id"] for t in lista.json()] == [criado["id"]]
    assert "token" not in lista.json()[0] and lista.json()[0]["ultimo_uso_em"] is not None
    _sem_vazamento(lista, token)

    assert client.delete(f"{TOKENS}/{criado['id']}", headers=_bearer(jwt_)).status_code == 204
    r = client.get(ME, headers=_bearer(token))
    assert r.status_code == 401 and r.json() == {"detail": "Não autenticado."}
    revogado = client.get(TOKENS, headers=_bearer(jwt_)).json()[0]
    assert revogado["revogado_em"] is not None


def test_so_a_criacao_traz_o_token_e_com_no_store(client, comum, auth_env):
    _, _, h = comum
    r = client.post(TOKENS, json={"nome": "x"}, headers=h)
    assert r.status_code == 201 and r.headers["cache-control"] == "no-store"
    token = r.json()["token"]
    _sem_vazamento(r, auth_env)
    lista = client.get(TOKENS, headers=h)
    assert token not in lista.text
    _sem_vazamento(lista, token, auth_env)


def test_listagem_so_do_proprio_usuario_por_id_decrescente(client, comum, admin):
    _, _, h = comum
    a = _criar_token(client, h, "a")
    b = _criar_token(client, h, "b")
    _criar_token(client, admin[2], "do-admin")
    ids = [t["id"] for t in client.get(TOKENS, headers=h).json()]
    assert ids == [b["id"], a["id"]]
    assert client.get(TOKENS).status_code == 401


def test_token_de_api_em_rotas_so_jwt_da_403(client, comum, admin, db_session):
    _, _, h = comum
    token = _criar_token(client, h)["token"]
    t = _bearer(token)
    novo = {"email": "x@example.com", "nome": "X", "senha": "12345"}
    respostas = [
        client.post(SENHA, json={"senha_atual": "a", "senha_nova": "12345"}, headers=t),
        client.post(TOKENS, json={"nome": "outro"}, headers=t),
        client.delete(f"{TOKENS}/1", headers=t),
        client.post(USUARIOS, json=novo, headers=t),
        client.get(USUARIOS, headers=t),
        client.patch(f"{USUARIOS}/1", json={"ativo": False}, headers=t),
    ]
    for r in respostas:
        assert r.status_code == 403 and r.json() == {"detail": "Acesso negado."}
    # token de API de um admin tambem nao administra
    tok_admin = _criar_token(client, admin[2])["token"]
    assert client.get(USUARIOS, headers=_bearer(tok_admin)).status_code == 403


def test_nao_admin_nas_rotas_de_admin_403_e_sem_login_401(client, comum):
    _, _, h = comum
    corpo = {"email": "x@example.com", "nome": "X", "senha": "12345"}
    for r in (
        client.post(USUARIOS, json=corpo, headers=h),
        client.get(USUARIOS, headers=h),
        client.patch(f"{USUARIOS}/1", json={"ativo": False}, headers=h),
    ):
        assert r.status_code == 403 and r.json() == {"detail": "Acesso negado."}
    for r in (client.post(USUARIOS, json=corpo), client.get(USUARIOS), client.patch(f"{USUARIOS}/1", json={"ativo": True})):
        assert r.status_code == 401


def test_revogar_alheio_e_inexistente_da_o_mesmo_404_e_revogado_da_204(client, comum, admin):
    _, _, h = comum
    alheio = _criar_token(client, admin[2])
    r1 = client.delete(f"{TOKENS}/{alheio['id']}", headers=h)
    r2 = client.delete(f"{TOKENS}/99999999", headers=h)
    assert r1.status_code == r2.status_code == 404
    assert r1.json() == r2.json() == {"detail": "Não encontrado."}
    assert client.get(ME, headers=_bearer(alheio["token"])).status_code == 200  # o token alheio segue valendo
    proprio = _criar_token(client, h)
    assert client.delete(f"{TOKENS}/{proprio['id']}", headers=h).status_code == 204
    assert client.delete(f"{TOKENS}/{proprio['id']}", headers=h).status_code == 204
    assert client.delete(f"{TOKENS}/0", headers=h).status_code == 422


def test_expira_em_sem_fuso_ou_no_passado_422(client, comum):
    _, _, h = comum
    futuro = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    sem_fuso = (datetime.now() + timedelta(days=1)).replace(tzinfo=None).isoformat()
    passado = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    for valor in (sem_fuso, passado, "ontem"):
        r = client.post(TOKENS, json={"nome": "x", "expira_em": valor}, headers=h)
        assert r.status_code == 422 and r.json()["detail"] == "Requisição inválida."
    r = client.post(TOKENS, json={"nome": "x", "expira_em": futuro}, headers=h)
    assert r.status_code == 201 and r.json()["expira_em"] is not None


def test_limite_de_tokens_409(client, comum, monkeypatch):
    from knowledge_hub.core.config import get_auth_settings

    monkeypatch.setenv("TOKENS_API_MAX_ATIVOS", "1")
    get_auth_settings.cache_clear()
    _, _, h = comum
    primeiro = _criar_token(client, h)
    r = client.post(TOKENS, json={"nome": "y"}, headers=h)
    assert r.status_code == 409
    client.delete(f"{TOKENS}/{primeiro['id']}", headers=h)
    assert client.post(TOKENS, json={"nome": "y"}, headers=h).status_code == 201


@pytest.mark.parametrize(
    "corpo",
    [{"nome": ""}, {"nome": "   "}, {"nome": "x" * 101}, {"nome": "x", "usuario_id": 1}, {"nome": "x", "autor_id": 1}, {}],
)
def test_criar_token_corpo_invalido_422(client, comum, corpo):
    r = client.post(TOKENS, json=corpo, headers=comum[2])
    assert r.status_code == 422 and "input" not in r.text


# --- administracao -------------------------------------------------------------------------------------------


def test_admin_cria_outro_admin_e_lista(client, admin, comum, db_session):
    from knowledge_hub.modules.identidade import service

    service.obter_ou_criar_usuario_legado(db_session)
    _, _, h = admin
    corpo = {"email": "outro-admin@example.com", "nome": "Outro", "senha": "senha-forte-1", "papel": "admin"}
    r = client.post(USUARIOS, json=corpo, headers=h)
    assert r.status_code == 201 and r.json()["papel"] == "admin" and r.json()["ativo"] is True
    _sem_vazamento(r, "senha-forte-1")
    assert client.post(USUARIOS, json=corpo, headers=h).status_code == 409
    lista = client.get(USUARIOS, headers=h)
    ids = [u["id"] for u in lista.json()]
    assert lista.status_code == 200 and ids == sorted(ids) and r.json()["id"] in ids
    assert all(not u["email"].endswith("knowledge-hub.invalid") for u in lista.json())
    _sem_vazamento(lista)


def test_admin_cria_usuario_dominio_reservado_ou_campo_extra_422(client, admin):
    _, _, h = admin
    base = {"email": "ok@example.com", "nome": "Ok", "senha": "12345"}
    r = client.post(USUARIOS, json={**base, "email": "x@knowledge-hub.invalid"}, headers=h)
    assert r.status_code == 422
    for extra in ({"autor_id": 1}, {"papel": "root"}, {"ativo": False}):
        r = client.post(USUARIOS, json={**base, **extra}, headers=h)
        assert r.status_code == 422 and "12345" not in r.text and "input" not in r.text


def test_cadastro_aberto_continua_so_criando_usuario_comum(client):
    r = client.post(
        "/api/v1/auth/cadastro",
        json={"email": "aberto@example.com", "nome": "A", "senha": "12345", "papel": "admin"},
    )
    assert r.status_code == 422


def test_patch_desativa_e_reativa(client, admin, comum):
    alvo, senha, h_alvo = comum
    _, _, h = admin
    tok = _criar_token(client, h_alvo)["token"]
    r = client.patch(f"{USUARIOS}/{alvo.id}", json={"ativo": False}, headers=h)
    assert r.status_code == 200 and r.json()["ativo"] is False
    assert client.get(ME, headers=h_alvo).status_code == 401
    assert client.get(ME, headers=_bearer(tok)).status_code == 401
    assert client.post(LOGIN, json={"email": alvo.email, "senha": senha}).status_code == 401
    r = client.patch(f"{USUARIOS}/{alvo.id}", json={"ativo": True}, headers=h)
    assert r.status_code == 200 and r.json()["ativo"] is True
    assert client.get(ME, headers=_bearer(tok)).status_code == 200
    assert client.get(ME, headers=h_alvo).status_code == 401  # JWT antigo continua morto
    assert client.post(LOGIN, json={"email": alvo.email, "senha": senha}).status_code == 200


def test_patch_regras_409_404_422(client, admin, db_session):
    from knowledge_hub.modules.identidade import service

    adm, _, h = admin
    legado = service.obter_ou_criar_usuario_legado(db_session)
    assert client.patch(f"{USUARIOS}/{adm.id}", json={"ativo": False}, headers=h).status_code == 409
    assert client.patch(f"{USUARIOS}/{legado.id}", json={"ativo": False}, headers=h).status_code == 404
    assert client.patch(f"{USUARIOS}/{legado.id}", json={"ativo": True}, headers=h).status_code == 404
    assert client.patch(f"{USUARIOS}/99999999", json={"ativo": False}, headers=h).status_code == 404
    for corpo in ({}, {"ativo": "talvez"}, {"ativo": False, "papel": "admin"}):
        r = client.patch(f"{USUARIOS}/{adm.id}", json=corpo, headers=h)
        assert r.status_code == 422
    assert client.patch(f"{USUARIOS}/0", json={"ativo": False}, headers=h).status_code == 422
    # o legado continua intacto
    db_session.refresh(legado)
    assert bool(legado.ativo) and legado.versao_token == 0


def test_ultimo_admin_nao_e_desativado_por_outro_admin_inativo(client, admin, db_session, criar_usuario_teste, headers_de):
    adm, _, h = admin
    outro, _ = criar_usuario_teste()
    outro.papel = "admin"
    db_session.flush()
    h_outro = headers_de(outro)
    assert client.patch(f"{USUARIOS}/{outro.id}", json={"ativo": False}, headers=h).status_code == 200
    # `outro` caiu (401); o unico admin ativo e `adm`, que nao pode se desativar
    assert client.patch(f"{USUARIOS}/{adm.id}", json={"ativo": False}, headers=h_outro).status_code == 401
    assert client.patch(f"{USUARIOS}/{adm.id}", json={"ativo": False}, headers=h).status_code == 409


# --- troca de senha ------------------------------------------------------------------------------------------


def test_troca_de_senha(client, comum):
    u, senha, h = comum
    tok = _criar_token(client, h)["token"]
    r = client.post(SENHA, json={"senha_atual": "errada-errada", "senha_nova": "nova-senha-1"}, headers=h)
    assert r.status_code == 400 and r.json() == {"detail": "Senha atual incorreta."}
    for nova in ("abcd", "x" * 129, u.email):
        r = client.post(SENHA, json={"senha_atual": senha, "senha_nova": nova}, headers=h)
        assert r.status_code == 422 and senha not in r.text and "input" not in r.text
    for extra in ({"email": "x@example.com"}, {"senha_nova_confirmacao": "x"}):
        r = client.post(SENHA, json={"senha_atual": senha, "senha_nova": "nova-senha-1", **extra}, headers=h)
        assert r.status_code == 422
    r = client.post(SENHA, json={"senha_atual": senha, "senha_nova": "nova-senha-1"}, headers=h)
    assert r.status_code == 204 and r.content == b""
    assert client.get(ME, headers=h).status_code == 401  # o JWT usado tambem cai
    assert client.get(ME, headers=_bearer(tok)).status_code == 200  # token de API segue valendo
    assert client.post(LOGIN, json={"email": u.email, "senha": senha}).status_code == 401
    r = client.post(LOGIN, json={"email": u.email, "senha": "nova-senha-1"})
    assert r.status_code == 200
    assert client.post(SENHA, json={"senha_atual": "nova-senha-1", "senha_nova": "mais-uma-1"}).status_code == 401


# --- sem vazamento e sem eco ---------------------------------------------------------------------------------


def test_erros_sem_detalhes_internos(client, admin, comum, auth_env):
    _, _, h = comum
    respostas = [
        client.post(TOKENS, json={"nome": ""}, headers=h),
        client.post(SENHA, json={"senha_atual": "x", "senha_nova": "y"}, headers=h),
        client.delete(f"{TOKENS}/99999999", headers=h),
        client.get(USUARIOS, headers=h),
        client.patch(f"{USUARIOS}/1", json={"ativo": "x"}, headers=admin[2]),
        client.get(TOKENS, headers=_bearer("khub_abcdefgh_" + "x" * 43)),
    ]
    for r in respostas:
        _sem_vazamento(r, auth_env, "senha_atual", "Traceback")


# --- token de API nos outros modulos -------------------------------------------------------------------------


def test_token_de_api_funciona_em_relatos_colecoes_taxonomia_busca_e_sugestoes(client, comum):
    u, _, h = comum
    t = _bearer(_criar_token(client, h)["token"])
    r = client.post("/api/v1/relatos", json={"titulo": "Relato por token", "conteudo": "conteudo", "visibilidade": "publico"}, headers=t)
    assert r.status_code == 201 and r.json()["autor"]["id"] == u.id
    assert client.get("/api/v1/relatos", headers=t).status_code == 200
    r = client.post("/api/v1/colecoes", json={"nome": "Minha", "tipo": "pessoal"}, headers=t)
    assert r.status_code == 201
    assert client.get("/api/v1/colecoes", headers=t).status_code == 200
    r = client.post("/api/v1/conceitos", json={"termo_preferido": "Conceito X", "sinonimos": []}, headers=t)
    assert r.status_code == 201
    assert client.get("/api/v1/conceitos", headers=t).status_code == 200
    assert client.get("/api/v1/busca", params={"q": "relato", "modo": "textual"}, headers=t).status_code == 200
    assert client.get("/api/v1/sugestoes", headers=t).status_code == 200
    assert client.get(f"/api/v1/relatos/{client.get('/api/v1/relatos', headers=t).json()['itens'][0]['id']}/relacionados", headers=t).status_code == 200
    # token invalido continua 401 em todos
    ruim = _bearer("khub_abcdefgh_" + "x" * 43)
    for caminho in ("/api/v1/relatos", "/api/v1/colecoes", "/api/v1/conceitos", "/api/v1/sugestoes"):
        assert client.get(caminho, headers=ruim).status_code == 401
    assert client.get("/api/v1/busca", params={"q": "relato"}, headers=ruim).status_code == 401


# --- commit de verdade (visivel por outra conexao) ------------------------------------------------------------


def test_token_criado_e_visivel_por_outra_conexao(mundo, auth_env):
    app = create_app()

    def _db():
        sessao = Session(bind=mundo.engine)
        try:
            yield sessao
        finally:
            sessao.close()

    app.dependency_overrides[get_db] = _db
    cliente = TestClient(app)
    u = mundo.usuario("Real")
    h = mundo.headers(u)
    r = cliente.post(TOKENS, json={"nome": "visivel"}, headers=h)
    assert r.status_code == 201
    token = r.json()["token"]
    with mundo.engine.connect() as conn:
        linhas = conn.execute(text("SELECT COUNT(*) FROM tokens_api WHERE usuario_id = :i"), {"i": u.id}).scalar_one()
    assert linhas == 1
    # o uso grava ultimo_uso_em com commit proprio (C1), visivel fora da requisicao
    assert cliente.get(ME, headers=_bearer(token)).status_code == 200
    with mundo.engine.connect() as conn:
        uso = conn.execute(text("SELECT ultimo_uso_em FROM tokens_api WHERE usuario_id = :i"), {"i": u.id}).scalar_one()
    assert uso is not None
    # troca de senha tambem e confirmada
    senha = secrets.token_urlsafe(12)
    from knowledge_hub.core.security import hash_senha

    mundo.db.execute(text("UPDATE usuarios SET senha_hash = :h WHERE id = :i"), {"h": hash_senha(senha, mundo.auth_settings), "i": u.id})
    mundo.db.commit()
    r = cliente.post(SENHA, json={"senha_atual": senha, "senha_nova": "nova-senha-77"}, headers=h)
    assert r.status_code == 204
    with mundo.engine.connect() as conn:
        assert conn.execute(text("SELECT versao_token FROM usuarios WHERE id = :i"), {"i": u.id}).scalar_one() == 1
