import pytest

from knowledge_hub.modules.colecoes import service
from knowledge_hub.modules.colecoes.schemas import ColecaoCriarIn
from knowledge_hub.modules.relatos import service as relatos
from knowledge_hub.modules.relatos.schemas import RelatoCriarIn

URL = "/api/v1/colecoes"


@pytest.fixture(autouse=True)
def _registro(registro_colecoes):
    """Toda a suite de colecoes roda com a condicao de compartilhamento registrada."""


@pytest.fixture
def usuarios(db_session, criar_usuario_teste, headers_de):
    """A (autor), B (membro), C (nao membro) e D (admin, nao membro)."""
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
    def _criar(autor, visibilidade="colecao", titulo="Relato"):
        return relatos.criar(
            db_session, autor.id, RelatoCriarIn(titulo=titulo, conteudo="conteudo", visibilidade=visibilidade)
        )

    return _criar


@pytest.fixture
def nova_colecao(db_session):
    def _criar(dono, nome="Col", tipo="coletiva", membros=()):
        c = service.criar(db_session, dono.id, ColecaoCriarIn(nome=nome, tipo=tipo))
        for m in membros:
            service.adicionar_membro(db_session, dono.id, c.id, m.email)
        return c

    return _criar
