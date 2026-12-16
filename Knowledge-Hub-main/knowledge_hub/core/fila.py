"""Fila de jobs em tabela MySQL (fase 6, secao 4.1 e 6).

Infraestrutura generica: guarda so tipo e id do alvo, nunca texto de relato. `core` nao importa
modulos; os tratadores sao registrados na inicializacao (`bootstrap.registrar_tratadores`).

`enfileirar` e as transicoes de estado fazem apenas flush: quem chama faz o commit.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Computed,
    Index,
    String,
    UniqueConstraint,
    delete,
    false,
    func,
    select,
    text,
    true,
    update,
)
from sqlalchemy.dialects import mysql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column
from sqlalchemy.types import JSON

from knowledge_hub.core.db import Base, UTCDateTime

logger = logging.getLogger("knowledge_hub.fila")

MAX_TENTATIVAS = 5
# Espera antes da proxima tentativa, indexada por (tentativas ja feitas - 1).
ESPERAS = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=30), timedelta(hours=2))
LOTE_LIMPEZA = 500
DIAS_CONCLUIDOS = 7

ESTADOS = ("pendente", "executando", "concluido", "falhou")

ERRO_MAX = 200


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint("estado IN ('pendente', 'executando', 'concluido', 'falhou')", name="estado"),
        # No maximo um job pendente por (tipo, alvo): pendente_unico e NULL fora do estado pendente.
        UniqueConstraint("tipo", "alvo_id", "pendente_unico", name="uq_jobs_tipo"),
        Index("ix_jobs_estado_disponivel_em", "estado", "disponivel_em", "id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_0900_ai_ci"},
    )

    id: Mapped[int] = mapped_column(mysql.BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    tipo: Mapped[str] = mapped_column(String(40))
    alvo_id: Mapped[int] = mapped_column(mysql.BIGINT(unsigned=True))
    parametros: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    estado: Mapped[str] = mapped_column(String(12))
    resultado: Mapped[str | None] = mapped_column(String(20), nullable=True)
    tentativas: Mapped[int] = mapped_column(
        mysql.SMALLINT(unsigned=True), server_default=text("0"), default=0
    )
    disponivel_em: Mapped[datetime] = mapped_column(UTCDateTime)
    iniciado_em: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    ultimo_erro: Mapped[str | None] = mapped_column(String(ERRO_MAX), nullable=True)
    criado_em: Mapped[datetime] = mapped_column(UTCDateTime)
    atualizado_em: Mapped[datetime] = mapped_column(UTCDateTime)
    pendente_unico: Mapped[int | None] = mapped_column(
        mysql.TINYINT, Computed("IF(estado = 'pendente', 1, NULL)", persisted=True), nullable=True
    )

    def __repr__(self) -> str:
        return f"Job(id={self.id!r}, tipo={self.tipo!r}, estado={self.estado!r})"


@dataclass(frozen=True)
class JobPego:
    """Dados minimos de um job em execucao (sem objeto ORM preso a sessao)."""

    id: int
    tipo: str
    alvo_id: int
    parametros: dict[str, Any] | None
    tentativas: int


class ServicoIndisponivel(Exception):
    """Um tratador sinaliza que a dependencia externa esta fora do ar.

    Nao conta tentativa: o job volta a `pendente` e o worker entra em pausa global.
    `motivo` e um nome curto (vai ao log e ao `ultimo_erro`); `aviso` e a mensagem de log opcional.
    """

    def __init__(self, motivo: str, aviso: str | None = None) -> None:
        super().__init__(motivo)
        self.motivo = motivo
        self.aviso = aviso


@dataclass(frozen=True)
class Desfecho:
    """Resultado de `processar`: estado final do job nesta rodada."""

    estado: str  # "concluido" | "repetir" | "falhou" | "indisponivel"
    motivo: str | None = None
    aviso: str | None = None

    @property
    def indisponivel(self) -> bool:
        return self.estado == "indisponivel"


# fn(abrir_sessao, job): faz o trabalho e conclui o job (fila.concluir) na propria transacao final.
Tratador = Callable[[Callable[[], Session], JobPego], None]
_TRATADORES: dict[str, Tratador] = {}


def registrar_tratador(tipo: str, fn: Tratador) -> None:
    """Associa o tipo de job ao tratador; chamar de novo substitui (idempotente na inicializacao)."""
    _TRATADORES[tipo] = fn


def tratador_de(tipo: str) -> Tratador | None:
    return _TRATADORES.get(tipo)


def _agora() -> datetime:
    return datetime.now(UTC)


def descrever_erro(exc: BaseException) -> str:
    """So a classe do erro e, se houver, o codigo curto; nunca a mensagem livre."""
    codigo = getattr(exc, "codigo", None)
    texto = type(exc).__name__ if not isinstance(codigo, str) or not codigo else f"{type(exc).__name__}: {codigo}"
    return texto[:ERRO_MAX]


def enfileirar(db: Session, tipo: str, alvo_id: int, parametros: dict[str, Any] | None = None) -> None:
    """Cria um job pendente para (tipo, alvo); se ja ha um pendente, so antecipa o `disponivel_em`.

    Editar um relato dez vezes seguidas gera um job pendente, nao dez. Faz so flush (execute).
    """
    agora = _agora()
    valores = {
        "tipo": tipo,
        "alvo_id": alvo_id,
        "parametros": parametros,
        "estado": "pendente",
        "tentativas": 0,
        "disponivel_em": agora,
        "criado_em": agora,
        "atualizado_em": agora,
    }
    stmt = mysql.insert(Job).values(**valores)
    atualizar: dict[str, Any] = {
        "disponivel_em": func.least(Job.disponivel_em, stmt.inserted.disponivel_em),
        "atualizado_em": agora,
    }
    if parametros:
        atual = func.coalesce(Job.parametros, func.json_object())
        for chave, valor in parametros.items():
            if isinstance(valor, bool):
                literal = true() if valor else false()
            else:
                literal = valor
            atual = func.json_set(atual, f"$.{chave}", literal)
        atualizar["parametros"] = atual
    db.execute(stmt.on_duplicate_key_update(**atualizar))


CANDIDATOS = 20


def pegar_proximo(db: Session, agora: datetime | None = None) -> JobPego | None:
    """Pega e marca como `executando` o proximo job disponivel (SKIP LOCKED). O commit e de quem chama.

    Dois passos, para o travamento ser deterministico: (1) leitura sem trava dos primeiros candidatos,
    na ordem do indice (estado, disponivel_em, id); (2) trava por chave primaria, com SKIP LOCKED, do
    primeiro que ainda estiver pendente. Travar direto pelo indice secundario (REPEATABLE READ) pode
    prender faixas inteiras de registros e fazer outro worker nao enxergar nenhum job.
    """
    agora = agora or _agora()
    candidatos = db.scalars(
        select(Job.id)
        .where(Job.estado == "pendente", Job.disponivel_em <= agora)
        .order_by(Job.disponivel_em, Job.id)
        .limit(CANDIDATOS)
    ).all()
    for job_id in candidatos:
        linha = db.execute(
            select(Job.id, Job.tipo, Job.alvo_id, Job.parametros, Job.tentativas)
            .where(Job.id == job_id, Job.estado == "pendente")
            .with_for_update(skip_locked=True)
        ).first()
        if linha is None:
            continue  # outro worker pegou ou esta pegando
        db.execute(
            update(Job)
            .where(Job.id == linha.id)
            .values(estado="executando", iniciado_em=agora, atualizado_em=agora)
        )
        return JobPego(linha.id, linha.tipo, linha.alvo_id, linha.parametros, linha.tentativas)
    return None


def concluir(db: Session, job_id: int, resultado: str) -> None:
    db.execute(
        update(Job)
        .where(Job.id == job_id)
        .values(estado="concluido", resultado=resultado, ultimo_erro=None, atualizado_em=_agora())
    )


def falhar(db: Session, job_id: int, erro: str) -> None:
    """Termina o job como `falhou`, sem nova tentativa."""
    db.execute(
        update(Job)
        .where(Job.id == job_id)
        .values(estado="falhou", ultimo_erro=erro[:ERRO_MAX], atualizado_em=_agora())
    )


def _voltar_a_pendente(db: Session, job_id: int, disponivel_em: datetime, **extra: Any) -> bool:
    """Devolve o job a `pendente`; se ja existe outro pendente do mesmo alvo, conclui como `substituido`.

    Devolve True se voltou a pendente.
    """
    agora = _agora()
    try:
        with db.begin_nested():
            db.execute(
                update(Job)
                .where(Job.id == job_id)
                .values(estado="pendente", disponivel_em=disponivel_em, iniciado_em=None, atualizado_em=agora, **extra)
            )
    except IntegrityError:
        db.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(estado="concluido", resultado="substituido", iniciado_em=None, atualizado_em=agora, **extra)
        )
        return False
    return True


def devolver(db: Session, job_id: int, espera: timedelta, motivo: str | None = None) -> bool:
    """Devolve o job a `pendente` SEM contar tentativa (dependencia indisponivel)."""
    extra: dict[str, Any] = {"ultimo_erro": motivo[:ERRO_MAX]} if motivo else {}
    return _voltar_a_pendente(db, job_id, _agora() + espera, **extra)


def registrar_falha(db: Session, job_id: int, erro: str) -> str:
    """Conta uma tentativa. Devolve o estado resultante: `pendente`, `falhou` ou `concluido` (substituido)."""
    tentativas = db.execute(select(Job.tentativas).where(Job.id == job_id).with_for_update()).scalar_one() + 1
    if tentativas >= MAX_TENTATIVAS:
        db.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(estado="falhou", tentativas=tentativas, ultimo_erro=erro[:ERRO_MAX], atualizado_em=_agora())
        )
        return "falhou"
    voltou = _voltar_a_pendente(
        db, job_id, _agora() + ESPERAS[tentativas - 1], tentativas=tentativas, ultimo_erro=erro[:ERRO_MAX]
    )
    return "pendente" if voltou else "concluido"


def recuperar_presos(db: Session, lease: float, agora: datetime | None = None) -> int:
    """Job `executando` alem do lease volta a `pendente` contando uma tentativa (worker morto no meio)."""
    agora = agora or _agora()
    ids = db.scalars(
        select(Job.id)
        .where(Job.estado == "executando", Job.iniciado_em < agora - timedelta(seconds=lease))
        .with_for_update(skip_locked=True)
    ).all()
    for job_id in ids:
        registrar_falha(db, job_id, "JobPreso")
    return len(ids)


def limpar_concluidos(
    db: Session, agora: datetime | None = None, dias: int = DIAS_CONCLUIDOS, lote: int = LOTE_LIMPEZA
) -> int:
    """Apaga um lote de jobs `concluido` com mais de `dias` dias; devolve quantos. Jobs `falhou` ficam."""
    agora = agora or _agora()
    resultado = db.execute(
        delete(Job)
        .where(Job.estado == "concluido", Job.atualizado_em < agora - timedelta(days=dias))
        .execution_options(synchronize_session=False)
        .with_dialect_options(mysql_limit=lote)
    )
    return resultado.rowcount


def contar_por_estado(db: Session) -> dict[str, int]:
    contagem = dict.fromkeys(ESTADOS, 0)
    for estado, n in db.execute(select(Job.estado, func.count()).group_by(Job.estado)):
        contagem[estado] = n
    return contagem


def falhas_recentes(db: Session, tipo: str, limite: int = 10) -> list[tuple[int, int, str | None]]:
    """(id do job, id do alvo, ultimo_erro) dos jobs `falhou` mais recentes."""
    linhas = db.execute(
        select(Job.id, Job.alvo_id, Job.ultimo_erro)
        .where(Job.estado == "falhou", Job.tipo == tipo)
        .order_by(Job.id.desc())
        .limit(limite)
    )
    return [(r.id, r.alvo_id, r.ultimo_erro) for r in linhas]


def reprocessar_falhas(db: Session, tipo: str | None = None) -> int:
    """Jobs `falhou` voltam a `pendente` com `tentativas = 0`. Pula os que colidem com outro pendente."""
    stmt = select(Job.id).where(Job.estado == "falhou").order_by(Job.id)
    if tipo is not None:
        stmt = stmt.where(Job.tipo == tipo)
    reabertos = 0
    for job_id in db.scalars(stmt).all():
        if _voltar_a_pendente(db, job_id, _agora(), tentativas=0, ultimo_erro=None):
            reabertos += 1
    return reabertos


def processar(
    abrir_sessao: Callable[[], Session],
    job: JobPego,
    espera_indisponivel: timedelta = timedelta(seconds=5),
) -> Desfecho:
    """Executa o tratador do tipo e registra o desfecho. Nenhuma transacao fica aberta durante o tratador.

    `espera_indisponivel` e a pausa global do worker: o job indisponivel volta com esse atraso.
    """

    def _transacao(operacao: Callable[[Session], Any]) -> Any:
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

    tratador = _TRATADORES.get(job.tipo)
    if tratador is None:
        _transacao(lambda db: falhar(db, job.id, "TipoDesconhecido"))
        return Desfecho("falhou", "TipoDesconhecido")
    try:
        tratador(abrir_sessao, job)
    except ServicoIndisponivel as exc:
        _transacao(lambda db: devolver(db, job.id, espera_indisponivel, exc.motivo))
        return Desfecho("indisponivel", exc.motivo, exc.aviso)
    except Exception as exc:  # noqa: BLE001 - qualquer falha do tratador vira tentativa; so a classe e guardada
        erro = descrever_erro(exc)
        estado = _transacao(lambda db: registrar_falha(db, job.id, erro))
        return Desfecho("falhou" if estado == "falhou" else "repetir", erro)

    estado = _transacao(lambda db: db.scalar(select(Job.estado).where(Job.id == job.id)))
    if estado == "executando":
        # O tratador voltou sem concluir: contrato quebrado; nao deixa o job preso ate o lease.
        _transacao(lambda db: falhar(db, job.id, "TratadorNaoConcluiu"))
        return Desfecho("falhou", "TratadorNaoConcluiu")
    return Desfecho("concluido")
