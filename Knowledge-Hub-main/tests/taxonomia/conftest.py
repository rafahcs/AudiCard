import pytest

from knowledge_hub.modules.relatos import service as relatos
from knowledge_hub.modules.relatos.schemas import RelatoCriarIn
from knowledge_hub.modules.taxonomia import service
from knowledge_hub.modules.taxonomia.schemas import ConceitoCriarIn


@pytest.fixture(autouse=True)
def _registro(registro_colecoes):
    """A suite de taxonomia roda com a condicao de compartilhamento de colecoes registrada."""


@pytest.fixture
def usuarios(db_session, criar_usuario_teste, headers_de):
    """A (autor), B, C (usuarios comuns) e D (admin)."""
    resultado = {}
    for chave, nome in (("A", "Ana"), ("B", "Beto"), ("C", "Caio"), ("D", "Dora")):
        u, _ = criar_usuario_teste(nome=nome, email=f"{nome.lower()}-{chave}@example.com")
        if chave == "D":
            u.papel = "admin"
        resultado[chave] = (u, headers_de(u))
    db_session.flush()
    return resultado


@pytest.fixture
def novo_relato(db_session):
    def _criar(autor, visibilidade="privado", titulo="Relato"):
        return relatos.criar(
            db_session, autor.id, RelatoCriarIn(titulo=titulo, conteudo="conteudo", visibilidade=visibilidade)
        )

    return _criar


@pytest.fixture
def novo_conceito(db_session):
    def _criar(criador, preferido="Lentidão", sinonimos=("demora", "travando"), descricao=None):
        return service.criar(
            db_session,
            criador.id,
            ConceitoCriarIn(termo_preferido=preferido, sinonimos=list(sinonimos), descricao=descricao),
        )

    return _criar
