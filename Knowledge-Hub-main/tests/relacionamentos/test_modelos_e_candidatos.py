"""Fase 8.1: tabelas, politica com coluna em `usuario_id`, candidatos e gatilho de visibilidade."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from knowledge_hub.core import acesso
from knowledge_hub.core.fila import Job
from knowledge_hub.modules.colecoes import service as colecoes
from knowledge_hub.modules.colecoes.schemas import ColecaoCriarIn
from knowledge_hub.modules.relacionamentos.models import Relacionamento, SugestaoRelacionamento
from knowledge_hub.modules.relatos import service as relatos
from knowledge_hub.modules.relatos.models import Relato
from knowledge_hub.modules.relatos.schemas import RelatoAlterarIn
from knowledge_hub.modules.relatos.service import EVENTO_VISIBILIDADE_ALTERADA


def _sugestao(db, menor, maior, estado="pendente"):
    s = SugestaoRelacionamento(
        relato_menor_id=menor, relato_maior_id=maior, similaridade=0.7, modelo="bge-m3", estado=estado
    )
    db.add(s)
    db.flush()
    return s


# --- tabelas -----------------------------------------------------------------------------------------


def test_sugestao_exige_ordem_canonica(db_session, ana, beto, novo_relato):
    a, b = novo_relato(ana), novo_relato(beto)
    with pytest.raises(DBAPIError):
        with db_session.begin_nested():
            _sugestao(db_session, max(a, b), min(a, b))
    with pytest.raises(DBAPIError):
        with db_session.begin_nested():
            _sugestao(db_session, a, a)


def test_sugestao_rejeita_estado_invalido(db_session, ana, beto, novo_relato):
    a, b = sorted((novo_relato(ana), novo_relato(beto)))
    with pytest.raises(DBAPIError):
        with db_session.begin_nested():
            _sugestao(db_session, a, b, estado="talvez")


def test_sugestao_unica_por_par(db_session, ana, beto, novo_relato):
    a, b = sorted((novo_relato(ana), novo_relato(beto)))
    _sugestao(db_session, a, b)
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            _sugestao(db_session, a, b)


def test_relacionamento_checks_e_unique(db_session, ana, beto, novo_relato):
    a, b = sorted((novo_relato(ana), novo_relato(beto)))

    def _rel(menor, maior, origem="sugestao"):
        db_session.add(Relacionamento(relato_menor_id=menor, relato_maior_id=maior, origem=origem))
        db_session.flush()

    with pytest.raises(DBAPIError):
        with db_session.begin_nested():
            _rel(b, a)
    with pytest.raises(DBAPIError):
        with db_session.begin_nested():
            _rel(a, b, origem="manual")
    _rel(a, b)
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            _rel(a, b)


def test_excluir_relato_apaga_sugestoes_e_relacionamentos(db_session, ana, beto, novo_relato):
    a, b = sorted((novo_relato(ana), novo_relato(beto)))
    s = _sugestao(db_session, a, b, "confirmada")
    db_session.add(Relacionamento(relato_menor_id=a, relato_maior_id=b, origem="sugestao", sugestao_id=s.id))
    db_session.flush()
    relatos.excluir(db_session, ana.id if db_session.get(Relato, a).autor_id == ana.id else beto.id, a)
    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(SugestaoRelacionamento)) == 0
    assert db_session.scalar(select(func.count()).select_from(Relacionamento)) == 0


def test_excluir_sugestao_mantem_relacionamento_com_sugestao_nula(db_session, ana, beto, novo_relato):
    a, b = sorted((novo_relato(ana), novo_relato(beto)))
    s = _sugestao(db_session, a, b, "confirmada")
    db_session.add(Relacionamento(relato_menor_id=a, relato_maior_id=b, origem="sugestao", sugestao_id=s.id))
    db_session.flush()
    db_session.execute(text("DELETE FROM sugestoes_relacionamento"))
    db_session.expire_all()
    assert db_session.scalar(select(Relacionamento.sugestao_id)) is None


def test_tabelas_motor_collation_e_regras(engine):
    with engine.connect() as conn:
        for tabela in ("sugestoes_relacionamento", "relacionamentos"):
            row = conn.execute(
                text(
                    "SELECT ENGINE, TABLE_COLLATION FROM information_schema.TABLES "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :t"
                ),
                {"t": tabela},
            ).one()
            assert row[0] == "InnoDB" and row[1] == "utf8mb4_0900_ai_ci"
        regras = {
            r[0]: r[1]
            for r in conn.execute(
                text(
                    "SELECT CONSTRAINT_NAME, DELETE_RULE FROM information_schema.REFERENTIAL_CONSTRAINTS "
                    "WHERE CONSTRAINT_SCHEMA = DATABASE() "
                    "AND TABLE_NAME IN ('sugestoes_relacionamento', 'relacionamentos')"
                )
            )
        }
    assert regras["fk_sugestoes_relacionamento_relato_menor_id_relatos"] == "CASCADE"
    assert regras["fk_sugestoes_relacionamento_relato_maior_id_relatos"] == "CASCADE"
    assert regras["fk_sugestoes_relacionamento_decidida_por_usuarios"] == "SET NULL"
    assert regras["fk_relacionamentos_relato_menor_id_relatos"] == "CASCADE"
    assert regras["fk_relacionamentos_sugestao_id_sugestoes_relacionamento"] == "SET NULL"
    assert regras["fk_relacionamentos_criado_por_usuarios"] == "SET NULL"


# --- politica com coluna em usuario_id ----------------------------------------------------------------


def _ids_visiveis_por_int(db, usuario_id):
    cond = acesso.condicao_relato_visivel(
        usuario_id, relato_id_col=Relato.id, autor_col=Relato.autor_id, visibilidade_col=Relato.visibilidade
    )
    return set(db.scalars(select(Relato.id).where(cond)))


def _ids_visiveis_por_coluna(db, usuario_id):
    """Mesma pergunta, com o usuario vindo de uma coluna: `Relato` visto por `u.id`."""
    from sqlalchemy.orm import aliased

    from knowledge_hub.modules.identidade.models import Usuario

    u = aliased(Usuario)
    cond = acesso.condicao_relato_visivel(
        u.id, relato_id_col=Relato.id, autor_col=Relato.autor_id, visibilidade_col=Relato.visibilidade
    )
    stmt = select(Relato.id).select_from(Relato).join(u, u.id == usuario_id).where(cond)
    return set(db.scalars(stmt))


def test_condicao_com_coluna_igual_a_condicao_com_inteiro(
    db_session, registro_colecoes, ana, beto, caio, novo_relato
):
    privado_a = novo_relato(ana, "privado")
    publico_a = novo_relato(ana, "publico")
    colecao_a = novo_relato(ana, "colecao")
    colecao_a_solto = novo_relato(ana, "colecao")  # sem colecao coletiva: so a autora ve
    privado_b = novo_relato(beto, "privado")
    c = colecoes.criar(db_session, ana.id, ColecaoCriarIn(nome="Equipe", tipo="coletiva"))
    colecoes.adicionar_membro(db_session, ana.id, c.id, beto.email)
    colecoes.adicionar_relato(db_session, ana.id, c.id, colecao_a)
    for u in (ana, beto, caio):
        com_int = _ids_visiveis_por_int(db_session, u.id)
        assert com_int == _ids_visiveis_por_coluna(db_session, u.id)
    assert colecao_a in _ids_visiveis_por_coluna(db_session, beto.id)
    assert colecao_a not in _ids_visiveis_por_coluna(db_session, caio.id)
    assert colecao_a_solto not in _ids_visiveis_por_coluna(db_session, beto.id)
    assert privado_a not in _ids_visiveis_por_coluna(db_session, beto.id)
    assert publico_a in _ids_visiveis_por_coluna(db_session, caio.id)
    assert privado_b in _ids_visiveis_por_coluna(db_session, beto.id)


# --- candidatos_para_sugestao ----------------------------------------------------------------------------


def _candidatos(db, relato_id):
    return set(db.scalars(relatos.candidatos_para_sugestao(relato_id)))


def test_candidatos_exclui_o_mesmo_autor(db_session, ana, novo_relato):
    x = novo_relato(ana, "publico")
    novo_relato(ana, "publico")
    assert _candidatos(db_session, x) == set()


def test_candidatos_inclui_y_publico(db_session, ana, beto, novo_relato):
    x = novo_relato(ana, "privado")
    y = novo_relato(beto, "publico")
    assert _candidatos(db_session, x) == {y}


def test_candidatos_inclui_y_privado_quando_x_e_publico(db_session, ana, beto, novo_relato):
    x = novo_relato(ana, "publico")
    y = novo_relato(beto, "privado")
    assert _candidatos(db_session, x) == {y}  # o autor de Y ve os dois
    assert _candidatos(db_session, y) == {x}  # simetrico


def test_candidatos_exclui_privado_com_privado(db_session, ana, beto, novo_relato):
    x = novo_relato(ana, "privado")
    novo_relato(beto, "privado")
    assert _candidatos(db_session, x) == set()


def test_candidatos_colecao_so_com_membro_e_vinculo_valido(db_session, registro_colecoes, ana, beto, caio, novo_relato):
    x = novo_relato(ana, "privado")
    y = novo_relato(beto, "colecao")
    z = novo_relato(caio, "colecao")
    assert _candidatos(db_session, x) == set()  # nenhuma colecao ainda
    c = colecoes.criar(db_session, beto.id, ColecaoCriarIn(nome="Time", tipo="coletiva"))
    colecoes.adicionar_membro(db_session, beto.id, c.id, ana.email)
    colecoes.adicionar_relato(db_session, beto.id, c.id, y)
    assert _candidatos(db_session, x) == {y}  # Ana e membro e Beto vinculou o proprio relato
    assert z not in _candidatos(db_session, x)
    assert _candidatos(db_session, y) == {x}  # simetrico: Ana (autora de x) ve y


def test_candidatos_colecao_x_vista_pelo_autor_de_y(db_session, registro_colecoes, ana, beto, novo_relato):
    x = novo_relato(ana, "colecao")
    y = novo_relato(beto, "privado")
    assert _candidatos(db_session, x) == set()
    c = colecoes.criar(db_session, ana.id, ColecaoCriarIn(nome="Time", tipo="coletiva"))
    colecoes.adicionar_membro(db_session, ana.id, c.id, beto.email)
    colecoes.adicionar_relato(db_session, ana.id, c.id, x)
    assert _candidatos(db_session, x) == {y}  # Beto, membro, ve X


def test_candidatos_de_relato_inexistente_e_vazio(db_session):
    assert _candidatos(db_session, 999_999_999) == set()


# --- gatilho de visibilidade -----------------------------------------------------------------------------


def _jobs_vis(db, relato_id):
    return list(
        db.scalars(select(Job).where(Job.tipo == EVENTO_VISIBILIDADE_ALTERADA, Job.alvo_id == relato_id))
    )


def test_alterar_enfileira_evento_so_quando_a_visibilidade_muda(db_session, ana, novo_relato, limpar_jobs):
    r = novo_relato(ana, "privado")
    db_session.execute(text("DELETE FROM jobs"))
    relatos.alterar(db_session, ana.id, r, RelatoAlterarIn(visibilidade="privado"))  # igual
    relatos.alterar(db_session, ana.id, r, RelatoAlterarIn(titulo="Outro"))
    assert _jobs_vis(db_session, r) == []
    relatos.alterar(db_session, ana.id, r, RelatoAlterarIn(visibilidade="publico"))
    jobs = _jobs_vis(db_session, r)
    assert len(jobs) == 1 and jobs[0].estado == "pendente" and jobs[0].parametros is None


def test_alterar_visibilidade_varias_vezes_mantem_um_job_pendente(db_session, ana, novo_relato, limpar_jobs):
    r = novo_relato(ana, "privado")
    relatos.alterar(db_session, ana.id, r, RelatoAlterarIn(visibilidade="publico"))
    relatos.alterar(db_session, ana.id, r, RelatoAlterarIn(visibilidade="colecao"))
    assert len(_jobs_vis(db_session, r)) == 1
