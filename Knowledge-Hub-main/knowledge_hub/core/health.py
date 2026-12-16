import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from knowledge_hub.core.config import get_settings
from knowledge_hub.core.db import get_engine, ping_database

logger = logging.getLogger("knowledge_hub.health")
router = APIRouter()

# Pool de modulo: uma verificacao presa nao bloqueia o /health seguinte.
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="health-db")


def _check_database() -> None:
    ping_database(get_engine())


def get_database_check() -> Callable[[], None]:
    return _check_database


@router.get("/health")
def health(check: Callable[[], None] = Depends(get_database_check)) -> JSONResponse:
    try:
        _executor.submit(check).result(timeout=get_settings().health_db_timeout)
    except Exception as exc:  # inclui TimeoutError; so o nome da classe vai ao log
        logger.warning("banco indisponível no /health (%s)", type(exc).__name__)
        return JSONResponse(
            status_code=503,
            content={"status": "degraded", "database": "unavailable"},
        )
    return JSONResponse(status_code=200, content={"status": "ok", "database": "ok"})
