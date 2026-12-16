import pytest
from pydantic import ValidationError

from knowledge_hub.core.config import AuthSettings, Settings
from tests.conftest import ensure_test_database

URL = "placeholder://u:p@h/db"


def test_missing_database_url_fails(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError):
        Settings()


def test_invalid_log_level_fails(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("LOG_LEVEL", "VERBOSE")
    with pytest.raises(ValidationError):
        Settings()


def test_invalid_environment_fails(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("ENVIRONMENT", "staging")
    with pytest.raises(ValidationError):
        Settings()


def test_valid_settings(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("ENVIRONMENT", "test")
    s = Settings()
    assert s.log_level == "DEBUG"
    assert s.environment == "test"


def test_guard_rejects_non_test_database():
    with pytest.raises(ValueError):
        ensure_test_database("mysql+pymysql://u:p@h:3306/knowledge_hub")
    with pytest.raises(ValueError):
        ensure_test_database(None)


def test_guard_accepts_test_database():
    url = "mysql+pymysql://u:p@h:3306/knowledge_hub_test"
    assert ensure_test_database(url) == url


SEGREDO = "a" * 32


def test_auth_missing_secret_fails(monkeypatch):
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    with pytest.raises(ValidationError):
        AuthSettings()


@pytest.mark.parametrize("valor", ["", "a" * 31, "CHANGE_ME_" + "x" * 30])
def test_auth_invalid_secret_fails_without_echo(monkeypatch, valor):
    monkeypatch.setenv("JWT_SECRET_KEY", valor)
    with pytest.raises(ValidationError) as exc:
        AuthSettings()
    if valor:
        assert valor not in str(exc.value)


def test_auth_valid_secret_and_defaults(monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", SEGREDO)
    s = AuthSettings()
    assert s.jwt_expire_minutes == 480
    assert s.cadastro_aberto is True
    assert s.jwt_issuer == "knowledge-hub"


@pytest.mark.parametrize("minutos", ["0", "1441"])
def test_auth_expire_out_of_range(monkeypatch, minutos):
    monkeypatch.setenv("JWT_SECRET_KEY", SEGREDO)
    monkeypatch.setenv("JWT_EXPIRE_MINUTES", minutos)
    with pytest.raises(ValidationError):
        AuthSettings()


def test_auth_repr_hides_secret(monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", SEGREDO)
    s = AuthSettings()
    assert SEGREDO not in repr(s)
    assert SEGREDO not in str(s)
