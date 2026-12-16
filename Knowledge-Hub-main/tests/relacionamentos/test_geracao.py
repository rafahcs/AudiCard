"""Fase 8.2: geracao de sugestoes pelo tratador, comando de linha e gatilho do vetor."""

import logging
import math
from functools import partial

import pytest
from sqlalchemy import func, select, text

from knowledge_hub.core import fila
from knowledge_hub.modules.embeddings import service as embeddings
from knowledge_hub.modules.embeddings.ollama import empacotar, normalizar
from knowledge_hub.modules.relacionamentos import cli, service
from knowledge_hub.modules.relacionamentos.config import RelacionamentosSettings
from knowledge_hub.modules.relacionamentos.models import Relacionamento, SugestaoRelacionamento
from knowledge_hub.modules.relatos import service as relatos
from knowledge_hub.modules.relatos.schemas import RelatoAlterarIn
from tests.embeddings.conftest import SEGREDO, GeradorFalso, config_local

EV = embeddings.EVENTO_EMBEDDING_ATUALIZADO
EV_VIS = relatos.EVENTO_VISIBILIDADE_ALTERADA


def vec(cos: float) -> list[float]:
    """Vetor com cosseno `cos` em relacao a [1, 0, 0, 0]."""
    return [cos, math.sqrt(1 - cos * cos), 0.0, 0.0]


def config(minima: float = 0.62, por_relato: int = 5) -> RelacionamentosSettings:
    return RelacionamentosSettings(sugestoes_similaridade_minima=minima, sugestoes_por_relato=por_relato)


@pytest.fixture
def rodar(db_session, abrir_sessao, monkeypatch):
    """Enfileira o evento para o relato, pega o job e o processa com o tratador de sugestoes."""

    def _rodar(relato_id: int, cfg: RelacionamentosSettings | None = None, evento: str = EV):
        monkeypatch.setattr(fila, "_TRATADORES", {})
        fila.registrar_tratador(
            evento, partial(service.tratar_gerar_sugestoes, config=cfg or config(), modelo="bge-m3")
        )
        db_session.execute(text("DELETE FROM jobs"))
        fila.enfileirar(db_session, evento, relato_id)
        job = fila.pegar_proximo(db_session)
        desfecho = fila.processar(abrir_sessao, job)
        assert desfecho.estado == "concluido", desfecho
        db_session.expire_all()
        return desfecho, db_session.get(fila.Job, job.id)

    return _rodar


def _sugestoes(db):
    db.expire_all()
    return {
        (s.relato_menor_id, s.relato_maior_id): s
        for s in db.scalars(select(SugestaoRelacionamento).order_by(SugestaoRelacionamento.id))
    }


def _par(a, b):
    return (min(a, b), max(a, b))


# --- geracao basica ---------------------------------------------------------------------------------------


def test_gera_pares_acima_do_corte_em_ordem_canonica(db_session, ana, beto, caio, novo_relato, gravar_vetor, rodar):
    x = novo_relato(ana, "publico")
    y = novo_relato(beto, "publico")
    z = novo_relato(caio, "publico")
    longe = novo_relato(caio, "publico")
    gravar_vetor(x, vec(1.0))
    gravar_vetor(y, vec(0.8))
    gravar_vetor(z, vec(0.7))
    gravar_vetor(longe, vec(0.3))
    desfecho, job = rodar(x)
    assert desfecho.estado == "concluido" and job.estado == "concluido"
    pares = _sugestoes(db_session)
    assert set(pares) == {_par(x, y), _par(x, z)}
    for (menor, maior), s in pares.items():
        assert menor < maior and s.estado == "pendente" and s.modelo == "bge-m3"
        assert s.decidida_por is None and s.decidida_em is None
    assert abs(pares[_par(x, y)].similaridade - 0.8) < 1e-4
    assert job.resultado == "+2 ~0 -0"


def test_respeita_o_limite_por_relato(db_session, ana, beto, caio, novo_relato, gravar_vetor, rodar):
    x = novo_relato(ana, "publico")
    alvos = [novo_relato(beto, "publico"), novo_relato(caio, "publico"), novo_relato(beto, "publico")]
    gravar_vetor(x, vec(1.0))
    for cos, r in zip((0.9, 0.8, 0.7), alvos):
        gravar_vetor(r, vec(cos))
    rodar(x, config(por_relato=2))
    assert set(_sugestoes(db_session)) == {_par(x, alvos[0]), _par(x, alvos[1])}


def test_nao_cria_relacionamento(db_session, ana, beto, novo_relato, gravar_vetor, rodar):
    x, y = novo_relato(ana, "publico"), novo_relato(beto, "publico")
    gravar_vetor(x, vec(1.0))
    gravar_vetor(y, vec(0.9))
    antes = db_session.scalar(select(func.count()).select_from(Relacionamento))
    rodar(x)
    assert len(_sugestoes(db_session)) == 1
    assert db_session.scalar(select(func.count()).select_from(Relacionamento)) == antes


def test_mesmo_autor_nao_gera_sugestao(db_session, ana, novo_relato, gravar_vetor, rodar):
    x, y = novo_relato(ana, "publico"), novo_relato(ana, "publico")
    gravar_vetor(x, vec(1.0))
    gravar_vetor(y, vec(1.0))
    rodar(x)
    assert _sugestoes(db_session) == {}


def test_sem_vetor_e_alvo_inexistente(db_session, ana, novo_relato, rodar):
    x = novo_relato(ana, "publico")
    _, job = rodar(x)
    assert (job.estado, job.resultado) == ("concluido", "sem_vetor")
    _, job = rodar(999_999_999)
    assert (job.estado, job.resultado) == ("concluido", "alvo_inexistente")


def test_evento_de_visibilidade_usa_o_mesmo_tratador(db_session, ana, beto, novo_relato, gravar_vetor, rodar):
    x, y = novo_relato(ana, "publico"), novo_relato(beto, "publico")
    gravar_vetor(x, vec(1.0))
    gravar_vetor(y, vec(0.9))
    _, job = rodar(x, evento=EV_VIS)
    assert job.estado == "concluido" and len(_sugestoes(db_session)) == 1


# --- decididas nao mudam; reprocessamento -----------------------------------------------------------------


@pytest.mark.parametrize("estado", ["rejeitada", "confirmada"])
def test_decidida_nao_volta_nem_muda_mesmo_com_vetor_alterado(
    db_session, ana, beto, novo_relato, gravar_vetor, rodar, estado
):
    x, y = novo_relato(ana, "publico"), novo_relato(beto, "publico")
    gravar_vetor(x, vec(1.0))
    gravar_vetor(y, vec(0.9))
    rodar(x)
    s = _sugestoes(db_session)[_par(x, y)]
    s.estado = estado
    s.decidida_por = ana.id
    db_session.flush()
    similaridade, atualizada = s.similaridade, s.atualizada_em
    # o vetor de Y muda para longe do corte e depois volta: a linha decidida nao e tocada
    db_session.execute(text("DELETE FROM relato_embeddings WHERE relato_id = :i"), {"i": y})
    gravar_vetor(y, vec(0.1))
    rodar(x)
    db_session.execute(text("DELETE FROM relato_embeddings WHERE relato_id = :i"), {"i": y})
    gravar_vetor(y, vec(0.95))
    rodar(x)
    rodar(y)
    pares = _sugestoes(db_session)
    assert list(pares) == [_par(x, y)]
    s = pares[_par(x, y)]
    assert s.estado == estado and s.similaridade == similaridade and s.atualizada_em == atualizada


def test_dois_jobs_em_sequencia_nao_duplicam(db_session, ana, beto, novo_relato, gravar_vetor, rodar):
    x, y = novo_relato(ana, "publico"), novo_relato(beto, "publico")
    gravar_vetor(x, vec(1.0))
    gravar_vetor(y, vec(0.9))
    primeiro = rodar(x)[1].resultado
    segundo = rodar(y)[1].resultado  # o mesmo par visto do outro lado
    assert len(_sugestoes(db_session)) == 1
    assert primeiro == "+1 ~0 -0" and segundo == "+0 ~1 -0"


def test_pendente_e_atualizada_com_o_novo_cosseno(db_session, ana, beto, novo_relato, gravar_vetor, rodar):
    x, y = novo_relato(ana, "publico"), novo_relato(beto, "publico")
    gravar_vetor(x, vec(1.0))
    gravar_vetor(y, vec(0.9))
    rodar(x)
    db_session.execute(text("DELETE FROM relato_embeddings WHERE relato_id = :i"), {"i": y})
    gravar_vetor(y, vec(0.7))
    rodar(x)
    s = _sugestoes(db_session)[_par(x, y)]
    assert s.estado == "pendente" and abs(s.similaridade - 0.7) < 1e-4


def test_pendente_abaixo_do_corte_e_apagada(db_session, ana, beto, novo_relato, gravar_vetor, rodar):
    x, y = novo_relato(ana, "publico"), novo_relato(beto, "publico")
    gravar_vetor(x, vec(1.0))
    gravar_vetor(y, vec(0.9))
    rodar(x)
    db_session.execute(text("DELETE FROM relato_embeddings WHERE relato_id = :i"), {"i": y})
    gravar_vetor(y, vec(0.2))
    _, job = rodar(x)
    assert _sugestoes(db_session) == {} and job.resultado == "+0 ~0 -1"


def test_pendente_que_deixou_de_ser_candidata_e_apagada(db_session, ana, beto, novo_relato, gravar_vetor, rodar):
    x, y = novo_relato(ana, "publico"), novo_relato(beto, "publico")
    gravar_vetor(x, vec(1.0))
    gravar_vetor(y, vec(0.9))
    rodar(x)
    relatos.alterar(db_session, ana.id, x, RelatoAlterarIn(visibilidade="privado"))
    relatos.alterar(db_session, beto.id, y, RelatoAlterarIn(visibilidade="privado"))
    rodar(x, evento=EV_VIS)
    assert _sugestoes(db_session) == {}


def test_limite_nao_apaga_pendente_vinda_do_outro_relato(db_session, ana, beto, caio, novo_relato, gravar_vetor, rodar):
    x = novo_relato(ana, "publico")
    a, b = novo_relato(beto, "publico"), novo_relato(caio, "publico")
    gravar_vetor(x, vec(1.0))
    gravar_vetor(a, vec(0.7))
    v = vec(0.9)
    gravar_vetor(b, [v[0], -v[1], 0.0, 0.0])  # longe de `a`: o unico par possivel de b e com x
    rodar(a)  # gera (a, x) a partir de a
    rodar(x, config(por_relato=1))  # x so cria 1 nova (b), mas (a, x) segue pendente e acima do corte
    assert set(_sugestoes(db_session)) == {_par(a, x), _par(b, x)}


# --- vazamento ----------------------------------------------------------------------------------------------


def test_nao_carrega_vetor_nao_autorizado(db_session, ana, beto, novo_relato, gravar_vetor, rodar, monkeypatch):
    privado_a = novo_relato(ana, "privado")
    privado_b = novo_relato(beto, "privado")
    publico_a = novo_relato(ana, "publico")
    gravar_vetor(privado_a, [1.0, 0.0, 0.0, 0.0])
    gravar_vetor(privado_b, [1.0, 0.0, 0.0, 0.0])  # identico ao privado de A
    gravar_vetor(publico_a, [0.0, 1.0, 0.0, 0.0])
    lidos: list[bytes] = []
    original = embeddings._ler_vetor

    def espiao(dados: bytes):
        lidos.append(bytes(dados))
        return original(dados)

    monkeypatch.setattr(embeddings, "_ler_vetor", espiao)
    rodar(privado_b)
    assert lidos == [empacotar(normalizar([0.0, 1.0, 0.0, 0.0]))]  # so o publico de A foi lido
    assert empacotar(normalizar([1.0, 0.0, 0.0, 0.0])) not in lidos
    assert _sugestoes(db_session) == {}  # privado x privado: nenhuma sugestao


# --- gatilho no tratador de embeddings ----------------------------------------------------------------------


def _jobs_do_evento(db, relato_id):
    return list(db.scalars(select(fila.Job).where(fila.Job.tipo == EV, fila.Job.alvo_id == relato_id)))


def test_embeddings_enfileira_evento_so_no_resultado_indexado(db_session, abrir_sessao, ana, novo_relato, monkeypatch):
    gerador = GeradorFalso()
    monkeypatch.setattr(fila, "_TRATADORES", {})
    fila.registrar_tratador(
        relatos.EVENTO_TEXTO_ALTERADO,
        partial(embeddings.tratar_relato_texto_alterado, gerador=gerador, config=config_local()),
    )
    x = novo_relato(ana, "publico")

    def _processar():
        job = fila.pegar_proximo(db_session)
        fila.processar(abrir_sessao, job)
        db_session.expire_all()
        return db_session.get(fila.Job, job.id)

    job = _processar()
    assert job.resultado == "indexado" and len(_jobs_do_evento(db_session, x)) == 1
    db_session.execute(text("DELETE FROM jobs WHERE tipo = :t"), {"t": EV})
    fila.enfileirar(db_session, relatos.EVENTO_TEXTO_ALTERADO, x)
    assert _processar().resultado == "sem_mudanca"
    assert _jobs_do_evento(db_session, x) == []
    db_session.execute(text("DELETE FROM jobs"))
    fila.enfileirar(db_session, relatos.EVENTO_TEXTO_ALTERADO, 999_999_999)
    assert _processar().resultado == "alvo_inexistente"
    assert _jobs_do_evento(db_session, 999_999_999) == []


# --- logs, jobs e resultado sem texto -----------------------------------------------------------------------


def test_nenhum_texto_de_relato_em_logs_jobs_ou_resultado(
    db_session, ana, beto, novo_relato, gravar_vetor, rodar, caplog
):
    caplog.set_level(logging.DEBUG)
    x = relatos.criar(
        db_session, ana.id, __import__("knowledge_hub.modules.relatos.schemas", fromlist=["x"]).RelatoCriarIn(
            titulo="Titulo reservado QWERTY", conteudo=SEGREDO, visibilidade="publico"
        )
    ).id
    y = novo_relato(beto, "publico")
    gravar_vetor(x, vec(1.0))
    gravar_vetor(y, vec(0.9))
    _, job = rodar(x)
    jobs = [tuple(r) for r in db_session.execute(text("SELECT * FROM jobs"))]
    visivel = repr(jobs) + caplog.text + str(job.resultado)
    assert "ZXCVB" not in visivel and "QWERTY" not in visivel and "reservado" not in visivel
    assert "sugestoes_geradas" in caplog.text


# --- comando de linha ----------------------------------------------------------------------------------------


def _cli(db_session, *args):
    return cli.main(list(args), abrir_sessao=lambda: _Emprestada(db_session))


class _Emprestada:
    def __init__(self, s):
        self._s = s

    def close(self):
        return None

    def __getattr__(self, nome):
        return getattr(self._s, nome)


def test_cli_situacao_so_numeros(db_session, capsys, ana, beto, novo_relato, gravar_vetor, rodar):
    x, y = novo_relato(ana, "publico"), novo_relato(beto, "publico")
    gravar_vetor(x, vec(1.0))
    gravar_vetor(y, vec(0.9))
    rodar(x)
    assert _cli(db_session, "situacao") == 0
    saida = capsys.readouterr().out
    assert "pendente: 1" in saida and "Relacionamentos: 0" in saida and "confirmada: 0" in saida
    assert "ZXCVB" not in saida


def test_cli_gerar_todos_dry_run_nao_enfileira(db_session, capsys, ana, beto, novo_relato, gravar_vetor, limpar_jobs):
    x, y = novo_relato(ana, "publico"), novo_relato(beto, "publico")
    sem_vetor = novo_relato(beto, "publico")
    gravar_vetor(x, vec(1.0))
    gravar_vetor(y, vec(0.9))
    db_session.execute(text("DELETE FROM jobs"))
    assert _cli(db_session, "gerar", "--todos", "--dry-run") == 0
    saida = capsys.readouterr().out
    assert "SIMULACAO" in saida and "Enfileiraria: " in saida
    assert db_session.scalar(select(func.count()).select_from(fila.Job)) == 0
    assert sem_vetor not in {j for j in db_session.scalars(select(fila.Job.alvo_id))}


def test_cli_gerar_todos_enfileira_so_quem_tem_vetor(db_session, capsys, ana, beto, novo_relato, gravar_vetor, limpar_jobs):
    x, y = novo_relato(ana, "publico"), novo_relato(beto, "publico")
    sem_vetor = novo_relato(beto, "publico")
    gravar_vetor(x, vec(1.0))
    gravar_vetor(y, vec(0.9))
    db_session.execute(text("DELETE FROM jobs"))
    assert _cli(db_session, "gerar", "--todos") == 0
    alvos = set(db_session.scalars(select(fila.Job.alvo_id).where(fila.Job.tipo == EV)))
    assert {x, y} <= alvos and sem_vetor not in alvos


def test_cli_gerar_exige_todos(db_session):
    with pytest.raises(SystemExit) as e:
        _cli(db_session, "gerar")
    assert e.value.code == 2
