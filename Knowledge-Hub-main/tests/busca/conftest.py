import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from knowledge_hub.core.db import get_db
from knowledge_hub.main import create_app
from knowledge_hub.modules.busca import config as busca_config
from knowledge_hub.modules.busca.router import obter_gerador
from knowledge_hub.modules.embeddings.models import RelatoEmbedding
from knowledge_hub.modules.embeddings.ollama import OllamaIndisponivel, Resultado, empacotar, normalizar

URL = "/api/v1/busca"
DIM = 4


class GeradorDeConsulta:
    """Gerador falso: o vetor da consulta e escolhido pelo teste; registra as chamadas."""

    def __init__(self) -> None:
        self.vetor = [1.0, 0.0, 0.0, 0.0]
        self.erro: Exception | None = None
        self.chamadas: list[str] = []

    def gerar(self, texto: str) -> Resultado:
        self.chamadas.append(texto)
        if self.erro is not None:
            raise self.erro
        return Resultado(empacotar(normalizar(list(self.vetor))), DIM, None, False)

    def fora_do_ar(self) -> None:
        self.erro = OllamaIndisponivel()


@pytest.fixture(autouse=True)
def _limpar_caches():
    for fn in (busca_config.get_busca_settings, busca_config.get_gerador_de_consulta, busca_config.modelo_de_embedding):
        fn.cache_clear()
    yield
    for fn in (busca_config.get_busca_settings, busca_config.get_gerador_de_consulta, busca_config.modelo_de_embedding):
        fn.cache_clear()


@pytest.fixture
def gerador():
    return GeradorDeConsulta()


@pytest.fixture
def cliente(mundo, auth_env, gerador):
    """Cliente cujas requisicoes usam sessoes reais (commit) e o gerador falso."""
    app = create_app()

    def _db():
        sessao = Session(bind=mundo.engine)
        try:
            yield sessao
        finally:
            sessao.close()

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[obter_gerador] = lambda: gerador
    return TestClient(app)


@pytest.fixture
def vetor_de(mundo):
    """Grava o vetor (normalizado) de um relato, como o worker faria."""

    def _gravar(relato_id: int, valores: list[float], modelo: str = "bge-m3") -> None:
        mundo.db.add(
            RelatoEmbedding(
                relato_id=relato_id,
                modelo=modelo,
                dimensao=len(valores),
                vetor=empacotar(normalizar(list(valores))),
                texto_hash="0" * 64,
                tokens=None,
                truncado=False,
            )
        )
        mundo.db.commit()

    return _gravar
