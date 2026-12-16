import pytest
from pydantic import ValidationError

from knowledge_hub.core import db
from knowledge_hub.core.config import Settings

URL = "mysql+pymysql://u:p@h:3306/db"


def test_build_engine_passes_connect_timeout(monkeypatch):
    captured: dict = {}
    monkeypatch.setattr(db, "create_engine", lambda url, **kwargs: captured.update(kwargs))
    db.build_engine(Settings(database_url=URL, db_connect_timeout=7))
    assert captured["connect_args"] == {
        "connect_timeout": 7,
        "read_timeout": 10,
        "write_timeout": 10,
    }
    assert captured["pool_pre_ping"] is True
    assert captured["pool_recycle"] == 3600


def test_connect_timeout_default(monkeypatch):
    monkeypatch.delenv("DB_CONNECT_TIMEOUT", raising=False)
    assert Settings(database_url=URL).db_connect_timeout == 5


@pytest.mark.parametrize("value", ["0", "31"])
def test_connect_timeout_out_of_range(value, monkeypatch):
    monkeypatch.setenv("DB_CONNECT_TIMEOUT", value)
    with pytest.raises(ValidationError):
        Settings(database_url=URL)


def test_build_engine_passes_read_and_write_timeout(monkeypatch):
    captured: dict = {}
    monkeypatch.setattr(db, "create_engine", lambda url, **kwargs: captured.update(kwargs))
    db.build_engine(Settings(database_url=URL, db_read_timeout=42))
    assert captured["connect_args"]["read_timeout"] == 42
    assert captured["connect_args"]["write_timeout"] == 42


def test_read_timeout_default(monkeypatch):
    monkeypatch.delenv("DB_READ_TIMEOUT", raising=False)
    assert Settings(database_url=URL).db_read_timeout == 10


@pytest.mark.parametrize("value", ["0", "301"])
def test_read_timeout_out_of_range(value, monkeypatch):
    monkeypatch.setenv("DB_READ_TIMEOUT", value)
    with pytest.raises(ValidationError):
        Settings(database_url=URL)


@pytest.mark.parametrize("value", ["0", "11"])
def test_health_db_timeout_out_of_range(value, monkeypatch):
    monkeypatch.setenv("HEALTH_DB_TIMEOUT", value)
    with pytest.raises(ValidationError):
        Settings(database_url=URL)
