import itertools
import os
import secrets
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.engine.url import make_url
from sqlalchemy.orm import Session

from knowledge_hub.core import acesso
from knowledge_hub.core.config import get_auth_settings
from knowledge_hub.core.db import get_db, ping_database
from knowledge_hub.core.health import get_database_check
from knowledge_hub.main import create_app
from knowledge_hub.core.security import criar_jwt
from knowledge_hub.modules.identidade import service

ROOT = Path(__file__).resolve().parent.parent


def ensure_test_database(url: str | None) -> str:
    """Recusa qualquer URL ausente ou cujo banco nao termine em _test."""
    if not url:
        raise ValueError("TEST_DATABASE_URL nao definida")
    database = make_url(url).database or ""
    if not database.endswith("_test"):
        raise ValueError("O banco de testes deve ter nome terminado em '_test'")
    return url


def alembic_config(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.attributes["database_url"] = url
    return cfg


@pytest.fixture(scope="session")
def test_database_url() -> str:
    try:
        return ensure_test_database(os.environ.get("TEST_DATABASE_URL"))
    except ValueError as exc:
        pytest.exit(str(exc), returncode=2)


@pytest.fixture(scope="session")
def engine(test_database_url: str) -> Iterator[Engine]:
    command.upgrade(alembic_config(test_database_url), "head")
    eng = create_engine(test_database_url)
    yield eng
    eng.dispose()


@pytest.fixture
def db_session(engine: Engine) -> Iterator[Session]:
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def auth_env(monkeypatch) -> str:
    """Ambiente de autenticacao de teste: segredo gerado e Argon2 minimo."""
    segredo = secrets.token_hex(32)
    monkeypatch.setenv("JWT_SECRET_KEY", segredo)
    monkeypatch.setenv("ARGON2_TIME_COST", "1")
    monkeypatch.setenv("ARGON2_MEMORY_COST_KIB", "8192")
    monkeypatch.setenv("ARGON2_PARALLELISM", "1")
    get_auth_settings.cache_clear()
    yield segredo
    get_auth_settings.cache_clear()


@pytest.fixture
def app(db_session: Session, engine: Engine, auth_env):
    application = create_app()

    def _override() -> Iterator[Session]:
        yield db_session

    application.dependency_overrides[get_db] = _override
    # O /health nao usa get_db: verifica o banco de testes real.
    application.dependency_overrides[get_database_check] = lambda: (lambda: ping_database(engine))
    return application


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app)


_contador = itertools.count(1)


@pytest.fixture
def auth_settings(auth_env):
    return get_auth_settings()


@pytest.fixture
def criar_usuario_teste(db_session, auth_settings):
    """Cria usuario (flush) e devolve (usuario, senha)."""

    def _criar(email: str | None = None, nome: str = "Teste", senha: str | None = None):
        email = email or f"u{next(_contador)}-{secrets.token_hex(3)}@example.com"
        senha = senha or secrets.token_urlsafe(18)
        usuario = service.criar_usuario(db_session, auth_settings, email=email, nome=nome, senha=senha)
        return usuario, senha

    return _criar


@pytest.fixture(autouse=True)
def _isolar_registro_acesso(monkeypatch):
    """O registro da condicao de compartilhamento e estado global de processo.

    Cada teste comeca sem registro e o valor original e restaurado ao final, para a suite
    funcionar em qualquer ordem. Quem precisa da condicao usa `create_app()` ou `registro_colecoes`.
    """
    monkeypatch.setattr(acesso, "_condicao_compartilhamento", None)


@pytest.fixture
def registro_colecoes():
    """Registra a condicao de compartilhamento de colecoes (o que `create_app()` faz)."""
    from knowledge_hub.modules.colecoes import service as colecoes_service

    if not acesso.condicao_compartilhamento_registrada():
        acesso.registrar_condicao_compartilhamento(colecoes_service.condicao_compartilhado)


@pytest.fixture
def headers_de(auth_settings):
    def _headers(usuario) -> dict[str, str]:
        token, _ = criar_jwt(usuario.id, usuario.versao_token, auth_settings)
        return {"Authorization": f"Bearer {token}"}

    return _headers


class _SessaoEmprestada:
    """Delega tudo a `db_session`, mas `close()` nao faz nada: o teste dono da sessao a encerra.

    Serve ao codigo que abre e fecha sessoes proprias (fila, tratadores, worker) dentro da
    transacao do teste, que e desfeita no fim.
    """

    def __init__(self, sessao: Session) -> None:
        self._sessao = sessao

    def close(self) -> None:
        return None

    def __getattr__(self, nome: str):
        return getattr(self._sessao, nome)


@pytest.fixture
def abrir_sessao(db_session):
    """Fabrica de sessoes para `fila.processar`, tratadores e worker, presa a `db_session`."""
    return lambda: _SessaoEmprestada(db_session)


@pytest.fixture
def jobs_commitados(engine):
    """Sessoes reais (commit de verdade) para testar concorrencia; limpa a tabela jobs antes e depois."""
    from sqlalchemy import text

    def _limpar() -> None:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM jobs"))

    _limpar()
    sessoes: list[Session] = []

    def _nova() -> Session:
        s = Session(bind=engine)
        sessoes.append(s)
        return s

    yield _nova
    for s in sessoes:
        s.rollback()
        s.close()
    _limpar()


class MundoCommitado:
    """Dados gravados com commit de verdade, para o que a transacao desfeita de `db_session` nao alcanca.

    O indice FULLTEXT do InnoDB so enxerga linhas ja confirmadas, entao a busca textual precisa de
    commit. Tudo o que for criado aqui e apagado ao final (fixture `mundo`).
    """

    def __init__(self, engine: Engine, auth_settings) -> None:
        self.engine = engine
        self.auth_settings = auth_settings
        self.db = Session(bind=engine, expire_on_commit=False)
        self.usuarios: list = []
        self.usuario_ids: list[int] = []
        self.relato_ids: list[int] = []
        self.colecao_ids: list[int] = []

    def usuario(self, nome: str = "Teste"):
        email = f"m{next(_contador)}-{secrets.token_hex(3)}@example.com"
        u = service.criar_usuario(
            self.db, self.auth_settings, email=email, nome=nome, senha=secrets.token_urlsafe(18)
        )
        self.db.commit()
        self.usuarios.append(u)
        self.usuario_ids.append(u.id)
        return u

    def headers(self, usuario) -> dict[str, str]:
        token, _ = criar_jwt(usuario.id, usuario.versao_token, self.auth_settings)
        return {"Authorization": f"Bearer {token}"}

    def relato(self, autor, titulo: str, conteudo: str = "conteudo", visibilidade: str = "privado") -> int:
        from knowledge_hub.modules.relatos import service as relatos
        from knowledge_hub.modules.relatos.schemas import RelatoCriarIn

        r = relatos.criar(
            self.db, autor.id, RelatoCriarIn(titulo=titulo, conteudo=conteudo, visibilidade=visibilidade)
        )
        self.db.commit()
        self.relato_ids.append(r.id)
        return r.id

    def colecao_coletiva(self, dono, membros=(), relatos=()) -> int:
        from knowledge_hub.modules.colecoes import service as colecoes
        from knowledge_hub.modules.colecoes.schemas import ColecaoCriarIn

        c = colecoes.criar(self.db, dono.id, ColecaoCriarIn(nome=f"Col {secrets.token_hex(3)}", tipo="coletiva"))
        for m in membros:
            colecoes.adicionar_membro(self.db, dono.id, c.id, m.email)
        for rid in relatos:
            colecoes.adicionar_relato(self.db, dono.id, c.id, rid)
        self.db.commit()
        self.colecao_ids.append(c.id)
        return c.id

    def limpar(self) -> None:
        from sqlalchemy import bindparam, text

        self.db.rollback()
        self.db.close()
        with self.engine.begin() as conn:
            for sql, ids in (
                ("DELETE FROM jobs WHERE alvo_id IN :ids", self.relato_ids),
                ("DELETE FROM colecoes WHERE id IN :ids", self.colecao_ids),
                ("DELETE FROM relatos WHERE id IN :ids", self.relato_ids),
                ("DELETE FROM tokens_api WHERE usuario_id IN :ids", self.usuario_ids),
                ("DELETE FROM usuarios WHERE id IN :ids", self.usuario_ids),
            ):
                if ids:
                    conn.execute(text(sql).bindparams(bindparam("ids", expanding=True)), {"ids": ids})


@pytest.fixture
def mundo(engine: Engine, auth_settings, registro_colecoes) -> Iterator[MundoCommitado]:
    m = MundoCommitado(engine, auth_settings)
    try:
        yield m
    finally:
        m.limpar()
