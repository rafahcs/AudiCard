"""Fase 1b.2: dependencias com token de API, usuario_atual_jwt e exigir_admin."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from knowledge_hub.core.security import criar_jwt
from knowledge_hub.modules.identidade import service
from knowledge_hub.modules.identidade.deps import (
    UsuarioAutenticado,
    exigir_admin,
    usuario_atual,
    usuario_atual_jwt,
)
from knowledge_hub.modules.identidade.models import TokenApi


@pytest.fixture
def client(app):
    @app.get("/_t/qualquer")
    def _qualquer(u: UsuarioAutenticado = Depends(usuario_atual)):
        return u.model_dump()

    @app.get("/_t/jwt")
    def _jwt(u: UsuarioAutenticado = Depends(usuario_atual_jwt)):
        return u.model_dump()

    @app.get("/_t/admin")
    def _admin(u: UsuarioAutenticado = Depends(exigir_admin)):
        return u.model_dump()

    return TestClient(app)


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _novo_token(db, settings, usuario, **kw):
    return service.criar_token_api(db, settings, usuario_id=usuario.id, nome="t", **kw)


def test_token_de_api_valido_via_token_api(client, db_session, auth_settings, criar_usuario_teste):
    u, _ = criar_usuario_teste()
    linha, token = _novo_token(db_session, auth_settings, u)
    r = client.get("/_t/qualquer", headers=_h(token))
    assert r.status_code == 200
    assert r.json()["via"] == "token_api" and r.json()["id"] == u.id and r.json()["token_api_id"] == linha.id


def test_falhas_de_token_de_api_dao_o_mesmo_401(client, db_session, auth_settings, criar_usuario_teste):
    u, _ = criar_usuario_teste()
    inativo, _ = criar_usuario_teste()
    sistema, _ = criar_usuario_teste()
    linha, revogado = _novo_token(db_session, auth_settings, u)
    service.revogar_token_api(db_session, usuario_id=u.id, token_id=linha.id)
    _, expirado = _novo_token(db_session, auth_settings, u, expira_em=datetime.now(UTC) + timedelta(hours=1))
    db_session.execute(
        TokenApi.__table__.update().where(TokenApi.token_hash == service.hash_token_api(expirado)).values(
            expira_em=datetime.now(UTC) - timedelta(seconds=1)
        )
    )
    _, de_inativo = _novo_token(db_session, auth_settings, inativo)
    _, de_sistema = _novo_token(db_session, auth_settings, sistema)
    inativo.ativo = False
    sistema.sistema = True
    db_session.flush()
    casos = [revogado, expirado, de_inativo, de_sistema, "khub_abcdefgh_" + "x" * 43, "khub_", "khub_" + "a" * 600]
    respostas = [client.get("/_t/qualquer", headers=_h(c)) for c in casos]
    respostas.append(client.get("/_t/qualquer", headers=_h("eyJ.fake.jwt")))
    for r in respostas:
        assert r.status_code == 401
        assert r.json() == {"detail": "Não autenticado."}
        assert r.headers["www-authenticate"] == "Bearer"
    assert len({(r.text, r.headers["www-authenticate"]) for r in respostas}) == 1


def test_uso_do_token_grava_ultimo_uso_uma_vez(client, db_session, auth_settings, criar_usuario_teste):
    u, _ = criar_usuario_teste()
    linha, token = _novo_token(db_session, auth_settings, u)
    assert client.get("/_t/qualquer", headers=_h(token)).status_code == 200
    db_session.refresh(linha)
    primeiro = linha.ultimo_uso_em
    assert primeiro is not None
    assert client.get("/_t/qualquer", headers=_h(token)).status_code == 200
    db_session.refresh(linha)
    assert linha.ultimo_uso_em == primeiro  # dentro de 5 minutos: nao regravado


def test_token_de_api_em_rota_so_jwt_da_403_e_token_invalido_401(client, db_session, auth_settings, criar_usuario_teste):
    u, _ = criar_usuario_teste()
    _, token = _novo_token(db_session, auth_settings, u)
    r = client.get("/_t/jwt", headers=_h(token))
    assert r.status_code == 403 and r.json() == {"detail": "Acesso negado."}
    assert "www-authenticate" not in r.headers
    assert client.get("/_t/jwt", headers=_h("khub_abcdefgh_" + "x" * 43)).status_code == 401
    jwt_ok, _ = criar_jwt(u.id, u.versao_token, auth_settings)
    assert client.get("/_t/jwt", headers=_h(jwt_ok)).status_code == 200


def test_exigir_admin(client, db_session, auth_settings, criar_usuario_teste):
    comum, _ = criar_usuario_teste()
    adm, _ = criar_usuario_teste()
    adm.papel = "admin"
    db_session.flush()
    jwt_comum, _ = criar_jwt(comum.id, comum.versao_token, auth_settings)
    jwt_adm, _ = criar_jwt(adm.id, adm.versao_token, auth_settings)
    _, token_adm = _novo_token(db_session, auth_settings, adm)
    assert client.get("/_t/admin", headers=_h(jwt_comum)).status_code == 403
    assert client.get("/_t/admin", headers=_h(token_adm)).status_code == 403  # admin por token de API: nao
    assert client.get("/_t/admin").status_code == 401
    r = client.get("/_t/admin", headers=_h(jwt_adm))
    assert r.status_code == 200 and r.json()["papel"] == "admin"


def test_requisicao_com_token_nao_segura_trava_na_linha_do_token(mundo, engine, auth_settings):
    """Uma requisicao lenta (ex.: busca) nao pode bloquear outras chamadas com o mesmo token.

    Nem com o uso recem-gravado (nada a atualizar), nem quando o UPDATE perde a corrida e nao altera nada.
    """
    dono = mundo.usuario("Dono")
    linha, token = _novo_token(mundo.db, auth_settings, dono)
    mundo.db.commit()
    trava = select(TokenApi.id).where(TokenApi.id == linha.id).with_for_update(nowait=True)
    cabecalho = f"Bearer {token}"
    with Session(bind=engine) as lenta, Session(bind=engine) as outra:
        usuario_atual(cabecalho, lenta, auth_settings)  # 1a vez: grava o uso e confirma
        assert outra.scalar(trava) == linha.id
        outra.rollback()

        usuario_atual(cabecalho, lenta, auth_settings)  # uso recente; a sessao segue aberta
        assert outra.scalar(trava) == linha.id
        outra.rollback()
        lenta.rollback()

        # A sessao leu o token antes de outra requisicao gravar o uso: o UPDATE nao altera nada.
        outra.execute(update(TokenApi).where(TokenApi.id == linha.id).values(ultimo_uso_em=None))
        outra.commit()
        lenta.get(TokenApi, linha.id)
        outra.execute(update(TokenApi).where(TokenApi.id == linha.id).values(ultimo_uso_em=datetime.now(UTC)))
        outra.commit()
        usuario_atual(cabecalho, lenta, auth_settings)
        assert outra.scalar(trava) == linha.id
