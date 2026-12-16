import pytest
from sqlalchemy import text

from knowledge_hub.modules.embeddings.models import RelatoEmbedding
from knowledge_hub.modules.embeddings.ollama import empacotar, normalizar
from knowledge_hub.modules.relatos import service as relatos
from knowledge_hub.modules.relatos.schemas import RelatoCriarIn


@pytest.fixture
def ana(criar_usuario_teste):
    return criar_usuario_teste(nome="Ana")[0]


@pytest.fixture
def beto(criar_usuario_teste):
    return criar_usuario_teste(nome="Beto")[0]


@pytest.fixture
def caio(criar_usuario_teste):
    return criar_usuario_teste(nome="Caio")[0]


@pytest.fixture
def novo_relato(db_session):
    def _criar(autor, visibilidade: str = "privado", titulo: str = "T") -> int:
        r = relatos.criar(db_session, autor.id, RelatoCriarIn(titulo=titulo, conteudo="C", visibilidade=visibilidade))
        return r.id

    return _criar


@pytest.fixture
def gravar_vetor(db_session):
    """Grava o vetor (normalizado) de um relato direto na tabela, como o worker faria."""

    def _gravar(relato_id: int, valores: list[float], modelo: str = "bge-m3") -> None:
        db_session.add(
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
        db_session.flush()

    return _gravar


@pytest.fixture
def limpar_jobs(db_session):
    db_session.execute(text("DELETE FROM jobs"))


# --- API (fase 8.3): sessoes reais, com commit, como em tests/busca ---------------------------------------


@pytest.fixture(autouse=True)
def _limpar_caches():
    from knowledge_hub.modules.busca import config as busca_config

    for fn in (busca_config.get_busca_settings, busca_config.get_gerador_de_consulta, busca_config.modelo_de_embedding):
        fn.cache_clear()
    yield
    for fn in (busca_config.get_busca_settings, busca_config.get_gerador_de_consulta, busca_config.modelo_de_embedding):
        fn.cache_clear()


@pytest.fixture
def cliente(mundo, auth_env):
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import Session

    from knowledge_hub.core.db import get_db
    from knowledge_hub.main import create_app

    app = create_app()

    def _db():
        sessao = Session(bind=mundo.engine)
        try:
            yield sessao
        finally:
            sessao.close()

    app.dependency_overrides[get_db] = _db
    return TestClient(app)


@pytest.fixture
def sugerir(mundo):
    """Grava uma sugestao pendente (como o worker faria); par em ordem canonica."""
    from knowledge_hub.modules.relacionamentos.models import SugestaoRelacionamento

    def _sugerir(a: int, b: int, similaridade: float = 0.8, estado: str = "pendente") -> int:
        menor, maior = sorted((a, b))
        s = SugestaoRelacionamento(
            relato_menor_id=menor, relato_maior_id=maior, similaridade=similaridade, modelo="bge-m3", estado=estado
        )
        mundo.db.add(s)
        mundo.db.commit()
        return s.id

    return _sugerir
