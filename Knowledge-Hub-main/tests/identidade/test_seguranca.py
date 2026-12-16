"""Fase 1b.5: regressao transversal de seguranca da identidade."""

import logging
import re
import secrets
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from knowledge_hub.modules.identidade import schemas
from knowledge_hub.modules.identidade.models import TokenApi, Usuario

RAIZ = Path(__file__).resolve().parents[2]
LOGIN = "/api/v1/auth/login"


def _bearer(t):
    return {"Authorization": f"Bearer {t}"}


def test_logs_nao_contem_segredos(client, db_session, caplog, criar_usuario_teste, headers_de):
    caplog.set_level(logging.DEBUG)
    email = f"logs-{secrets.token_hex(4)}@example.com"
    senha = "Sen-ha-" + secrets.token_urlsafe(12)
    nova = "Nova-" + secrets.token_urlsafe(12)
    segredos: list[str] = [senha, nova, email, email.upper()]

    adm, _ = criar_usuario_teste()
    adm.papel = "admin"
    db_session.flush()
    h_adm = headers_de(adm)
    segredos.append(adm.email)

    # cadastro, login com falha e com sucesso
    assert client.post("/api/v1/auth/cadastro", json={"email": email, "nome": "Logs", "senha": senha}).status_code == 201
    assert client.post(LOGIN, json={"email": email, "senha": "errada-" + secrets.token_hex(4)}).status_code == 401
    r = client.post(LOGIN, json={"email": email, "senha": senha})
    jwt_ = r.json()["access_token"]
    segredos += [jwt_, jwt_.split(".")[1], jwt_.split(".")[2]]
    h = _bearer(jwt_)

    # criacao, uso e revogacao de token de API
    r = client.post("/api/v1/tokens-api", json={"nome": "log-test"}, headers=h)
    token, token_id = r.json()["token"], r.json()["id"]
    segredos += [token, token[13:]]
    assert client.get("/api/v1/usuarios/me", headers=_bearer(token)).status_code == 200
    assert client.delete(f"/api/v1/tokens-api/{token_id}", headers=h).status_code == 204
    assert client.get("/api/v1/usuarios/me", headers=_bearer(token)).status_code == 401
    assert client.get("/api/v1/usuarios/me", headers=_bearer("khub_abcdefgh_" + "z" * 43)).status_code == 401
    assert client.get("/api/v1/usuarios", headers=h).status_code == 403  # acesso_negado

    # administracao: criar e desativar usuario
    segredos.append("outro-admin@example.com")
    r = client.post(
        "/api/v1/usuarios",
        json={"email": "outro-admin@example.com", "nome": "O", "senha": "senha-do-outro", "papel": "admin"},
        headers=h_adm,
    )
    assert r.status_code == 201
    segredos.append("senha-do-outro")
    assert client.patch(f"/api/v1/usuarios/{r.json()['id']}", json={"ativo": False}, headers=h_adm).status_code == 200

    # troca de senha e um 422 com senha no corpo
    assert client.post("/api/v1/usuarios/me/senha", json={"senha_atual": senha, "senha_nova": nova}, headers=h).status_code == 204
    r = client.post(LOGIN, json={"email": email, "senha": senha, "extra": "x"})
    assert r.status_code == 422
    assert client.post("/api/v1/auth/cadastro", json={"email": "curto@example.com", "nome": "C", "senha": "abcd"}).status_code == 422
    segredos.append("curto@example.com")

    # hashes gravados
    senha_hash = db_session.execute(text("SELECT senha_hash FROM usuarios WHERE email = :e"), {"e": email}).scalar_one()
    token_hash = db_session.execute(text("SELECT HEX(token_hash) FROM tokens_api WHERE id = :i"), {"i": token_id}).scalar_one()
    segredos += [senha_hash, token_hash, token_hash.lower(), "Authorization", "Bearer "]

    assert caplog.records, "o roteiro deveria ter gerado registros"
    tudo = "\n".join(f"{r.name} {r.getMessage()} {r.exc_text or ''} {r.args!r}" for r in caplog.records)
    for segredo in segredos:
        assert segredo not in tudo, f"segredo vazou nos logs: {segredo[:6]}..."
    assert "argon2" not in tudo.lower()
    # os eventos esperados existem, so com codigos e ids
    for evento in (
        "login_ok",
        "login_falha",
        "token_api_criado",
        "token_api_revogado",
        "token_api_recusado motivo=token_revogado",
        "senha_trocada",
        "usuario_criado",
        "usuario_ativo_alterado",
        "acesso_negado",
    ):
        assert evento in tudo, evento


def test_repr_de_modelos_e_schemas_sem_segredo(criar_usuario_teste, db_session, auth_settings):
    from knowledge_hub.modules.identidade import service

    u, senha = criar_usuario_teste()
    linha, token = service.criar_token_api(db_session, auth_settings, usuario_id=u.id, nome="r")
    for obj in (u, linha):
        texto = repr(obj) + str(obj)
        for proibido in (senha, token, u.senha_hash, linha.token_hash.hex(), "argon2", u.email):
            assert proibido not in texto
    segredo_cad = "senha-nao-aparece-1"
    objetos = [
        schemas.CadastroIn(email="r@example.com", nome="R", senha=segredo_cad),
        schemas.UsuarioCriarIn(email="r@example.com", nome="R", senha=segredo_cad, papel="admin"),
        schemas.LoginIn(email="r@example.com", senha=segredo_cad),
        schemas.SenhaTrocarIn(senha_atual=segredo_cad, senha_nova=segredo_cad + "x"),
    ]
    for obj in objetos:
        assert segredo_cad not in repr(obj) + str(obj)
    assert "token_hash" not in {*schemas.TokenApiOut.model_fields, *schemas.TokenApiCriadoOut.model_fields}
    assert "senha_hash" not in schemas.UsuarioOut.model_fields


def test_nenhum_segredo_literal_no_codigo():
    padrao = re.compile(r"""(password|senha|secret|token)\s*=\s*['"][^'"]{8,}""")
    achados = []
    for pasta in ("knowledge_hub", "migrations"):
        for arq in (RAIZ / pasta).rglob("*.py"):
            for n, linha in enumerate(arq.read_text(encoding="utf-8").splitlines(), 1):
                if padrao.search(linha):
                    achados.append(f"{arq.relative_to(RAIZ)}:{n}")
    assert achados == []


def test_docs_ausentes_em_prod(monkeypatch, auth_env):
    from knowledge_hub.core.config import get_settings
    from knowledge_hub.main import create_app

    monkeypatch.setenv("ENVIRONMENT", "prod")
    get_settings.cache_clear()
    try:
        c = TestClient(create_app())
        for caminho in ("/docs", "/redoc", "/openapi.json"):
            assert c.get(caminho).status_code == 404
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_respostas_nunca_trazem_hashes(client, db_session, criar_usuario_teste, headers_de, auth_env):
    u, _ = criar_usuario_teste()
    u.papel = "admin"
    db_session.flush()
    h = headers_de(u)
    r = client.post("/api/v1/tokens-api", json={"nome": "x"}, headers=h)
    token = r.json()["token"]
    corpos = [
        r,
        client.get("/api/v1/tokens-api", headers=h),
        client.get("/api/v1/usuarios", headers=h),
        client.get("/api/v1/usuarios/me", headers=h),
    ]
    for resp in corpos:
        for proibido in ("senha_hash", "token_hash", "argon2", u.senha_hash, auth_env):
            assert proibido not in resp.text
    assert sum(token in resp.text for resp in corpos) == 1  # so a resposta de criacao
