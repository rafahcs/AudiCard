import base64
import json
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from pydantic import SecretStr

from knowledge_hub.core.config import AuthSettings
from knowledge_hub.core.security import (
    TokenInvalido,
    criar_jwt,
    decodificar_jwt,
    hash_ficticio,
    hash_senha,
    precisa_rehash,
    verificar_senha,
)

SEGREDO = "s" * 40


@pytest.fixture
def cfg(monkeypatch) -> AuthSettings:
    monkeypatch.setenv("JWT_SECRET_KEY", SEGREDO)
    monkeypatch.setenv("ARGON2_TIME_COST", "1")
    monkeypatch.setenv("ARGON2_MEMORY_COST_KIB", "8192")
    monkeypatch.setenv("ARGON2_PARALLELISM", "1")
    return AuthSettings()


def test_hash_format_and_not_plain(cfg):
    h = hash_senha("uma senha longa 123", cfg)
    assert h.startswith("$argon2id$")
    assert "uma senha longa 123" not in h


def test_hashes_differ_for_same_password(cfg):
    assert hash_senha("mesma senha 12345", cfg) != hash_senha("mesma senha 12345", cfg)


def test_verify_right_and_wrong(cfg):
    h = hash_senha("senha-correta-123", cfg)
    assert verificar_senha("senha-correta-123", h, cfg) is True
    assert verificar_senha("senha-errada-123", h, cfg) is False


def test_nfkc_normalization(cfg):
    h = hash_senha("ｓｅｎｈａ-larga-123", cfg)  # largura total
    assert verificar_senha("senha-larga-123", h, cfg) is True


@pytest.mark.parametrize("ruim", ["", "lixo", "$argon2id$v=19$m=1,t=1,p=1$x$y", "$2b$12$abc"])
def test_malformed_hash_returns_false(cfg, ruim):
    assert verificar_senha("qualquer-coisa-123", ruim, cfg) is False


def test_needs_rehash_with_stronger_params(cfg, monkeypatch):
    h = hash_senha("senha-correta-123", cfg)
    assert precisa_rehash(h, cfg) is False
    monkeypatch.setenv("ARGON2_TIME_COST", "2")
    assert precisa_rehash(h, AuthSettings()) is True


def test_hash_ficticio_is_valid_and_never_matches(cfg):
    h = hash_ficticio(cfg)
    assert h.startswith("$argon2id$")
    assert verificar_senha("qualquer-coisa-123", h, cfg) is False


def test_jwt_roundtrip(cfg):
    token, expires_in = criar_jwt(7, 3, cfg)
    assert expires_in == 480 * 60
    claims = decodificar_jwt(token, cfg)
    assert claims["sub"] == "7" and claims["tv"] == 3 and claims["iss"] == "knowledge-hub"
    assert claims["jti"]


def _b64(d: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()


def test_jwt_tampered_payload_and_signature(cfg):
    token, _ = criar_jwt(1, 0, cfg)
    h, p, s = token.split(".")
    p2 = p[:-2] + ("A" if p[-2] != "A" else "B") + p[-1]
    s2 = s[:-2] + ("A" if s[-2] != "A" else "B") + s[-1]
    for ruim in (f"{h}.{p2}.{s}", f"{h}.{p}.{s2}"):
        with pytest.raises(TokenInvalido):
            decodificar_jwt(ruim, cfg)


def test_jwt_expired_with_injected_clock(cfg):
    passado = datetime.now(UTC) - timedelta(days=2)
    token, _ = criar_jwt(1, 0, cfg, agora=passado)
    with pytest.raises(TokenInvalido):
        decodificar_jwt(token, cfg)
    assert decodificar_jwt(token, cfg, agora=passado + timedelta(minutes=1))["sub"] == "1"


def test_jwt_other_secret(cfg):
    token, _ = criar_jwt(1, 0, cfg)
    outro = cfg.model_copy(update={"jwt_secret_key": SecretStr("o" * 40)})
    with pytest.raises(TokenInvalido):
        decodificar_jwt(token, outro)


def test_jwt_wrong_issuer(cfg):
    token, _ = criar_jwt(1, 0, cfg)
    outro = cfg.model_copy(update={"jwt_issuer": "outro"})
    with pytest.raises(TokenInvalido):
        decodificar_jwt(token, outro)


def test_jwt_alg_none_forged(cfg):
    agora = int(datetime.now(UTC).timestamp())
    claims = {"sub": "1", "iat": agora, "exp": agora + 600, "iss": "knowledge-hub", "tv": 0, "jti": "x"}
    forjado = f"{_b64({'alg': 'none', 'typ': 'JWT'})}.{_b64(claims)}."
    with pytest.raises(TokenInvalido):
        decodificar_jwt(forjado, cfg)


def test_jwt_hs512_rejected(cfg):
    agora = int(datetime.now(UTC).timestamp())
    claims = {"sub": "1", "iat": agora, "exp": agora + 600, "iss": "knowledge-hub", "tv": 0, "jti": "x"}
    token = jwt.encode(claims, SEGREDO, algorithm="HS512")
    with pytest.raises(TokenInvalido):
        decodificar_jwt(token, cfg)


def test_jwt_without_exp(cfg):
    agora = int(datetime.now(UTC).timestamp())
    claims = {"sub": "1", "iat": agora, "iss": "knowledge-hub", "tv": 0, "jti": "x"}
    token = jwt.encode(claims, SEGREDO, algorithm="HS256")
    with pytest.raises(TokenInvalido):
        decodificar_jwt(token, cfg)


@pytest.mark.parametrize("lixo", ["", "abc", "a.b.c", "x" * 600])
def test_jwt_garbage(cfg, lixo):
    with pytest.raises(TokenInvalido):
        decodificar_jwt(lixo, cfg)
