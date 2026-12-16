"""Fase 6.4: laco do worker com a fila e o gerador falso."""

import logging
import threading
from functools import partial

import pytest
from sqlalchemy import select, text

from knowledge_hub.core import fila
from knowledge_hub.modules.embeddings import service
from knowledge_hub.modules.embeddings.models import RelatoEmbedding
from knowledge_hub.modules.embeddings.ollama import OllamaIndisponivel
from knowledge_hub.modules.relatos.service import EVENTO_TEXTO_ALTERADO
from knowledge_hub.worker import runner
from tests.embeddings.conftest import config_local, inserir_relato

CONFIG = config_local()


class Batimento:
    """Heartbeat falso: so conta os `touch`."""

    def __init__(self) -> None:
        self.toques = 0

    def touch(self) -> None:
        self.toques += 1

    def unlink(self, missing_ok: bool = False) -> None:
        pass


class Relogio:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def tratador(monkeypatch, gerador):
    monkeypatch.setattr(fila, "_TRATADORES", {})
    fila.registrar_tratador(
        EVENTO_TEXTO_ALTERADO, partial(service.tratar_relato_texto_alterado, gerador=gerador, config=CONFIG)
    )
    # O vetor gravado enfileira o evento da fase 8; aqui ele so e concluido, sem efeito.
    fila.registrar_tratador(
        service.EVENTO_EMBEDDING_ATUALIZADO, lambda abrir, job: _concluir_sem_efeito(abrir, job)
    )


def _concluir_sem_efeito(abrir_sessao, job) -> None:
    db = abrir_sessao()
    fila.concluir(db, job.id, "ignorado")
    db.commit()


def _worker(abrir_sessao, batimento=None, relogio=None, stop=None, lease=600):
    return runner.Worker(
        lambda: None,
        batimento or Batimento(),
        0.01,
        stop or threading.Event(),
        abrir_sessao=abrir_sessao,
        job_lease=lease,
        relogio=relogio or Relogio(),
    )


def _estados(db):
    db.expire_all()
    return [r for r in db.execute(text("SELECT estado, resultado, tentativas FROM jobs WHERE tipo <> 'relato_embedding_atualizado' ORDER BY id"))]


def _liberar_jobs(db):
    db.execute(text("UPDATE jobs SET disponivel_em = UTC_TIMESTAMP(6) - INTERVAL 1 SECOND WHERE estado = 'pendente'"))


def test_laco_processa_varios_jobs_e_toca_o_heartbeat_entre_eles(db_session, abrir_sessao, autor, tratador, gerador):
    ids = [inserir_relato(db_session, autor.id, f"T{i}", f"C{i}") for i in range(3)]
    for i in ids:
        fila.enfileirar(db_session, EVENTO_TEXTO_ALTERADO, i)
    batimento = Batimento()
    worker = _worker(abrir_sessao, batimento)
    mais = worker.run_once()
    assert mais is False  # esvaziou a fila
    assert _estados(db_session) == [("concluido", "indexado", 0)] * 3
    assert len(gerador.chamadas) == 3
    assert batimento.toques >= 3 + 1  # um por job e o da volta
    assert set(db_session.scalars(select(RelatoEmbedding.relato_id))) >= set(ids)


def test_ollama_indisponivel_pausa_dobra_e_zera_no_sucesso(db_session, abrir_sessao, autor, tratador, gerador, caplog):
    caplog.set_level(logging.INFO, logger="knowledge_hub.worker")
    gerador.erro = OllamaIndisponivel()
    rid = inserir_relato(db_session, autor.id)
    fila.enfileirar(db_session, EVENTO_TEXTO_ALTERADO, rid)
    relogio = Relogio()
    worker = _worker(abrir_sessao, relogio=relogio)

    worker.run_once()  # falha 1: pausa 5 s
    assert worker._pausa_atual == 5
    assert _estados(db_session) == [("pendente", None, 0)]  # nao conta tentativa
    chamadas = len(gerador.chamadas)

    relogio.t = 1  # ainda em pausa: nem pega job
    _liberar_jobs(db_session)
    worker.run_once()
    assert len(gerador.chamadas) == chamadas

    pausas = [5]
    for _ in range(7):
        relogio.t += worker._pausa_atual + 0.1
        _liberar_jobs(db_session)
        worker.run_once()
        pausas.append(worker._pausa_atual)
    assert pausas == [5, 10, 20, 40, 80, 160, 300, 300]
    assert _estados(db_session) == [("pendente", None, 0)]

    # Sem repeticao de aviso durante toda a sequencia de falhas.
    avisos = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(avisos) == 1

    gerador.erro = None  # o Ollama voltou
    relogio.t += 301
    _liberar_jobs(db_session)
    worker.run_once()
    assert _estados(db_session) == [("concluido", "indexado", 0)]
    assert worker._pausa_atual == 0 and worker._pausa_ate == 0
    assert "disponível novamente" in caplog.text
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1


def test_modelo_ausente_loga_o_aviso_de_pull_uma_vez(db_session, abrir_sessao, autor, tratador, gerador, caplog):
    from knowledge_hub.modules.embeddings.ollama import ModeloAusente

    caplog.set_level(logging.INFO, logger="knowledge_hub.worker")
    gerador.erro = ModeloAusente("bge-m3")
    fila.enfileirar(db_session, EVENTO_TEXTO_ALTERADO, inserir_relato(db_session, autor.id))
    relogio = Relogio()
    worker = _worker(abrir_sessao, relogio=relogio)
    for _ in range(3):
        relogio.t += 400
        _liberar_jobs(db_session)
        worker.run_once()
    assert caplog.text.count("ollama pull bge-m3") == 1


def test_sigterm_entre_jobs_encerra_com_codigo_0(db_session, abrir_sessao, autor, tratador, gerador):
    for i in range(3):
        fila.enfileirar(db_session, EVENTO_TEXTO_ALTERADO, inserir_relato(db_session, autor.id, f"T{i}"))
    stop = threading.Event()
    gerador.ao_gerar = stop.set  # o pedido de parada chega durante o primeiro job
    worker = _worker(abrir_sessao, stop=stop)
    assert worker.run() == 0
    estados = [e[0] for e in _estados(db_session)]
    assert estados.count("concluido") == 1 and estados.count("pendente") == 2  # terminou o job em andamento


def test_job_de_tipo_desconhecido_falha_sem_tentar_de_novo(db_session, abrir_sessao, tratador):
    fila.enfileirar(db_session, "tipo_sem_tratador", 1)
    _worker(abrir_sessao).run_once()
    assert _estados(db_session) == [("falhou", None, 0)]


def test_laco_recupera_job_preso(db_session, abrir_sessao, tratador):
    fila.enfileirar(db_session, EVENTO_TEXTO_ALTERADO, 424242)
    fila.pegar_proximo(db_session)
    db_session.execute(text("UPDATE jobs SET iniciado_em = UTC_TIMESTAMP(6) - INTERVAL 2 HOUR"))
    # Passado o lease, o job preso volta a pendente contando uma tentativa (com espera de 1 min).
    _worker(abrir_sessao).run_once()
    assert _estados(db_session) == [("pendente", None, 1)]
    db_session.expire_all()
    assert db_session.scalar(select(fila.Job.ultimo_erro)) == "JobPreso"


def test_falha_na_fila_nao_derruba_o_laco_nem_vaza(abrir_sessao, tmp_path, caplog):
    def sessao_quebrada():
        raise RuntimeError("segredo-do-banco")

    caplog.set_level(logging.DEBUG, logger="knowledge_hub.worker")
    batimento = Batimento()
    worker = _worker(sessao_quebrada, batimento)
    worker.run_once()
    worker.run_once()
    assert batimento.toques == 2
    assert "RuntimeError" in caplog.text and "segredo" not in caplog.text
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1
