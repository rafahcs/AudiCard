import time

from fastapi.testclient import TestClient

from knowledge_hub.core.config import get_settings
from knowledge_hub.core.health import get_database_check
from knowledge_hub.main import create_app

UNAVAILABLE = {"status": "degraded", "database": "unavailable"}


def _app_with_check(check):
    app = create_app()
    app.dependency_overrides[get_database_check] = lambda: check
    return app


def test_health_ok(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_health_database_unavailable():
    def _broken() -> None:
        raise RuntimeError("mysql+pymysql://user:secret@nonexistent-host.invalid:3306/nodb")

    response = TestClient(_app_with_check(_broken)).get("/health")
    assert response.status_code == 503
    assert response.json() == UNAVAILABLE
    body = response.text
    for forbidden in ("mysql", "pymysql", "password", "Traceback", "secret", "nonexistent"):
        assert forbidden not in body


def test_health_slow_check_times_out(monkeypatch):
    monkeypatch.setenv("HEALTH_DB_TIMEOUT", "0.5")
    get_settings.cache_clear()
    try:
        app = _app_with_check(lambda: time.sleep(2))
        started = time.monotonic()
        response = TestClient(app).get("/health")
        elapsed = time.monotonic() - started
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
    assert response.status_code == 503
    assert response.json() == UNAVAILABLE
    assert elapsed < 0.5 + 1


def test_health_exception_not_logged_with_details(caplog):
    def _broken() -> None:
        raise RuntimeError("segredo-no-log")

    with caplog.at_level("DEBUG"):
        TestClient(_app_with_check(_broken)).get("/health")
    assert "RuntimeError" in caplog.text
    assert "segredo-no-log" not in caplog.text
