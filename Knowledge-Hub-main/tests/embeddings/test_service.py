import logging
from functools import partial

import pytest
from sqlalchemy import select, text

from knowledge_hub.core import fila
from knowledge_hub.modules.embeddings import service
from knowledge_hub.modules.embeddings.models import RelatoEmbedding
from knowledge_hub.modules.embeddings.ollama import (
    ModeloAusente,
    OllamaIndisponivel,
    OllamaRespostaInvalida,
    desempacotar,
)
from knowledge_hub.modules.relatos.service import EVENTO_TEXTO_ALTERADO
from tests.embeddings.conftest import SEGREDO, config_local, inserir_relato, norma

CONFIG = config_local()  # modelo bge-m3, dimensao 1024


@pytest.fixture
def rodar(db_session, abrir_sessao, gerador, monkeypatch):
    """Enfileira, pega e processa um job do relato; devolve (job, desfecho, linha do job depois)."""
    monkeypatch.setattr(fila, "_TRATADORES", {})
    fila.registrar_tratador(
        EVENTO_TEXTO_ALTERADO, partial(service.tratar_relato_texto_alterado, gerador=gerador, config=CONFIG)
    )

    def _rodar(relato_id, forcar=False):
        fila.enfileirar(db_session, EVENTO_TEXTO_ALTERADO, relato_id, {"forcar": True} if forcar else None)
        job = fila.pegar_proximo(db_session)
        desfecho = fila.processar(abrir_sessao, job)
        # O evento de vetor atualizado (fase 8) fica fora destes testes: so o job de texto interessa.
        db_session.execute(text("DELETE FROM jobs WHERE tipo = :t"), {"t": service.EVENTO_EMBEDDING_ATUALIZADO})
        db_session.expire_all()
        return job, desfecho, db_session.get(fila.Job, job.id)

    return _rodar


def _embedding(db, relato_id):
    db.expire_all()
    return db.get(RelatoEmbedding, relato_id)


def test_indexa_e_grava_vetor_normalizado(db_session, autor, rodar, gerador):
    rid = inserir_relato(db_session, autor.id, "Meu titulo", SEGREDO)
    _, desfecho, job = rodar(rid)
    assert desfecho.estado == "concluido"
    assert (job.estado, job.resultado) == ("concluido", "indexado")
    emb = _embedding(db_session, rid)
    assert emb.modelo == "bge-m3" and emb.dimensao == 1024
    assert len(emb.vetor) == 4096
    assert abs(norma(desempacotar(emb.vetor)) - 1) < 1e-5
    assert emb.truncado is False or emb.truncado == 0
    assert emb.tokens == 10
    assert gerador.chamadas == ["Meu titulo\n\n" + SEGREDO]
    assert emb.texto_hash == service.calcular_hash("bge-m3", "Meu titulo\n\n" + SEGREDO)


def test_segundo_processamento_sem_mudanca_nao_chama_o_gerador(db_session, autor, rodar, gerador):
    rid = inserir_relato(db_session, autor.id)
    rodar(rid)
    antes = _embedding(db_session, rid).gerado_em
    _, _, job = rodar(rid)
    assert (job.estado, job.resultado) == ("concluido", "sem_mudanca")
    assert len(gerador.chamadas) == 1
    assert _embedding(db_session, rid).gerado_em == antes


def test_forcar_chama_o_gerador_de_novo(db_session, autor, rodar, gerador):
    rid = inserir_relato(db_session, autor.id)
    rodar(rid)
    _, _, job = rodar(rid, forcar=True)
    assert job.resultado == "indexado"
    assert len(gerador.chamadas) == 2


def test_texto_mudado_gera_novo_vetor(db_session, autor, rodar, gerador):
    rid = inserir_relato(db_session, autor.id)
    rodar(rid)
    antigo = _embedding(db_session, rid).vetor
    db_session.execute(text("UPDATE relatos SET conteudo = 'outro conteudo' WHERE id = :i"), {"i": rid})
    _, _, job = rodar(rid)
    assert job.resultado == "indexado"
    assert _embedding(db_session, rid).vetor != antigo


def test_mudar_so_visibilidade_nao_muda_o_hash(db_session, autor, rodar, gerador):
    rid = inserir_relato(db_session, autor.id)
    rodar(rid)
    db_session.execute(text("UPDATE relatos SET visibilidade = 'publico' WHERE id = :i"), {"i": rid})
    _, _, job = rodar(rid)
    assert job.resultado == "sem_mudanca"


def test_embedding_de_outro_modelo_e_reindexado(db_session, autor, rodar, gerador):
    rid = inserir_relato(db_session, autor.id)
    rodar(rid)
    db_session.execute(text("UPDATE relato_embeddings SET modelo = 'outro'"))
    _, _, job = rodar(rid)
    assert job.resultado == "indexado"
    assert _embedding(db_session, rid).modelo == "bge-m3"


def test_relato_excluido_vira_alvo_inexistente(db_session, rodar, gerador):
    _, desfecho, job = rodar(999_999_001)
    assert desfecho.estado == "concluido"
    assert job.resultado == "alvo_inexistente"
    assert gerador.chamadas == []


def test_relato_excluido_durante_a_chamada(db_session, autor, rodar, gerador):
    rid = inserir_relato(db_session, autor.id)
    gerador.ao_gerar = lambda: db_session.execute(text("DELETE FROM relatos WHERE id = :i"), {"i": rid})
    _, _, job = rodar(rid)
    assert job.resultado == "alvo_inexistente"
    assert _embedding(db_session, rid) is None


def test_texto_alterado_durante_a_chamada_vira_substituido(db_session, autor, rodar, gerador):
    rid = inserir_relato(db_session, autor.id)
    gerador.ao_gerar = lambda: db_session.execute(
        text("UPDATE relatos SET conteudo = 'mudou no meio' WHERE id = :i"), {"i": rid}
    )
    _, _, job = rodar(rid)
    assert (job.estado, job.resultado) == ("concluido", "substituido")
    assert _embedding(db_session, rid) is None  # nada gravado


def test_truncado_vem_do_resultado(db_session, autor, rodar, gerador):
    gerador.truncado = True
    gerador.tokens = 8192
    rid = inserir_relato(db_session, autor.id)
    rodar(rid)
    emb = _embedding(db_session, rid)
    assert bool(emb.truncado) is True and emb.tokens == 8192


def test_ollama_indisponivel_nao_conta_tentativa(db_session, autor, rodar, gerador):
    gerador.erro = OllamaIndisponivel()
    rid = inserir_relato(db_session, autor.id)
    _, desfecho, job = rodar(rid)
    assert desfecho.indisponivel
    assert (job.estado, job.tentativas, job.ultimo_erro) == ("pendente", 0, "OllamaIndisponivel")
    assert _embedding(db_session, rid) is None


def test_modelo_ausente_nao_conta_tentativa(db_session, autor, rodar, gerador):
    gerador.erro = ModeloAusente("bge-m3")
    rid = inserir_relato(db_session, autor.id)
    _, desfecho, job = rodar(rid)
    assert desfecho.indisponivel and "ollama pull bge-m3" in desfecho.aviso
    assert (job.estado, job.tentativas, job.ultimo_erro) == ("pendente", 0, "ModeloAusente")


def test_resposta_invalida_conta_tentativa_com_codigo(db_session, autor, rodar, gerador):
    gerador.erro = OllamaRespostaInvalida("dimensao")
    rid = inserir_relato(db_session, autor.id)
    _, desfecho, job = rodar(rid)
    assert desfecho.estado == "repetir"
    assert (job.estado, job.tentativas, job.ultimo_erro) == ("pendente", 1, "OllamaRespostaInvalida: dimensao")


def _tudo_de_jobs(db) -> str:
    linhas = db.execute(text("SELECT * FROM jobs")).all()
    return repr(linhas)


def test_nenhum_texto_em_jobs_nem_em_logs_no_sucesso(db_session, autor, rodar, gerador, caplog):
    caplog.set_level(logging.DEBUG)
    rid = inserir_relato(db_session, autor.id, "Titulo ZXCVB-T", SEGREDO)
    rodar(rid)
    rodar(rid)  # sem_mudanca
    for proibido in (SEGREDO, "ZXCVB"):
        assert proibido not in caplog.text
        assert proibido not in _tudo_de_jobs(db_session)


def test_nenhum_texto_em_jobs_nem_em_logs_na_falha(db_session, autor, rodar, gerador, caplog):
    caplog.set_level(logging.DEBUG)
    gerador.erro = RuntimeError(SEGREDO)  # excecao inesperada com o texto na mensagem
    rid = inserir_relato(db_session, autor.id)
    _, _, job = rodar(rid)
    assert job.ultimo_erro == "RuntimeError"
    assert "ZXCVB" not in caplog.text
    assert "ZXCVB" not in _tudo_de_jobs(db_session)


def test_reindexar_sem_opcao_enfileira_so_quem_precisa(db_session, autor, rodar):
    a = inserir_relato(db_session, autor.id)
    b = inserir_relato(db_session, autor.id)
    c = inserir_relato(db_session, autor.id)
    rodar(a)
    db_session.execute(text("UPDATE relato_embeddings SET modelo = 'outro' WHERE relato_id = :i"), {"i": a})
    rodar(b)
    db_session.execute(text("DELETE FROM jobs"))
    examinados, enfileirados = service.reindexar(db_session, CONFIG)
    alvos = set(db_session.scalars(select(fila.Job.alvo_id)))
    assert alvos >= {a, c} and b not in alvos
    assert enfileirados == len(alvos)
    assert examinados >= 3


def test_situacao_so_tem_numeros(db_session, autor, rodar):
    a = inserir_relato(db_session, autor.id, "Titulo secreto", SEGREDO)
    inserir_relato(db_session, autor.id)
    rodar(a)
    s = service.situacao(db_session, CONFIG)
    assert s["modelo_atual"] == 1 and s["sem_embedding"] == s["relatos"] - 1
    assert "ZXCVB" not in repr(s) and "secreto" not in repr(s)
