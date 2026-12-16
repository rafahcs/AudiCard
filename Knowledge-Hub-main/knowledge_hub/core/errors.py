import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger("knowledge_hub.errors")


async def _validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Nunca devolve input, ctx nem msg: o padrao do FastAPI ecoaria valores enviados (senhas).
    campos = [
        {"campo": ".".join(str(p) for p in erro["loc"][1:]), "erro": str(erro["type"])}
        for erro in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": "Requisição inválida.", "campos": campos})


async def _unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error("erro nao tratado (%s)", type(exc).__name__)  # so o nome da classe
    return JSONResponse(status_code=500, content={"detail": "Erro interno."})


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, _validation_handler)
    app.add_exception_handler(Exception, _unhandled_handler)
