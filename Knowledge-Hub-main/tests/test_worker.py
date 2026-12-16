import logging
import os
import signal
import threading
import time

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError

from knowledge_hub.core.config import get_settings
from knowledge_hub.core.db import ping_database
from knowledge_hub.worker import healthcheck, runner
from knowledge_hub.worker.config import WorkerSettings


def _ok() -> None:
    return None


def _fail() -> None:
    raise OperationalError("SELECT 1", {}, Exception("secret host"))


@pytest.fixture
def heartbeat(tmp_path):
    return tmp_path / "heartbeat"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in (
        "WORKER_POLL_INTERVAL",
        "WORKER_HEARTBEAT_FILE",
        "WORKER_HEARTBEAT_MAX_AGE",
        "WORKER_JOB_LEASE",
        "OLLAMA_TIMEOUT",
        "OLLAMA_BASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)


def _worker(check, heartbeat, interval=0.05, stop=None):
    return runner.Worker(check, heartbeat, interval, stop or threading.Event())


def test_run_once_writes_heartbeat(heartbeat):
    _worker(_ok, heartbeat).run_once()
    assert heartbeat.exists()
    assert time.time() - heartbeat.stat().st_mtime < 5


def test_failure_is_logged_once_without_details(heartbeat, caplog):
    caplog.set_level(logging.INFO, logger="knowledge_hub.worker")
    worker = _worker(_fail, heartbeat)
    for _ in range(3):
        worker.run_once()
    assert heartbeat.exists()
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "OperationalError" in caplog.text
    assert "secret" not in caplog.text
    assert "host" not in caplog.text


def test_recovery_is_logged_once(heartbeat, caplog):
    caplog.set_level(logging.INFO, logger="knowledge_hub.worker")
    checks = iter([_fail, _ok, _ok])
    worker = _worker(lambda: next(checks)(), heartbeat)
    for _ in range(3):
        worker.run_once()
    recoveries = [r for r in caplog.records if r.levelno == logging.INFO]
    assert len(recoveries) == 1
    assert "novamente" in recoveries[0].getMessage()


def test_check_database_against_test_database(engine):
    ping_database(engine)


def test_unreachable_database_does_not_leak(heartbeat, caplog):
    caplog.set_level(logging.DEBUG, logger="knowledge_hub.worker")
    broken = create_engine(
        "mysql+pymysql://user:secret@nonexistent-host.invalid:3306/nodb",
        connect_args={"connect_timeout": 2},
    )
    _worker(lambda: ping_database(broken), heartbeat).run_once()
    broken.dispose()
    own = "\n".join(r.getMessage() for r in caplog.records if r.name == "knowledge_hub.worker")
    assert own
    for forbidden in ("secret", "nonexistent", "pymysql", "mysql+"):
        assert forbidden not in own


def test_run_stops_and_removes_heartbeat(heartbeat):
    stop = threading.Event()
    worker = _worker(_ok, heartbeat, stop=stop)
    result: list[int] = []
    thread = threading.Thread(target=lambda: result.append(worker.run()), daemon=True)
    thread.start()
    deadline = time.time() + 2
    while not heartbeat.exists() and time.time() < deadline:
        time.sleep(0.01)
    assert heartbeat.exists()
    stop.set()
    thread.join(timeout=2)
    assert not thread.is_alive()
    assert result == [0]
    assert not heartbeat.exists()


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGINT])
def test_signals_request_stop(signum):
    stop = threading.Event()
    previous = runner.install_signal_handlers(stop)
    try:
        signal.raise_signal(signum)
        assert stop.wait(1)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def test_healthcheck(heartbeat, monkeypatch):
    monkeypatch.setenv("WORKER_HEARTBEAT_FILE", str(heartbeat))
    assert healthcheck.is_healthy(heartbeat, 30) is False
    assert healthcheck.main() == 1
    heartbeat.touch()
    assert healthcheck.is_healthy(heartbeat, 30) is True
    assert healthcheck.main() == 0
    assert healthcheck.is_healthy(heartbeat, 30, now=heartbeat.stat().st_mtime + 31) is False
    old = time.time() - 120
    os.utime(heartbeat, (old, old))
    assert healthcheck.main() == 1


def test_worker_settings_defaults():
    settings = WorkerSettings()
    assert settings.poll_interval == 5
    assert settings.heartbeat_max_age == 90
    assert settings.job_lease == 600
    assert settings.ollama_timeout == 60


@pytest.mark.parametrize(
    "env",
    [
        {"WORKER_POLL_INTERVAL": "0"},
        {"WORKER_POLL_INTERVAL": "-1"},
        {"WORKER_POLL_INTERVAL": "61"},
        {"WORKER_POLL_INTERVAL": "5", "WORKER_HEARTBEAT_MAX_AGE": "10"},
        # heartbeat_max_age > 2 * poll_interval + OLLAMA_TIMEOUT (10 + 60 = 70)
        {"WORKER_HEARTBEAT_MAX_AGE": "70"},
        {"WORKER_HEARTBEAT_MAX_AGE": "100", "OLLAMA_TIMEOUT": "90"},
        {"OLLAMA_TIMEOUT": "0"},
        {"OLLAMA_TIMEOUT": "601"},
        # job_lease deve passar de OLLAMA_TIMEOUT
        {"WORKER_JOB_LEASE": "60"},
        {"WORKER_JOB_LEASE": "0"},
    ],
)
def test_worker_settings_invalid(env, monkeypatch):
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        WorkerSettings()


def test_main_invalid_config_returns_2(monkeypatch, caplog):
    monkeypatch.setenv("DATABASE_URL", "mysql+pymysql://u:p@h:3306/db")
    monkeypatch.setenv("WORKER_POLL_INTERVAL", "abc")
    root_level = logging.getLogger().level
    get_settings.cache_clear()
    try:
        assert runner.main() == 2
    finally:
        get_settings.cache_clear()
        logging.getLogger().setLevel(root_level)
    assert "poll_interval" in caplog.text
    assert "abc" not in caplog.text


def test_worker_settings_limites_validos(monkeypatch):
    monkeypatch.setenv("WORKER_HEARTBEAT_MAX_AGE", "71")
    assert WorkerSettings().heartbeat_max_age == 71
    monkeypatch.setenv("OLLAMA_TIMEOUT", "100")
    monkeypatch.setenv("WORKER_HEARTBEAT_MAX_AGE", "111")
    monkeypatch.setenv("WORKER_JOB_LEASE", "101")
    assert WorkerSettings().ollama_timeout == 100


def test_main_url_externa_retorna_2_sem_a_url_no_log(monkeypatch, caplog):
    monkeypatch.setenv("DATABASE_URL", "mysql+pymysql://u:p@h:3306/db")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://externo.example.com:11434")
    root_level = logging.getLogger().level
    get_settings.cache_clear()
    try:
        assert runner.main() == 2
    finally:
        get_settings.cache_clear()
        logging.getLogger().setLevel(root_level)
    assert "ollama_base_url" in caplog.text
    assert "externo" not in caplog.text
    assert "example.com" not in caplog.text
