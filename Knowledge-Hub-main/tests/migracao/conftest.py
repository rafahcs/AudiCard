import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select

from knowledge_hub.modules.migracao.models import ImportacaoJson
from knowledge_hub.modules.relatos.models import Relato

TEXTO_SECRETO = "Texto secreto do relato XYZZY"
URL_SECRETA = "https://interno.example.com/caminho/segredo"
RESPOSTA_SECRETA = "Resposta do desenvolvedor confidencial QWERTY"


def relato_json(relator="Maria Silva", relato=TEXTO_SECRETO, **kw):
    obj = {
        "relato": relato,
        "relator": relator,
        "data": "2026-03-10T14:30:00",
        "status": "Bruto",
        "prioridade": "alta",
        "origem": "frontend",
        "url": URL_SECRETA,
        "resposta_dev": RESPOSTA_SECRETA,
    }
    obj.update(kw)
    return obj


def escrever(pasta: Path, nome: str, obj=None, bruto: bytes | None = None) -> Path:
    caminho = pasta / nome
    caminho.write_bytes(bruto if bruto is not None else json.dumps(obj if obj is not None else relato_json()).encode())
    return caminho


@pytest.fixture
def pasta(tmp_path) -> Path:
    p = tmp_path / "reports"
    p.mkdir()
    return p


@pytest.fixture
def mapa_arq(tmp_path):
    def _mapa(relatores: dict[str, str]) -> Path:
        caminho = tmp_path / "mapa_relatores.json"
        caminho.write_text(json.dumps({"relatores": relatores}), encoding="utf-8")
        return caminho

    return _mapa


@pytest.fixture
def maria(db_session, criar_usuario_teste):
    u, _ = criar_usuario_teste(email="maria@example.com", nome="Maria")
    db_session.commit()
    return u


@pytest.fixture
def abrir(db_session):
    return lambda: db_session


@pytest.fixture
def contar(db_session):
    def _contar():
        return (
            db_session.scalar(select(func.count()).select_from(Relato)),
            db_session.scalar(select(func.count()).select_from(ImportacaoJson)),
        )

    return _contar


@pytest.fixture
def agora():
    return datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
