from fastapi import FastAPI

from knowledge_hub.bootstrap import registrar_extensoes
from knowledge_hub.core.config import get_auth_settings, get_settings
from knowledge_hub.core.errors import register_error_handlers
from knowledge_hub.core.health import router as health_router
from knowledge_hub.modules.busca.config import get_busca_settings, get_gerador_de_consulta
from knowledge_hub.modules.busca.router import instalar_filtro_de_acesso
from knowledge_hub.modules.busca.router import router as busca_router
from knowledge_hub.modules.colecoes.router import router as colecoes_router
from knowledge_hub.modules.colecoes.router import router_lote as colecoes_dos_relatos_router
from knowledge_hub.modules.colecoes.router import router_relato as colecoes_do_relato_router
from knowledge_hub.modules.identidade.router import router as identidade_router
from knowledge_hub.modules.relacionamentos.router import router as relacionamentos_router
from knowledge_hub.modules.relatos.router import router as relatos_router
from knowledge_hub.modules.taxonomia.router import router as taxonomia_router


def create_app() -> FastAPI:
    get_auth_settings()  # falha cedo se o segredo JWT estiver ausente ou fraco
    get_busca_settings()
    get_gerador_de_consulta()  # falha cedo se OLLAMA_BASE_URL nao for um host local permitido
    instalar_filtro_de_acesso()  # a consulta da busca nao vai ao log de acesso
    prod = get_settings().environment == "prod"
    app = FastAPI(
        title="Knowledge Hub",
        docs_url=None if prod else "/docs",
        redoc_url=None if prod else "/redoc",
        openapi_url=None if prod else "/openapi.json",
    )
    registrar_extensoes()  # idempotente: create_app pode repetir
    register_error_handlers(app)
    app.include_router(health_router)
    app.include_router(identidade_router)
    app.include_router(relatos_router)
    app.include_router(colecoes_router)
    app.include_router(colecoes_do_relato_router)
    app.include_router(colecoes_dos_relatos_router)
    app.include_router(taxonomia_router)
    app.include_router(busca_router)
    app.include_router(relacionamentos_router)
    return app
