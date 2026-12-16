"""Fase 10.1: codigo de recuperacao de senha e senha definida pelo admin."""

import hashlib
import logging
import re
import secrets
import threading

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from knowledge_hub.core.db import get_db
from knowledge_hub.main import create_app
from fastapi.testclient import TestClient

CADASTRO = "/api/v1/auth/cadastro"
LOGIN = "/api/v1/auth/login"
RECUPERAR = "/api/v1/auth/recuperar-senha"
ME = "/api/v1/usuarios/me"
GERAR = "/api/v1/usuarios/me/codigo-recuperacao"
TOKENS = "/api/v1/tokens-api"
USUARIOS = "/api/v1/usuarios"
FORMATO = re.compile(r"^[0-9A-HJKMNP-TV-Z]{5}(-[0-9A-HJKMNP-TV-Z]{5}){3}$")
MSG = "E-mail ou código de recuperação inválido."


def _bearer(t):
    return {"Authorization": f"Bearer {t}"}


def _cadastrar(client, nome="Pessoa"):
    email = f"r{secrets.token_hex(4)}@example.com"
    senha = secrets.token_urlsafe(14)
    r = client.post(CADASTRO, json={"email": email, "nome": nome, "senha": senha})
    assert r.status_code == 201, r.text
    return email, senha, r


def _login(client, email, senha):
    r = client.post(LOGIN, json={"email": email, "senha": senha})
    return r


def _hash_no_banco(db_session, email):
    return db_session.execute(
        text("SELECT codigo_recuperacao_hash FROM usuarios WHERE email = :e"), {"e": email}
    ).scalar_one()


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


# --- cadastro ------------------------------------------------------------------------------------------------


def test_cadastro_devolve_o_codigo_uma_vez_com_no_store_e_guarda_so_o_hash(client, db_session):
    email, senha, r = _cadastrar(client)
    assert r.headers["Cache-Control"] == "no-store"
    codigo = r.json()["codigo_recuperacao"]
    assert FORMATO.match(codigo)
    esperado = hashlib.sha256(codigo.replace("-", "").encode()).digest()
    assert bytes(_hash_no_banco(db_session, email)) == esperado
    gerado = db_session.execute(
        text("SELECT codigo_recuperacao_gerado_em FROM usuarios WHERE email = :e"), {"e": email}
    ).scalar_one()
    assert gerado is not None
    # nenhuma outra resposta contem o codigo
    token = _login(client, email, senha).json()["access_token"]
    outras = [
        _login(client, email, senha),
        client.get(ME, headers=_bearer(token)),
        client.get(USUARIOS, headers=_bearer(token)),
        client.post(TOKENS, json={"nome": "x"}, headers=_bearer(token)),
    ]
    for o in outras:
        assert codigo not in o.text and codigo.replace("-", "") not in o.text
        assert "codigo_recuperacao_hash" not in o.text


def test_codigos_gerados_sao_diferentes_e_do_alfabeto_de_crockford(client):
    codigos = {_cadastrar(client)[2].json()["codigo_recuperacao"] for _ in range(3)}
    assert len(codigos) == 3 and all(FORMATO.match(c) for c in codigos)


def test_me_informa_tem_codigo_recuperacao(client, db_session, comum):
    u, senha, h = comum
    assert client.get(ME, headers=h).json()["tem_codigo_recuperacao"] is False
    assert client.post(GERAR, json={"senha_atual": senha}, headers=h).status_code == 200
    r = client.get(ME, headers=h)
    assert r.json()["tem_codigo_recuperacao"] is True
    assert "codigo_recuperacao_hash" not in r.text


# --- recuperar senha -----------------------------------------------------------------------------------------


def test_recuperacao_troca_a_senha_derruba_jwt_mantem_token_api_e_gira_o_codigo(client):
    email, senha, r = _cadastrar(client)
    codigo = r.json()["codigo_recuperacao"]
    jwt_ = _login(client, email, senha).json()["access_token"]
    tok = client.post(TOKENS, json={"nome": "t"}, headers=_bearer(jwt_)).json()["token"]
    nova = secrets.token_urlsafe(14)
    r2 = client.post(RECUPERAR, json={"email": email, "codigo": codigo, "senha_nova": nova})
    assert r2.status_code == 200 and r2.headers["Cache-Control"] == "no-store"
    novo_codigo = r2.json()["codigo_recuperacao"]
    assert FORMATO.match(novo_codigo) and novo_codigo != codigo
    assert nova not in r2.text and codigo not in r2.text
    assert client.get(ME, headers=_bearer(jwt_)).status_code == 401
    assert client.get(ME, headers=_bearer(tok)).status_code == 200
    assert _login(client, email, senha).status_code == 401
    assert _login(client, email, nova).status_code == 200
    # o codigo usado nao vale mais
    r3 = client.post(RECUPERAR, json={"email": email, "codigo": codigo, "senha_nova": secrets.token_urlsafe(14)})
    assert r3.status_code == 400
    # o novo vale
    r4 = client.post(RECUPERAR, json={"email": email, "codigo": novo_codigo, "senha_nova": secrets.token_urlsafe(14)})
    assert r4.status_code == 200


def test_codigo_antigo_nao_vale_depois_de_gerar_outro(client):
    email, senha, r = _cadastrar(client)
    antigo = r.json()["codigo_recuperacao"]
    jwt_ = _login(client, email, senha).json()["access_token"]
    novo = client.post(GERAR, json={"senha_atual": senha}, headers=_bearer(jwt_)).json()["codigo_recuperacao"]
    assert novo != antigo
    corpo = {"email": email, "senha_nova": secrets.token_urlsafe(14)}
    assert client.post(RECUPERAR, json={**corpo, "codigo": antigo}).status_code == 400
    assert client.post(RECUPERAR, json={**corpo, "codigo": novo}).status_code == 200


def test_caixa_espacos_e_hifens_sao_ignorados(client):
    email, _, r = _cadastrar(client)
    codigo = r.json()["codigo_recuperacao"]
    variante = "  " + codigo.lower().replace("-", " ") + " "
    r2 = client.post(RECUPERAR, json={"email": email, "codigo": variante, "senha_nova": secrets.token_urlsafe(14)})
    assert r2.status_code == 200, r2.text
    novo = r2.json()["codigo_recuperacao"].replace("-", "").lower()
    r3 = client.post(RECUPERAR, json={"email": email, "codigo": novo, "senha_nova": secrets.token_urlsafe(14)})
    assert r3.status_code == 200


def test_mesmo_400_para_todas_as_recusas(client, db_session, criar_usuario_teste, auth_settings):
    from knowledge_hub.modules.identidade import service

    senha_nova = secrets.token_urlsafe(14)
    email_ok, _, r = _cadastrar(client)
    codigo_ok = r.json()["codigo_recuperacao"]
    email_inativo, _, ri = _cadastrar(client)
    codigo_inativo = ri.json()["codigo_recuperacao"]
    db_session.execute(text("UPDATE usuarios SET ativo = 0 WHERE email = :e"), {"e": email_inativo})
    sem_codigo, _ = criar_usuario_teste()
    legado = service.obter_ou_criar_usuario_legado(db_session)
    db_session.execute(
        text("UPDATE usuarios SET codigo_recuperacao_hash = :h WHERE id = :i"),
        {"h": hashlib.sha256(b"AAAAABBBBBCCCCCDDDDD").digest(), "i": legado.id},
    )
    casos = [
        {"email": f"nao{secrets.token_hex(3)}@example.com", "codigo": codigo_ok},
        {"email": email_ok, "codigo": "00000-00000-00000-00000"},
        {"email": email_ok, "codigo": "curto"},
        {"email": sem_codigo.email, "codigo": codigo_ok},
        {"email": email_inativo, "codigo": codigo_inativo},
        {"email": legado.email, "codigo": "AAAAA-BBBBB-CCCCC-DDDDD"},
        {"email": "isto nao e email", "codigo": codigo_ok},
    ]
    respostas = [client.post(RECUPERAR, json={**c, "senha_nova": senha_nova}) for c in casos]
    for resp in respostas:
        assert resp.status_code == 400, resp.text
        assert resp.json() == {"detail": MSG}
        assert resp.headers["Cache-Control"] == "no-store"
    base = respostas[0]
    for resp in respostas[1:]:
        assert resp.content == base.content
        assert resp.headers["content-type"] == base.headers["content-type"]
        assert resp.headers["content-length"] == base.headers["content-length"]
        assert resp.headers["Cache-Control"] == base.headers["Cache-Control"]
    # a conta valida nao foi alterada pelas tentativas
    assert client.post(RECUPERAR, json={"email": email_ok, "codigo": codigo_ok, "senha_nova": senha_nova}).status_code == 200


def test_senha_nova_invalida_da_422_sem_eco(client):
    email, _, r = _cadastrar(client)
    codigo = r.json()["codigo_recuperacao"]
    for senha in ("abc", "x" * 200, email):
        resp = client.post(RECUPERAR, json={"email": email, "codigo": codigo, "senha_nova": senha})
        assert resp.status_code == 422
        assert senha not in resp.text and codigo not in resp.text
    assert client.post(RECUPERAR, json={"email": email, "codigo": codigo, "senha_nova": "valida-123"}).status_code == 200


def test_campo_extra_e_codigo_gigante_dao_422(client):
    corpo = {"email": "a@example.com", "codigo": "X" * 500, "senha_nova": "valida-123"}
    r = client.post(RECUPERAR, json=corpo)
    assert r.status_code == 422 and "X" * 20 not in r.text


# --- gerar codigo em "Minha conta" ---------------------------------------------------------------------------


def test_gerar_codigo_exige_senha_atual_e_jwt(client, comum):
    u, senha, h = comum
    errada = client.post(GERAR, json={"senha_atual": "errada-errada"}, headers=h)
    assert errada.status_code == 400 and errada.json() == {"detail": "Senha atual incorreta."}
    ok = client.post(GERAR, json={"senha_atual": senha}, headers=h)
    assert ok.status_code == 200 and ok.headers["Cache-Control"] == "no-store"
    assert FORMATO.match(ok.json()["codigo_recuperacao"])
    assert client.post(GERAR, json={"senha_atual": senha}).status_code == 401
    tok = client.post(TOKENS, json={"nome": "t"}, headers=h).json()["token"]
    assert client.post(GERAR, json={"senha_atual": senha}, headers=_bearer(tok)).status_code == 403


# --- senha definida pelo admin -------------------------------------------------------------------------------


def _senha_url(uid):
    return f"{USUARIOS}/{uid}/senha"


@pytest.mark.parametrize("papel", ["usuario", "admin"])
def test_admin_define_senha_de_outra_conta(client, db_session, admin, criar_usuario_teste, headers_de, papel):
    _, _, h_admin = admin
    alvo, senha_antiga = criar_usuario_teste(nome="Alvo")
    alvo.papel = papel
    db_session.flush()
    h_alvo = headers_de(alvo)
    tok = client.post(TOKENS, json={"nome": "t"}, headers=h_alvo).json()["token"]
    cod = client.post(GERAR, json={"senha_atual": senha_antiga}, headers=h_alvo).json()["codigo_recuperacao"]
    hash_antes = bytes(_hash_no_banco(db_session, alvo.email))
    nova = secrets.token_urlsafe(14)
    r = client.put(_senha_url(alvo.id), json={"senha_nova": nova}, headers=h_admin)
    assert r.status_code == 204 and nova not in r.text
    assert _login(client, alvo.email, nova).status_code == 200
    assert _login(client, alvo.email, senha_antiga).status_code == 401
    assert client.get(ME, headers=h_alvo).status_code == 401
    assert client.get(ME, headers=_bearer(tok)).status_code == 200
    assert bytes(_hash_no_banco(db_session, alvo.email)) == hash_antes
    # o codigo de recuperacao continua valendo
    r2 = client.post(RECUPERAR, json={"email": alvo.email, "codigo": cod, "senha_nova": secrets.token_urlsafe(14)})
    assert r2.status_code == 200


def test_admin_nao_define_a_propria_senha_e_inexistente_ou_sistema_da_404(client, db_session, admin):
    from knowledge_hub.modules.identidade import service

    adm, _, h = admin
    r = client.put(_senha_url(adm.id), json={"senha_nova": "valida-123"}, headers=h)
    assert r.status_code == 409 and r.json() == {"detail": "Use a troca de senha da sua conta."}
    assert client.put(_senha_url(999999999), json={"senha_nova": "valida-123"}, headers=h).status_code == 404
    legado = service.obter_ou_criar_usuario_legado(db_session)
    assert client.put(_senha_url(legado.id), json={"senha_nova": "valida-123"}, headers=h).status_code == 404


def test_senha_do_admin_exige_admin_jwt(client, admin, comum, criar_usuario_teste):
    adm, _, h_admin = admin
    outro, _ = criar_usuario_teste()
    _, _, h_comum = comum
    assert client.put(_senha_url(outro.id), json={"senha_nova": "valida-123"}, headers=h_comum).status_code == 403
    assert client.put(_senha_url(outro.id), json={"senha_nova": "valida-123"}).status_code == 401
    tok = client.post(TOKENS, json={"nome": "t"}, headers=h_admin).json()["token"]
    assert client.put(_senha_url(outro.id), json={"senha_nova": "valida-123"}, headers=_bearer(tok)).status_code == 403


def test_admin_senha_invalida_422_sem_eco_e_conta_inativa_continua_inativa(
    client, db_session, admin, criar_usuario_teste
):
    _, _, h = admin
    alvo, _ = criar_usuario_teste()
    for senha in ("abc", "x" * 200, alvo.email):
        r = client.put(_senha_url(alvo.id), json={"senha_nova": senha}, headers=h)
        assert r.status_code == 422 and senha not in r.text
    alvo.ativo = False
    db_session.flush()
    assert client.put(_senha_url(alvo.id), json={"senha_nova": "valida-123"}, headers=h).status_code == 204
    db_session.refresh(alvo)
    assert not alvo.ativo
    assert _login(client, alvo.email, "valida-123").status_code == 401


# --- logs ----------------------------------------------------------------------------------------------------


def test_logs_so_com_ids(client, db_session, admin, criar_usuario_teste, caplog):
    caplog.set_level(logging.DEBUG)
    senha_nova = "segredo-" + secrets.token_hex(6)
    email, senha, r = _cadastrar(client)
    codigo = r.json()["codigo_recuperacao"]
    client.post(RECUPERAR, json={"email": email, "codigo": "00000-00000-00000-00000", "senha_nova": senha_nova})
    r2 = client.post(RECUPERAR, json={"email": email, "codigo": codigo, "senha_nova": senha_nova})
    codigo2 = r2.json()["codigo_recuperacao"]
    h = _bearer(_login(client, email, senha_nova).json()["access_token"])
    codigo3 = client.post(GERAR, json={"senha_atual": senha_nova}, headers=h).json()["codigo_recuperacao"]
    alvo, _ = criar_usuario_teste()
    senha_admin = "temp-" + secrets.token_hex(6)
    client.put(_senha_url(alvo.id), json={"senha_nova": senha_admin}, headers=admin[2])
    tudo = "\n".join(f"{x.name} {x.getMessage()} {x.exc_text or ''} {x.args!r}" for x in caplog.records)
    for evento in ("codigo_recuperacao_gerado", "senha_recuperada", "recuperacao_recusada", "senha_definida_por_admin"):
        assert evento in tudo, evento
    assert f"senha_definida_por_admin usuario_id={alvo.id} por={admin[0].id}" in tudo
    for proibido in (email, senha, senha_nova, senha_admin, codigo, codigo2, codigo3, "argon2", "codigo_recuperacao_hash"):
        assert proibido not in tudo
        assert proibido.replace("-", "") not in tudo


# --- concorrencia (conexoes reais) ---------------------------------------------------------------------------


def test_duas_recuperacoes_simultaneas_com_o_mesmo_codigo(engine, mundo, auth_env):
    u = mundo.usuario("Dono")
    from knowledge_hub.modules.identidade import service

    codigo = service.gerar_codigo_recuperacao_do_cadastro(mundo.db, u)
    mundo.db.commit()

    app = create_app()

    def _get_db():
        with Session(bind=engine) as s:
            yield s

    app.dependency_overrides[get_db] = _get_db
    barreira = threading.Barrier(2)
    respostas = [None, None]

    def _rodar(i):
        client = TestClient(app)
        barreira.wait()
        respostas[i] = client.post(
            RECUPERAR, json={"email": u.email, "codigo": codigo, "senha_nova": secrets.token_urlsafe(14)}
        )

    threads = [threading.Thread(target=_rodar, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert sorted(r.status_code for r in respostas) == [200, 400], [r.text for r in respostas]
    with engine.connect() as conn:
        versao = conn.execute(text("SELECT versao_token FROM usuarios WHERE id = :i"), {"i": u.id}).scalar_one()
    assert versao == 1
