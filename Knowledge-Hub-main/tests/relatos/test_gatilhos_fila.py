"""Fase 6.3: o texto de um relato que nasce ou muda enfileira o evento na mesma transacao."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select

from knowledge_hub.core.fila import Job
from knowledge_hub.modules.relatos import service
from knowledge_hub.modules.relatos.schemas import RelatoAlterarIn, RelatoCriarIn
from knowledge_hub.modules.relatos.service import EVENTO_TEXTO_ALTERADO

AGORA = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
RAIZ = Path(__file__).resolve().parents[2] / "knowledge_hub"


@pytest.fixture
def a(criar_usuario_teste):
    return criar_usuario_teste(nome="Ana")[0]


def _jobs(db, relato_id=None):
    stmt = select(Job).where(Job.tipo == EVENTO_TEXTO_ALTERADO)
    if relato_id is not None:
        stmt = stmt.where(Job.alvo_id == relato_id)
    return list(db.scalars(stmt))


def _esvaziar(db):
    db.query(Job).delete()


def _criar(db, a):
    return service.criar(db, a.id, RelatoCriarIn(titulo="T", conteudo="C"))


def test_criar_manual_enfileira(db_session, a):
    r = _criar(db_session, a)
    jobs = _jobs(db_session, r.id)
    assert len(jobs) == 1 and jobs[0].estado == "pendente" and jobs[0].parametros is None


def test_criar_importado_enfileira(db_session, a):
    r = service.criar_importado(db_session, a.id, "T", "C", None, None, instante=AGORA)
    assert len(_jobs(db_session, r.id)) == 1


def test_atualizar_importado_enfileira(db_session, a):
    r = service.criar_importado(db_session, a.id, "T", "C", None, None, instante=AGORA)
    _esvaziar(db_session)
    service.atualizar_importado(db_session, r.id, "T2", "C2", None, None, instante=AGORA)
    assert len(_jobs(db_session, r.id)) == 1


@pytest.mark.parametrize("campos", [{"titulo": "Novo titulo"}, {"conteudo": "Novo conteudo"}, {"titulo": "X", "conteudo": "Y"}])
def test_alterar_texto_enfileira(db_session, a, campos):
    r = _criar(db_session, a)
    _esvaziar(db_session)
    service.alterar(db_session, a.id, r.id, RelatoAlterarIn(**campos))
    assert len(_jobs(db_session, r.id)) == 1


@pytest.mark.parametrize(
    "campos",
    [
        {"visibilidade": "publico"},
        {"metadados": {"k": "v"}},
        {"ocorrido_em": AGORA},
        {"titulo": "T"},  # mesmo valor
        {"conteudo": "C"},  # mesmo valor
        {"titulo": "T", "conteudo": "C", "visibilidade": "colecao"},
    ],
)
def test_alterar_sem_mudar_o_texto_nao_enfileira(db_session, a, campos):
    r = _criar(db_session, a)
    _esvaziar(db_session)
    service.alterar(db_session, a.id, r.id, RelatoAlterarIn(**campos))
    assert _jobs(db_session, r.id) == []


def test_varias_edicoes_geram_um_pendente(db_session, a):
    r = _criar(db_session, a)
    for i in range(5):
        service.alterar(db_session, a.id, r.id, RelatoAlterarIn(conteudo=f"versao {i}"))
    assert len(_jobs(db_session, r.id)) == 1


def test_transferir_do_legado_nao_enfileira(db_session, criar_usuario_teste):
    legado = criar_usuario_teste(nome="Legado")[0]
    legado.sistema = True
    db_session.flush()
    novo = criar_usuario_teste(nome="Novo")[0]
    r = service.criar_importado(db_session, legado.id, "T", "C", None, None, instante=AGORA)
    _esvaziar(db_session)
    service.transferir_do_legado(db_session, r.id, novo.id, instante=AGORA)
    assert _jobs(db_session, r.id) == []


def test_rollback_desfaz_o_job(db_session, a):
    antes = db_session.scalar(select(func.count()).select_from(Job))
    nested = db_session.begin_nested()
    r = _criar(db_session, a)
    assert len(_jobs(db_session, r.id)) == 1
    nested.rollback()
    assert db_session.scalar(select(func.count()).select_from(Job)) == antes


def test_rota_de_criar_e_alterar_enfileira(client, db_session, usuarios):
    _, headers = usuarios["A"]
    resp = client.post("/api/v1/relatos", json={"titulo": "T", "conteudo": "C"}, headers=headers)
    assert resp.status_code == 201
    rid = resp.json()["id"]
    assert len(_jobs(db_session, rid)) == 1
    _esvaziar(db_session)
    assert client.patch(f"/api/v1/relatos/{rid}", json={"visibilidade": "publico"}, headers=headers).status_code == 200
    assert _jobs(db_session, rid) == []
    assert client.patch(f"/api/v1/relatos/{rid}", json={"conteudo": "outro"}, headers=headers).status_code == 200
    assert len(_jobs(db_session, rid)) == 1


@pytest.mark.parametrize("nome", ["texto_para_indexacao", "ids_para_indexacao", "candidatos_para_sugestao"])
def test_nenhum_router_importa_as_funcoes_de_indexacao(nome):
    routers = list(RAIZ.rglob("router.py"))
    assert routers  # a busca encontra os routers
    for router in routers:
        assert nome not in router.read_text(encoding="utf-8"), router


def test_relatos_conhece_so_o_nome_do_evento():
    fonte = (RAIZ / "modules" / "relatos" / "service.py").read_text(encoding="utf-8")
    assert "modules.embeddings" not in fonte
