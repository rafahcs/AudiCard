import pytest

URL = "/api/v1/relatos"


@pytest.fixture
def usuarios(db_session, criar_usuario_teste, headers_de):
    """A (autor), B (outro comum) e D (administrador), com cabecalhos de autenticacao."""
    a, _ = criar_usuario_teste(nome="Ana")
    b, _ = criar_usuario_teste(nome="Beto")
    d, _ = criar_usuario_teste(nome="Dora")
    d.papel = "admin"
    db_session.flush()
    return {
        "A": (a, headers_de(a)),
        "B": (b, headers_de(b)),
        "D": (d, headers_de(d)),
    }
