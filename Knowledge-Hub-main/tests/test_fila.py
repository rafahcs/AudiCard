import logging
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text

from knowledge_hub.core import fila
from knowledge_hub.core.fila import Job

TIPO = "relato_texto_alterado"


def _job(db, alvo=1) -> Job:
    return db.scalars(select(Job).where(Job.alvo_id == alvo).order_by(Job.id.desc())).first()


def _jobs(db, alvo=1) -> list[Job]:
    return list(db.scalars(select(Job).where(Job.alvo_id == alvo).order_by(Job.id)))


def _recarregar(db, job_id) -> Job:
    db.expire_all()
    return db.get(Job, job_id)


def _tornar_executando(db, job_id):
    db.execute(
        text("UPDATE jobs SET estado = 'executando', iniciado_em = :t WHERE id = :i"),
        {"t": datetime.now(UTC).replace(tzinfo=None), "i": job_id},
    )


def test_enfileirar_duas_vezes_gera_um_pendente_com_o_menor_disponivel_em(db_session):
    fila.enfileirar(db_session, TIPO, 7)
    primeiro = _job(db_session, 7)
    # Empurra o primeiro para o futuro; o segundo enfileirar deve trazer de volta (LEAST).
    futuro = datetime.now(UTC).replace(tzinfo=None) + timedelta(hours=1)
    db_session.execute(text("UPDATE jobs SET disponivel_em = :d WHERE id = :i"), {"d": futuro, "i": primeiro.id})
    fila.enfileirar(db_session, TIPO, 7)
    jobs = _jobs(db_session, 7)
    assert len(jobs) == 1
    db_session.expire_all()
    assert jobs[0].disponivel_em < datetime.now(UTC) + timedelta(minutes=1)
    # E o inverso: o menor continua sendo o antigo.
    antes = jobs[0].disponivel_em
    fila.enfileirar(db_session, TIPO, 7)
    db_session.expire_all()
    assert _job(db_session, 7).disponivel_em <= antes


def test_enfileirar_tipos_e_alvos_diferentes_sao_jobs_distintos(db_session):
    fila.enfileirar(db_session, TIPO, 1)
    fila.enfileirar(db_session, TIPO, 2)
    fila.enfileirar(db_session, "outro_evento", 1)
    n = db_session.execute(text("SELECT COUNT(*) FROM jobs")).scalar_one()
    assert n == 3


def test_enfileirar_com_job_executando_cria_novo_pendente(db_session):
    fila.enfileirar(db_session, TIPO, 3)
    job = fila.pegar_proximo(db_session)
    assert job is not None and job.alvo_id == 3
    fila.enfileirar(db_session, TIPO, 3)
    estados = sorted(j.estado for j in _jobs(db_session, 3))
    assert estados == ["executando", "pendente"]


def test_enfileirar_forcar_e_gravado_e_preservado_na_segunda_chamada(db_session):
    fila.enfileirar(db_session, TIPO, 4)
    assert _job(db_session, 4).parametros is None
    fila.enfileirar(db_session, TIPO, 4, {"forcar": True})
    db_session.expire_all()
    assert _job(db_session, 4).parametros == {"forcar": True}
    fila.enfileirar(db_session, TIPO, 4)  # sem parametros: nao apaga o forcar
    db_session.expire_all()
    assert _job(db_session, 4).parametros == {"forcar": True}
    assert len(_jobs(db_session, 4)) == 1


def test_pegar_proximo_respeita_disponivel_em_e_ordem(db_session):
    fila.enfileirar(db_session, TIPO, 10)
    fila.enfileirar(db_session, TIPO, 11)
    fila.enfileirar(db_session, TIPO, 12)
    futuro = datetime.now(UTC).replace(tzinfo=None) + timedelta(hours=1)
    db_session.execute(text("UPDATE jobs SET disponivel_em = :d WHERE alvo_id = 10"), {"d": futuro})
    a = fila.pegar_proximo(db_session)
    b = fila.pegar_proximo(db_session)
    c = fila.pegar_proximo(db_session)
    assert (a.alvo_id, b.alvo_id, c) == (11, 12, None)
    assert _recarregar(db_session, a.id).estado == "executando"
    assert _recarregar(db_session, a.id).iniciado_em is not None


def test_skip_locked_duas_sessoes_pegam_jobs_diferentes(jobs_commitados):
    prep = jobs_commitados()
    fila.enfileirar(prep, TIPO, 21)
    fila.enfileirar(prep, TIPO, 22)
    prep.commit()
    s1, s2, s3 = jobs_commitados(), jobs_commitados(), jobs_commitados()
    j1 = fila.pegar_proximo(s1)  # transacao de s1 segue aberta (linha travada)
    j2 = fila.pegar_proximo(s2)
    j3 = fila.pegar_proximo(s3)
    assert j1 is not None and j2 is not None
    assert j1.id != j2.id
    assert {j1.alvo_id, j2.alvo_id} == {21, 22}
    assert j3 is None


def test_novas_tentativas_com_intervalos_e_falha_na_quinta(db_session):
    fila.enfileirar(db_session, TIPO, 30)
    esperados = [timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=30), timedelta(hours=2)]
    for i, espera in enumerate(esperados, start=1):
        job = fila.pegar_proximo(db_session, datetime.now(UTC) + timedelta(days=1))
        assert job is not None
        antes = datetime.now(UTC)
        assert fila.registrar_falha(db_session, job.id, "OllamaRespostaInvalida: dimensao") == "pendente"
        atual = _recarregar(db_session, job.id)
        assert atual.estado == "pendente"
        assert atual.tentativas == i
        assert atual.ultimo_erro == "OllamaRespostaInvalida: dimensao"
        assert atual.iniciado_em is None
        assert espera - timedelta(seconds=5) <= atual.disponivel_em - antes <= espera + timedelta(seconds=5)
    job = fila.pegar_proximo(db_session, datetime.now(UTC) + timedelta(days=1))
    assert fila.registrar_falha(db_session, job.id, "ValueError") == "falhou"
    final = _recarregar(db_session, job.id)
    assert (final.estado, final.tentativas, final.ultimo_erro) == ("falhou", 5, "ValueError")


def test_devolver_nao_conta_tentativa(db_session):
    fila.enfileirar(db_session, TIPO, 31)
    job = fila.pegar_proximo(db_session)
    assert fila.devolver(db_session, job.id, timedelta(seconds=5), "OllamaIndisponivel") is True
    atual = _recarregar(db_session, job.id)
    assert (atual.estado, atual.tentativas, atual.ultimo_erro) == ("pendente", 0, "OllamaIndisponivel")


def test_devolver_com_outro_pendente_vira_substituido(db_session):
    fila.enfileirar(db_session, TIPO, 32)
    job = fila.pegar_proximo(db_session)
    fila.enfileirar(db_session, TIPO, 32)  # relato editado durante a execucao
    assert fila.devolver(db_session, job.id, timedelta(seconds=5)) is False
    atual = _recarregar(db_session, job.id)
    assert (atual.estado, atual.resultado) == ("concluido", "substituido")
    assert sorted(j.estado for j in _jobs(db_session, 32)) == ["concluido", "pendente"]


def test_registrar_falha_com_outro_pendente_vira_substituido(db_session):
    fila.enfileirar(db_session, TIPO, 33)
    job = fila.pegar_proximo(db_session)
    fila.enfileirar(db_session, TIPO, 33)
    assert fila.registrar_falha(db_session, job.id, "ValueError") == "concluido"
    atual = _recarregar(db_session, job.id)
    assert (atual.estado, atual.resultado) == ("concluido", "substituido")


def test_recuperacao_de_job_preso(db_session):
    fila.enfileirar(db_session, TIPO, 40)
    fila.enfileirar(db_session, TIPO, 41)
    preso = fila.pegar_proximo(db_session)
    recente = fila.pegar_proximo(db_session)
    velho = datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=700)
    db_session.execute(text("UPDATE jobs SET iniciado_em = :t WHERE id = :i"), {"t": velho, "i": preso.id})
    assert fila.recuperar_presos(db_session, lease=600) == 1
    a = _recarregar(db_session, preso.id)
    assert (a.estado, a.tentativas, a.ultimo_erro) == ("pendente", 1, "JobPreso")
    assert _recarregar(db_session, recente.id).estado == "executando"
    assert fila.recuperar_presos(db_session, lease=600) == 0


def test_limpeza_de_concluidos_antigos(db_session):
    for alvo in (50, 51, 52, 53):
        fila.enfileirar(db_session, TIPO, alvo)
    jobs = {alvo: _job(db_session, alvo) for alvo in (50, 51, 52, 53)}
    fila.concluir(db_session, jobs[50].id, "indexado")  # antigo
    fila.concluir(db_session, jobs[51].id, "indexado")  # recente
    fila.falhar(db_session, jobs[52].id, "ValueError")  # antigo, mas falhou
    antigo = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=8)
    db_session.execute(
        text("UPDATE jobs SET atualizado_em = :t WHERE alvo_id IN (50, 52, 53)"), {"t": antigo}
    )
    assert fila.limpar_concluidos(db_session) == 1
    restantes = {j.alvo_id for j in db_session.scalars(select(Job).where(Job.alvo_id.between(50, 53)))}
    assert restantes == {51, 52, 53}  # 53 segue pendente


def test_limpeza_respeita_o_tamanho_do_lote(db_session):
    for alvo in range(60, 65):
        fila.enfileirar(db_session, TIPO, alvo)
    db_session.execute(
        text("UPDATE jobs SET estado = 'concluido', atualizado_em = :t WHERE alvo_id BETWEEN 60 AND 64"),
        {"t": datetime.now(UTC).replace(tzinfo=None) - timedelta(days=9)},
    )
    assert fila.limpar_concluidos(db_session, lote=3) == 3
    assert fila.limpar_concluidos(db_session, lote=3) == 2
    assert fila.limpar_concluidos(db_session, lote=3) == 0


def test_tipo_sem_tratador_falha_com_tipo_desconhecido(db_session, abrir_sessao):
    fila.enfileirar(db_session, "tipo_que_ninguem_trata", 70)
    job = fila.pegar_proximo(db_session)
    desfecho = fila.processar(abrir_sessao, job)
    assert desfecho.estado == "falhou"
    atual = _recarregar(db_session, job.id)
    assert (atual.estado, atual.ultimo_erro, atual.tentativas) == ("falhou", "TipoDesconhecido", 0)


@pytest.fixture
def tratadores_limpos(monkeypatch):
    monkeypatch.setattr(fila, "_TRATADORES", {})


def test_processar_tratador_que_conclui(db_session, abrir_sessao, tratadores_limpos):
    def tratador(abrir, job):
        db = abrir()
        fila.concluir(db, job.id, "indexado")
        db.commit()

    fila.registrar_tratador("t_ok", tratador)
    fila.enfileirar(db_session, "t_ok", 80)
    job = fila.pegar_proximo(db_session)
    assert fila.processar(abrir_sessao, job).estado == "concluido"
    assert _recarregar(db_session, job.id).resultado == "indexado"


def test_processar_excecao_inesperada_conta_tentativa_e_guarda_so_a_classe(
    db_session, abrir_sessao, tratadores_limpos
):
    def tratador(abrir, job):
        raise ValueError("texto secreto do relato")

    fila.registrar_tratador("t_erro", tratador)
    fila.enfileirar(db_session, "t_erro", 81)
    job = fila.pegar_proximo(db_session)
    desfecho = fila.processar(abrir_sessao, job)
    assert desfecho.estado == "repetir"
    atual = _recarregar(db_session, job.id)
    assert (atual.estado, atual.tentativas, atual.ultimo_erro) == ("pendente", 1, "ValueError")


def test_processar_servico_indisponivel_nao_conta_tentativa(db_session, abrir_sessao, tratadores_limpos):
    def tratador(abrir, job):
        raise fila.ServicoIndisponivel("OllamaIndisponivel", "aviso")

    fila.registrar_tratador("t_fora", tratador)
    fila.enfileirar(db_session, "t_fora", 82)
    job = fila.pegar_proximo(db_session)
    desfecho = fila.processar(abrir_sessao, job, timedelta(seconds=10))
    assert desfecho.indisponivel and desfecho.aviso == "aviso"
    atual = _recarregar(db_session, job.id)
    assert (atual.estado, atual.tentativas) == ("pendente", 0)
    assert atual.disponivel_em > datetime.now(UTC) + timedelta(seconds=5)


def test_processar_tratador_que_nao_conclui_nao_deixa_job_preso(db_session, abrir_sessao, tratadores_limpos):
    fila.registrar_tratador("t_esquece", lambda abrir, job: None)
    fila.enfileirar(db_session, "t_esquece", 83)
    job = fila.pegar_proximo(db_session)
    assert fila.processar(abrir_sessao, job).estado == "falhou"
    assert _recarregar(db_session, job.id).ultimo_erro == "TratadorNaoConcluiu"


def test_descrever_erro_usa_so_classe_e_codigo():
    class Estranho(Exception):
        codigo = "dimensao"

    assert fila.descrever_erro(Estranho("segredo")) == "Estranho: dimensao"
    assert fila.descrever_erro(ValueError("segredo")) == "ValueError"


def test_reprocessar_falhas_e_contagens(db_session):
    fila.enfileirar(db_session, TIPO, 90)
    fila.enfileirar(db_session, TIPO, 91)
    a = fila.pegar_proximo(db_session)
    fila.falhar(db_session, a.id, "ValueError")
    db_session.execute(text("UPDATE jobs SET tentativas = 5 WHERE id = :i"), {"i": a.id})
    contagem = fila.contar_por_estado(db_session)
    assert contagem["falhou"] == 1 and contagem["pendente"] == 1
    assert fila.falhas_recentes(db_session, TIPO) == [(a.id, 90, "ValueError")]
    assert fila.reprocessar_falhas(db_session) == 1
    atual = _recarregar(db_session, a.id)
    assert (atual.estado, atual.tentativas, atual.ultimo_erro) == ("pendente", 0, None)


def test_tabela_nao_tem_coluna_de_texto_alem_do_erro():
    nomes = {c.name for c in Job.__table__.columns}
    assert nomes == {
        "id", "tipo", "alvo_id", "parametros", "estado", "resultado", "tentativas", "disponivel_em",
        "iniciado_em", "ultimo_erro", "criado_em", "atualizado_em", "pendente_unico",
    }


def test_logger_da_fila_existe():
    assert logging.getLogger("knowledge_hub.fila").name == "knowledge_hub.fila"
