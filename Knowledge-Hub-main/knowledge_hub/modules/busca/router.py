import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AfterValidator
from sqlalchemy.orm import Session

from knowledge_hub.core.db import get_db
from knowledge_hub.modules.busca import service
from knowledge_hub.modules.busca.config import (
    BuscaSettings,
    get_busca_settings,
    get_gerador_de_consulta,
    modelo_de_embedding,
)
from knowledge_hub.modules.busca.schemas import Modo, ResultadoBuscaOut
from knowledge_hub.modules.embeddings.ollama import GeradorEmbeddings
from knowledge_hub.modules.identidade.deps import UsuarioAutenticado, usuario_atual
from knowledge_hub.modules.relatos.schemas import Visibilidade

INDISPONIVEL = "Busca semântica indisponível no momento."
ROTA = "/api/v1/busca"

router = APIRouter(prefix=ROTA)


def _consulta(q: str) -> str:
    # A mensagem do ValueError nao e devolvida: o tratador de 422 so informa campo e tipo do erro.
    try:
        return service.normalizar_consulta(q)
    except service.ConsultaInvalida:
        raise ValueError("consulta invalida") from None


Consulta = Annotated[str, AfterValidator(_consulta)]


def obter_gerador() -> GeradorEmbeddings:
    """Dependencia substituivel: os testes trocam o cliente do Ollama por um falso."""
    return get_gerador_de_consulta()


@router.get("", response_model=ResultadoBuscaOut)
def buscar(
    q: Consulta,
    modo: Modo = "hibrida",
    escopo: Literal["meus", "todos"] = "todos",
    visibilidade: Visibilidade | None = None,
    limite: Annotated[int, Query(ge=1, le=service.LIMITE_MAX)] = service.LIMITE_PADRAO,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
    gerador: GeradorEmbeddings = Depends(obter_gerador),
    config: BuscaSettings = Depends(get_busca_settings),
) -> ResultadoBuscaOut:
    try:
        busca = service.buscar(
            db,
            atual.id,
            q,
            modo=modo,
            escopo=escopo,
            visibilidade=visibilidade,
            limite=limite,
            gerador=gerador,
            config=config,
            modelo=modelo_de_embedding(),
        )
    except service.SemanticaIndisponivel:
        raise HTTPException(status_code=503, detail=INDISPONIVEL) from None
    return service.resultado(busca)


class FiltroConsultaNoLogDeAcesso(logging.Filter):
    """Troca a query string da rota de busca por `?…` na linha de acesso do Uvicorn (secao 6.3).

    A linha do Uvicorn tem os argumentos (cliente, metodo, caminho com query, versao HTTP, status).
    """

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            caminho = args[2]
            if caminho.startswith(ROTA) and "?" in caminho:
                record.args = (*args[:2], caminho.split("?", 1)[0] + "?…", *args[3:])
        return True


def instalar_filtro_de_acesso() -> None:
    """Idempotente: `create_app()` pode ser chamado mais de uma vez no mesmo processo."""
    logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, FiltroConsultaNoLogDeAcesso) for f in logger.filters):
        logger.addFilter(FiltroConsultaNoLogDeAcesso())
