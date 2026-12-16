"""Servico de relacionamentos (fase 8): geracao de sugestoes pelo worker e, na 8.3, a decisao humana.

Nunca le tabelas de relatos, colecoes ou embeddings: usa os servicos desses modulos. O worker so escreve
em `sugestoes_relacionamento`; so a acao de um usuario cria `relacionamentos` (regra 6). Nada de texto de
relato em log, job ou erro: so ids e contagens.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, delete, func, not_, or_, select, update
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Session

from knowledge_hub.core import fila
from knowledge_hub.modules.embeddings import service as embeddings
from knowledge_hub.modules.relacionamentos.config import RelacionamentosSettings
from knowledge_hub.modules.relacionamentos.models import (
    ESTADOS_SUGESTAO,
    Relacionamento,
    SugestaoRelacionamento,
)
from knowledge_hub.modules.relacionamentos.schemas import RelacionadoOut, SugestaoOut
from knowledge_hub.modules.relatos import service as relatos
from knowledge_hub.modules.relatos.schemas import AutorOut, RelatoResumoOut

logger = logging.getLogger("knowledge_hub.relacionamentos")

EVENTOS_GERACAO = (embeddings.EVENTO_EMBEDDING_ATUALIZADO, relatos.EVENTO_VISIBILIDADE_ALTERADA)
LOTE_IDS = 500


LIMITE_SUGESTOES_PADRAO = 20
LIMITE_SUGESTOES_MAX = 50


class SugestaoNaoEncontrada(Exception):
    """Inexistente ou fora do alcance de quem pede: a mesma excecao, para nao revelar existencia."""


class SugestaoJaDecidida(Exception):
    """A sugestao nao esta mais pendente, ou o par ja tem relacionamento."""


class RelacionamentoNaoEncontrado(Exception):
    """Inexistente ou com algum dos relatos invisivel para quem pede."""


class DesfazerNegado(Exception):
    """Quem pede ve os dois relatos, mas nao e autor de nenhum."""


def _agora() -> datetime:
    return datetime.now(UTC)


def _transacao(abrir_sessao: Callable[[], Session], operacao: Callable[[Session], Any]) -> Any:
    db = abrir_sessao()
    try:
        retorno = operacao(db)
        db.commit()
        return retorno
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _par(a: int, b: int) -> tuple[int, int]:
    """Ordem canonica (menor id, maior id)."""
    return (a, b) if a < b else (b, a)


def _outro(sugestao: tuple[int, int], relato_id: int) -> int:
    menor, maior = sugestao
    return maior if menor == relato_id else menor


# --- Geracao (tratador do worker) -------------------------------------------------------------------------


def tratar_gerar_sugestoes(
    abrir_sessao: Callable[[], Session],
    job: fila.JobPego,
    *,
    config: RelacionamentosSettings,
    modelo: str,
) -> None:
    """Tratador dos eventos `relato_embedding_atualizado` e `relato_visibilidade_alterada` (secao 5.3).

    Sem chamada ao Ollama. Conclui o job na transacao de gravacao.
    """
    relato_id = job.alvo_id

    # 1. Leitura: so os vetores dos candidatos autorizados saem do banco.
    def _ler(db: Session):
        vetor = embeddings.vetor_do_relato(db, relato_id, modelo)
        if vetor is None:
            existe = relatos.ids_para_indexacao(db, relato_id - 1, 1) == [relato_id]
            fila.concluir(db, job.id, "sem_vetor" if existe else "alvo_inexistente")
            return None
        candidatos = relatos.candidatos_para_sugestao(relato_id)
        novos = embeddings.mais_proximos(
            db,
            vetor,
            restrito_a=candidatos,
            modelo=modelo,
            limite=config.sugestoes_por_relato,
            similaridade_minima=config.sugestoes_similaridade_minima,
        )
        # Pendentes que envolvem o relato: recalcula o cosseno so se o outro ainda e candidato.
        pendentes = {
            sid: (menor, maior)
            for sid, menor, maior in db.execute(
                select(
                    SugestaoRelacionamento.id,
                    SugestaoRelacionamento.relato_menor_id,
                    SugestaoRelacionamento.relato_maior_id,
                ).where(
                    SugestaoRelacionamento.estado == "pendente",
                    (SugestaoRelacionamento.relato_menor_id == relato_id)
                    | (SugestaoRelacionamento.relato_maior_id == relato_id),
                )
            )
        }
        recalculadas: dict[int, float] = {}
        if pendentes:
            outros = {_outro(par, relato_id) for par in pendentes.values()}
            sub = candidatos.subquery()
            restrito = select(sub.c.id).where(sub.c.id.in_(outros))
            recalculadas = dict(
                embeddings.mais_proximos(
                    db, vetor, restrito_a=restrito, modelo=modelo, limite=len(outros), similaridade_minima=0.0
                )
            )
        return novos, pendentes, recalculadas

    leitura = _transacao(abrir_sessao, _ler)
    if leitura is None:
        return
    novos, pendentes, recalculadas = leitura

    # 2. Gravacao: o job termina na mesma transacao. Confirmadas e rejeitadas nunca mudam.
    def _gravar(db: Session) -> None:
        atualizadas = removidas = 0
        agora = _agora()
        apagar: list[int] = []
        for sid, par in pendentes.items():
            similaridade = recalculadas.get(_outro(par, relato_id))
            if similaridade is None or similaridade < config.sugestoes_similaridade_minima:
                apagar.append(sid)
                continue
            resultado = db.execute(
                update(SugestaoRelacionamento)
                .where(SugestaoRelacionamento.id == sid, SugestaoRelacionamento.estado == "pendente")
                .values(similaridade=similaridade, modelo=modelo, atualizada_em=agora)
            )
            atualizadas += resultado.rowcount
        if apagar:
            removidas = db.execute(
                delete(SugestaoRelacionamento).where(
                    SugestaoRelacionamento.id.in_(apagar), SugestaoRelacionamento.estado == "pendente"
                )
            ).rowcount
        criadas = _inserir_novos(db, relato_id, novos, modelo, agora)
        logger.info(
            "sugestoes_geradas relato=%s novas=%s atualizadas=%s removidas=%s",
            relato_id,
            criadas,
            atualizadas,
            removidas,
        )
        fila.concluir(db, job.id, f"+{criadas} ~{atualizadas} -{removidas}"[:20])

    _transacao(abrir_sessao, _gravar)


def _inserir_novos(
    db: Session, relato_id: int, candidatos: list[tuple[int, float]], modelo: str, agora: datetime
) -> int:
    """Insere os pares sem linha em sugestoes (qualquer estado) nem em relacionamentos."""
    if not candidatos:
        return 0
    por_par = {_par(relato_id, outro): similaridade for outro, similaridade in candidatos}
    outros = [o for o, _ in candidatos]
    for tabela in (SugestaoRelacionamento, Relacionamento):
        menor, maior = tabela.relato_menor_id, tabela.relato_maior_id
        existentes = db.execute(
            select(menor, maior).where(((menor == relato_id) & maior.in_(outros)) | ((maior == relato_id) & menor.in_(outros)))
        )
        for par in existentes:
            por_par.pop((par[0], par[1]), None)
    if not por_par:
        return 0
    linhas = [
        {
            "relato_menor_id": menor,
            "relato_maior_id": maior,
            "similaridade": similaridade,
            "modelo": modelo,
            "estado": "pendente",
            "gerada_em": agora,
            "atualizada_em": agora,
        }
        for (menor, maior), similaridade in por_par.items()
    ]
    # IGNORE: se outro job inseriu o mesmo par no meio tempo, o UNIQUE descarta sem falhar.
    resultado = db.execute(mysql.insert(SugestaoRelacionamento).prefix_with("IGNORE").values(linhas))
    return max(resultado.rowcount, 0)


# --- Comando de linha ----------------------------------------------------------------------------------------


def situacao(db: Session) -> dict[str, Any]:
    """So contagens: sugestoes por estado, relacionamentos e jobs de sugestao por estado."""
    sugestoes = dict.fromkeys(ESTADOS_SUGESTAO, 0)
    for estado, n in db.execute(
        select(SugestaoRelacionamento.estado, func.count()).group_by(SugestaoRelacionamento.estado)
    ):
        sugestoes[estado] = n
    jobs = dict.fromkeys(fila.ESTADOS, 0)
    for estado, n in db.execute(
        select(fila.Job.estado, func.count()).where(fila.Job.tipo.in_(EVENTOS_GERACAO)).group_by(fila.Job.estado)
    ):
        jobs[estado] = n
    return {
        "sugestoes": sugestoes,
        "relacionamentos": db.scalar(select(func.count()).select_from(Relacionamento)),
        "jobs": jobs,
    }


def gerar_todos(db: Session, modelo: str, *, dry_run: bool = False) -> tuple[int, int]:
    """Enfileira `relato_embedding_atualizado` para todo relato com vetor; devolve (examinados, enfileirados).

    Um commit por lote. Na simulacao nada e gravado e `enfileirados` e quantos seriam.
    """
    total = apos = 0
    while True:
        ids = embeddings.ids_com_vetor(db, modelo, apos, LOTE_IDS)
        if not ids:
            return total, total
        total += len(ids)
        apos = ids[-1]
        if not dry_run:
            for relato_id in ids:
                fila.enfileirar(db, embeddings.EVENTO_EMBEDDING_ATUALIZADO, relato_id)
            db.commit()


# --- API: decisao humana (fase 8.3) ----------------------------------------------------------------------
# A politica de visibilidade entra no WHERE de cada consulta (via `relatos.subconsulta_visiveis`); nada e
# filtrado em Python. Estas funcoes so fazem flush: a rota faz o commit.


def _condicao_sugestao_do_usuario(usuario_id: int):
    """A sugestao e de quem pede: autor de exatamente um dos dois relatos e ve os dois (secao 6.2)."""
    menor, maior = SugestaoRelacionamento.relato_menor_id, SugestaoRelacionamento.relato_maior_id
    visiveis = relatos.subconsulta_visiveis(usuario_id)
    meus = relatos.subconsulta_visiveis(usuario_id, "meus")
    return and_(
        menor.in_(visiveis),
        maior.in_(visiveis),
        or_(and_(menor.in_(meus), not_(maior.in_(meus))), and_(maior.in_(meus), not_(menor.in_(meus)))),
    )


def _resumos(db: Session, usuario_id: int, ids: list[int]) -> dict[int, RelatoResumoOut]:
    """Resumos dos relatos visiveis a quem pede (a politica e aplicada de novo); autor so com nome."""
    linhas = relatos.resumos_por_ids(db, usuario_id, ids)
    nomes = relatos.nomes_dos_autores(db, {linha.autor_id for linha in linhas})
    return {
        linha.id: RelatoResumoOut(
            id=linha.id,
            autor=AutorOut(id=linha.autor_id, nome=nomes.get(linha.autor_id, "")),
            titulo=linha.titulo,
            trecho=linha.trecho,
            visibilidade=linha.visibilidade,
            criado_em=linha.criado_em,
            atualizado_em=linha.atualizado_em,
        )
        for linha in linhas
    }


def listar_sugestoes(db: Session, usuario_id: int, limite: int = LIMITE_SUGESTOES_PADRAO) -> list[SugestaoOut]:
    """Pendentes de quem pede, da mais parecida para a menos; a similaridade so ordena, nao sai."""
    if not 1 <= limite <= LIMITE_SUGESTOES_MAX:
        raise ValueError("limite fora da faixa")
    meus = relatos.subconsulta_visiveis(usuario_id, "meus")
    linhas = db.execute(
        select(
            SugestaoRelacionamento.id,
            SugestaoRelacionamento.relato_menor_id,
            SugestaoRelacionamento.relato_maior_id,
            SugestaoRelacionamento.relato_menor_id.in_(meus).label("menor_e_meu"),
            SugestaoRelacionamento.gerada_em,
        )
        .where(SugestaoRelacionamento.estado == "pendente", _condicao_sugestao_do_usuario(usuario_id))
        .order_by(SugestaoRelacionamento.similaridade.desc(), SugestaoRelacionamento.id.desc())
        .limit(limite)
    ).all()
    resumos = _resumos(db, usuario_id, [i for linha in linhas for i in (linha.relato_menor_id, linha.relato_maior_id)])
    saida = []
    for linha in linhas:
        meu_id, outro_id = (
            (linha.relato_menor_id, linha.relato_maior_id)
            if linha.menor_e_meu
            else (linha.relato_maior_id, linha.relato_menor_id)
        )
        if meu_id in resumos and outro_id in resumos:
            saida.append(
                SugestaoOut(
                    id=linha.id, meu_relato=resumos[meu_id], outro_relato=resumos[outro_id], gerada_em=linha.gerada_em
                )
            )
    return saida


def _sugestao_pendente_travada(db: Session, usuario_id: int, sugestao_id: int) -> SugestaoRelacionamento:
    """SELECT ... FOR UPDATE na sugestao do usuario; fora do alcance dele, 404; nao pendente, 409."""
    sugestao = db.scalars(
        select(SugestaoRelacionamento)
        .where(SugestaoRelacionamento.id == sugestao_id, _condicao_sugestao_do_usuario(usuario_id))
        .with_for_update(of=SugestaoRelacionamento)
        .execution_options(populate_existing=True)
    ).one_or_none()
    if sugestao is None:
        raise SugestaoNaoEncontrada
    if sugestao.estado != "pendente":
        raise SugestaoJaDecidida
    return sugestao


def confirmar(db: Session, usuario_id: int, sugestao_id: int) -> RelacionadoOut:
    """Confirma a sugestao e cria o relacionamento na mesma transacao; devolve o outro relato."""
    sugestao = _sugestao_pendente_travada(db, usuario_id, sugestao_id)
    menor, maior = sugestao.relato_menor_id, sugestao.relato_maior_id
    ja_existe = db.scalar(
        select(Relacionamento.id).where(Relacionamento.relato_menor_id == menor, Relacionamento.relato_maior_id == maior)
    )
    if ja_existe is not None:
        raise SugestaoJaDecidida
    agora = _agora()
    sugestao.estado = "confirmada"
    sugestao.decidida_por = usuario_id
    sugestao.decidida_em = agora
    relacionamento = Relacionamento(
        relato_menor_id=menor,
        relato_maior_id=maior,
        origem="sugestao",
        sugestao_id=sugestao.id,
        criado_por=usuario_id,
        criado_em=agora,
    )
    db.add(relacionamento)
    db.flush()
    # Quem confirma e autor de exatamente um dos dois (condicao da sugestao); o outro e o que volta.
    meu = next(linha.id for linha in relatos.resumos_por_ids(db, usuario_id, [menor, maior]) if linha.autor_id == usuario_id)
    outro = maior if meu == menor else menor
    resumos = _resumos(db, usuario_id, [outro])
    return RelacionadoOut(relacionamento_id=relacionamento.id, relato=resumos[outro], criado_em=relacionamento.criado_em)


def rejeitar(db: Session, usuario_id: int, sugestao_id: int) -> None:
    sugestao = _sugestao_pendente_travada(db, usuario_id, sugestao_id)
    sugestao.estado = "rejeitada"
    sugestao.decidida_por = usuario_id
    sugestao.decidida_em = _agora()
    db.flush()


def relacionados(db: Session, usuario_id: int, relato_id: int) -> list[RelacionadoOut]:
    """Relacionamentos do relato cujo outro relato tambem e visivel a quem pede. Relato invisivel: 404."""
    relatos.obter(db, usuario_id, relato_id)  # RelatoNaoEncontrado se invisivel ou inexistente
    visiveis = relatos.subconsulta_visiveis(usuario_id)
    menor, maior = Relacionamento.relato_menor_id, Relacionamento.relato_maior_id
    linhas = db.execute(
        select(Relacionamento.id, menor, maior, Relacionamento.criado_em)
        .where(or_(and_(menor == relato_id, maior.in_(visiveis)), and_(maior == relato_id, menor.in_(visiveis))))
        .order_by(Relacionamento.criado_em.desc(), Relacionamento.id.desc())
    ).all()
    outros = {linha.id: (linha.relato_maior_id if linha.relato_menor_id == relato_id else linha.relato_menor_id) for linha in linhas}
    resumos = _resumos(db, usuario_id, list(outros.values()))
    return [
        RelacionadoOut(relacionamento_id=linha.id, relato=resumos[outros[linha.id]], criado_em=linha.criado_em)
        for linha in linhas
        if outros[linha.id] in resumos
    ]


def desfazer(db: Session, usuario_id: int, relacionamento_id: int) -> None:
    """Apaga o relacionamento. Quem pede ve os dois relatos (senao 404) e e autor de um deles (senao 403).

    A sugestao de origem continua `confirmada`: o par nao volta como sugestao.
    """
    relacionamento = db.get(Relacionamento, relacionamento_id)
    if relacionamento is None:
        raise RelacionamentoNaoEncontrado
    ids = [relacionamento.relato_menor_id, relacionamento.relato_maior_id]
    visiveis = relatos.resumos_por_ids(db, usuario_id, ids)  # politica aplicada no SQL
    if len(visiveis) != 2:
        raise RelacionamentoNaoEncontrado
    if not any(linha.autor_id == usuario_id for linha in visiveis):
        raise DesfazerNegado
    db.delete(relacionamento)
    db.flush()
