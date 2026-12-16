from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from knowledge_hub.core.security import criar_jwt
from knowledge_hub.modules.identidade.deps import UsuarioAutenticado, usuario_atual


@pytest.fixture
def client(app):
    @app.get("/_t/me")
    def _me(u: UsuarioAutenticado = Depends(usuario_atual)):
        return u.model_dump()

    return TestClient(app)


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def test_jwt_valido(client, criar_usuario_teste, auth_settings):
    u, _ = criar_usuario_teste()
    token, _ = criar_jwt(u.id, u.versao_token, auth_settings)
    r = client.get("/_t/me", headers=_h(token))
    assert r.status_code == 200
    assert r.json()["via"] == "jwt" and r.json()["id"] == u.id and r.json()["papel"] == "usuario"


def test_falhas_dao_401_identico(client, criar_usuario_teste, auth_settings, auth_env):
    u, _ = criar_usuario_teste()
    inativo, _ = criar_usuario_teste()
    inativo.ativo = False
    sistema, _ = criar_usuario_teste()
    sistema.sistema = True
    valido, _ = criar_jwt(u.id, u.versao_token, auth_settings)
    h, p, s = valido.split(".")
    adulterado = f"{h}.{p[:-2]}{'A' if p[-2] != 'A' else 'B'}{p[-1]}.{s}"
    expirado, _ = criar_jwt(u.id, u.versao_token, auth_settings, agora=datetime.now(UTC) - timedelta(days=2))
    agora = int(datetime.now(UTC).timestamp())
    emissor_errado = jwt.encode(
        {"sub": str(u.id), "iat": agora, "exp": agora + 600, "iss": "outro", "tv": 0, "jti": "x"}, auth_env
    )
    tokens = {
        "adulterado": adulterado,
        "expirado": expirado,
        "desativado": criar_jwt(inativo.id, 0, auth_settings)[0],
        "sistema": criar_jwt(sistema.id, 0, auth_settings)[0],
        "inexistente": criar_jwt(99999999, 0, auth_settings)[0],
        "tv_antigo": criar_jwt(u.id, u.versao_token + 1, auth_settings)[0],
        "iss_errado": emissor_errado,
        "longo": "a" * 600,
        "vazio": "",
        "token_api": "khub_abcdefgh_" + "x" * 43,
    }
    respostas = [client.get("/_t/me", headers=_h(t)) for t in tokens.values()]
    respostas += [client.get("/_t/me"), client.get("/_t/me", headers={"Authorization": "Basic abc"})]
    for r in respostas:
        assert r.status_code == 401
        assert r.json() == {"detail": "Não autenticado."}
        assert r.headers["www-authenticate"] == "Bearer"
    assert len({(r.text, r.headers["www-authenticate"]) for r in respostas}) == 1


def test_422_nao_ecoa_entrada(app):
    from pydantic import BaseModel

    class Corpo(BaseModel):
        senha: str

    @app.post("/_t/corpo")
    def _corpo(c: Corpo):
        return {}

    r = TestClient(app).post("/_t/corpo", json={"senha": 123, "extra": "valor-secreto"})
    assert r.status_code == 422
    assert "input" not in r.text and "valor-secreto" not in r.text and "ctx" not in r.text
    assert r.json()["detail"] == "Requisição inválida."
