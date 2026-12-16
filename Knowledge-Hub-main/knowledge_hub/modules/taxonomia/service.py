"""Servico de taxonomia. Faz apenas flush; o commit e da rota.

Fronteiras: so escreve SQL nas proprias tabelas (conceitos, termos, relato_conceitos). Relatos entram por
`relatos.service` (`obter`, `listar(restrito_a=...)`); esta camada nunca consulta a tabela `relatos`.
Conceitos e termos sao vocabulario publico; a visibilidade dos relatos fica na politica central.
"""

from collections import defaultdict
from collections.abc import Iterable

from sqlalchemy import Row, delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from knowledge_hub.core import acesso
from knowledge_hub.modules.relatos import service as relatos
from knowledge_hub.modules.taxonomia.models import Conceito, RelatoConceito, Termo
from knowledge_hub.modules.taxonomia.schemas import (
    ConceitoAlterarIn,
    ConceitoCriarIn,
    TermoInvalido,
    normalizar_termo,
)

MAX_TERMOS_POR_CONCEITO = 50
MAX_CONCEITOS_POR_RELATO = 30

__all__ = ["TermoInvalido", "normalizar_termo"]


class ConceitoNaoEncontrado(Exception):
    pass


class TermoNaoEncontrado(Exception):
    pass


class RelatoNaoEncontrado(Exception):
    """Relato inexistente ou nao visivel para o usuario."""


class SemPermissao(Exception):
    """Usuario sem direito sobre o conceito ou o relato (403)."""


class TermoJaExiste(Exception):
    """O termo ja pertence a um conceito (409). `conceito_id` e o dono, quando conhecido."""

    def __init__(self, conceito_id: int | None, *, neste_conceito: bool = False) -> None:
        super().__init__()
        self.conceito_id = conceito_id
        self.neste_conceito = neste_conceito


class LimiteExcedido(Exception):
    """Termos por conceito ou conceitos por relato (409)."""


class PreferidoNaoRemove(Exception):
    pass


class ConflitoPreferido(Exception):
    """Corrida ao trocar o preferido (409)."""


class ConceitoEmUso(Exception):
    pass


def pode_editar(conceito: Conceito, usuario_id: int, admin: bool) -> bool:
    """Criador ou admin (T1). A regra de verdade e aplicada pelas operacoes abaixo."""
    return admin or conceito.criado_por == usuario_id


def _exigir_edicao(conceito: Conceito, usuario_id: int, admin: bool) -> None:
    if not pode_editar(conceito, usuario_id, admin):
        raise SemPermissao


def obter(db: Session, conceito_id: int) -> Conceito:
    conceito = db.get(Conceito, conceito_id)
    if conceito is None:
        raise ConceitoNaoEncontrado
    return conceito


def termos_de(db: Session, conceito_ids: Iterable[int]) -> dict[int, list[Termo]]:
    """Termos por conceito, o preferido primeiro."""
    ids = set(conceito_ids)
    resultado: dict[int, list[Termo]] = defaultdict(list)
    if not ids:
        return resultado
    linhas = db.scalars(
        select(Termo).where(Termo.conceito_id.in_(ids)).order_by(Termo.preferido.desc(), Termo.termo, Termo.id)
    )
    for termo in linhas:
        resultado[termo.conceito_id].append(termo)
    return resultado


def _dono_previo(db: Session, termo: str) -> int | None:
    """Pre-checagem comum (leitura simples); a decisao final e do indice unico."""
    return db.scalar(select(Termo.conceito_id).where(Termo.termo == termo))


def _dono_do_termo(db: Session, termo: str) -> int | None:
    """Leitura com bloqueio compartilhado: enxerga o commit de uma corrida concorrente."""
    return db.scalar(select(Termo.conceito_id).where(Termo.termo == termo).with_for_update(read=True))


def criar(db: Session, usuario_id: int, dados: ConceitoCriarIn) -> Conceito:
    """O criador vem do backend. O conceito nasce com o termo preferido e os sinonimos."""
    todos = [dados.termo_preferido, *dados.sinonimos]
    for termo in todos:
        dono = _dono_previo(db, termo)
        if dono is not None:
            raise TermoJaExiste(dono)
    conceito = Conceito(criado_por=usuario_id, descricao=dados.descricao)
    try:
        with db.begin_nested():
            db.add(conceito)
            db.flush()
            for indice, termo in enumerate(todos):
                db.add(Termo(conceito_id=conceito.id, termo=termo, preferido=indice == 0))
            db.flush()
    except IntegrityError as exc:
        for termo in todos:
            dono = _dono_do_termo(db, termo)
            if dono is not None:
                raise TermoJaExiste(dono) from exc
        raise TermoJaExiste(None) from exc  # repeticao que so a collation percebe, dentro da propria lista
    return conceito


def _escapar_like(texto: str) -> str:
    return texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def listar(
    db: Session,
    *,
    q: str | None = None,
    limite: int = relatos.LIMITE_PADRAO,
    antes_de_id: int | None = None,
) -> tuple[list[Conceito], int | None]:
    """Conceitos com algum termo contendo `q` (literal; caixa e acento ignorados pela collation)."""
    if not 1 <= limite <= relatos.LIMITE_MAX:
        raise ValueError("limite fora da faixa")
    stmt = select(Conceito)
    texto = " ".join(q.split()) if q else ""
    if texto:
        padrao = f"%{_escapar_like(texto)}%"
        stmt = stmt.where(Conceito.id.in_(select(Termo.conceito_id).where(Termo.termo.like(padrao, escape="\\"))))
    if antes_de_id is not None:
        stmt = stmt.where(Conceito.id < antes_de_id)
    itens = list(db.scalars(stmt.order_by(Conceito.id.desc()).limit(limite + 1)))
    if len(itens) > limite:
        itens = itens[:limite]
        return itens, itens[-1].id
    return itens, None


def alterar(db: Session, usuario_id: int, admin: bool, conceito_id: int, dados: ConceitoAlterarIn) -> Conceito:
    conceito = obter(db, conceito_id)
    _exigir_edicao(conceito, usuario_id, admin)
    conceito.descricao = dados.descricao
    db.flush()
    return conceito


def excluir(db: Session, usuario_id: int, admin: bool, conceito_id: int) -> None:
    """Recusa se algum relato usa o conceito (T3). Os termos caem em cascata no banco."""
    conceito = obter(db, conceito_id)
    _exigir_edicao(conceito, usuario_id, admin)
    if db.scalar(select(RelatoConceito.relato_id).where(RelatoConceito.conceito_id == conceito_id).limit(1)):
        raise ConceitoEmUso
    try:
        with db.begin_nested():
            db.execute(delete(Conceito).where(Conceito.id == conceito_id))
    except IntegrityError as exc:  # corrida: um relato foi ligado entre a checagem e o DELETE
        raise ConceitoEmUso from exc
    db.expire_all()


def adicionar_termo(db: Session, usuario_id: int, admin: bool, conceito_id: int, termo: str) -> Conceito:
    conceito = obter(db, conceito_id)
    _exigir_edicao(conceito, usuario_id, admin)
    dono = _dono_previo(db, termo)
    if dono is not None:
        raise TermoJaExiste(dono, neste_conceito=dono == conceito_id)
    total = db.scalar(select(func.count()).select_from(Termo).where(Termo.conceito_id == conceito_id))
    if total >= MAX_TERMOS_POR_CONCEITO:
        raise LimiteExcedido
    try:
        with db.begin_nested():
            db.add(Termo(conceito_id=conceito_id, termo=termo, preferido=False))
            db.flush()
    except IntegrityError as exc:
        dono = _dono_do_termo(db, termo)
        raise TermoJaExiste(dono, neste_conceito=dono == conceito_id) from exc
    return conceito


def _termo_do_conceito(db: Session, conceito_id: int, termo_id: int) -> Termo:
    termo = db.get(Termo, termo_id)
    if termo is None or termo.conceito_id != conceito_id:
        raise TermoNaoEncontrado
    return termo


def remover_termo(db: Session, usuario_id: int, admin: bool, conceito_id: int, termo_id: int) -> None:
    conceito = obter(db, conceito_id)
    _exigir_edicao(conceito, usuario_id, admin)
    termo = _termo_do_conceito(db, conceito_id, termo_id)
    if termo.preferido:
        raise PreferidoNaoRemove
    db.delete(termo)
    db.flush()


def definir_preferido(db: Session, usuario_id: int, admin: bool, conceito_id: int, termo_id: int) -> Conceito:
    """Troca em dois passos com flush entre eles, para o indice unico nunca ver dois preferidos."""
    conceito = obter(db, conceito_id)
    _exigir_edicao(conceito, usuario_id, admin)
    novo = _termo_do_conceito(db, conceito_id, termo_id)
    if novo.preferido:
        return conceito
    try:
        with db.begin_nested():
            atual = db.scalar(select(Termo).where(Termo.conceito_id == conceito_id, Termo.preferido.is_(True)))
            if atual is not None:
                atual.preferido = False
                db.flush()
            novo.preferido = True
            db.flush()
    except IntegrityError as exc:
        db.expire_all()
        raise ConflitoPreferido from exc
    db.expire_all()
    return conceito


def _relatos_do_conceito(conceito_id: int):
    return select(RelatoConceito.relato_id).where(RelatoConceito.conceito_id == conceito_id)


def listar_relatos(
    db: Session,
    usuario_id: int,
    conceito_id: int,
    *,
    limite: int = relatos.LIMITE_PADRAO,
    antes_de_id: int | None = None,
) -> tuple[list[Row], int | None]:
    """So relatos visiveis ao usuario: a visibilidade e aplicada no SQL pelo servico de relatos."""
    obter(db, conceito_id)
    return relatos.listar(
        db,
        usuario_id,
        escopo="todos",
        limite=limite,
        antes_de_id=antes_de_id,
        restrito_a=_relatos_do_conceito(conceito_id),
    )


def conceito_por_termo(db: Session, termo: str) -> Conceito | None:
    """Termo exato, ja normalizado; caixa e acento ignorados pela collation."""
    return db.scalar(select(Conceito).join(Termo, Termo.conceito_id == Conceito.id).where(Termo.termo == termo))


def listar_relatos_por_termo(
    db: Session,
    usuario_id: int,
    termo: str,
    *,
    limite: int = relatos.LIMITE_PADRAO,
    antes_de_id: int | None = None,
) -> tuple[Conceito | None, list[Row], int | None]:
    normalizado = normalizar_termo(termo)
    conceito = conceito_por_termo(db, normalizado)
    if conceito is None:
        return None, [], None
    linhas, proximo = listar_relatos(db, usuario_id, conceito.id, limite=limite, antes_de_id=antes_de_id)
    return conceito, linhas, proximo


def _relato_visivel(db: Session, usuario_id: int, relato_id: int):
    try:
        return relatos.obter(db, usuario_id, relato_id)
    except relatos.RelatoNaoEncontrado:
        raise RelatoNaoEncontrado from None


def conceitos_do_relato(db: Session, usuario_id: int, relato_id: int) -> list[Conceito]:
    """Conceitos do relato visivel ao usuario, ordenados pelo termo preferido."""
    _relato_visivel(db, usuario_id, relato_id)
    return list(
        db.scalars(
            select(Conceito)
            .join(RelatoConceito, RelatoConceito.conceito_id == Conceito.id)
            .join(Termo, (Termo.conceito_id == Conceito.id) & Termo.preferido.is_(True))
            .where(RelatoConceito.relato_id == relato_id)
            .order_by(Termo.termo, Conceito.id)
        )
    )


def _relato_do_autor(db: Session, usuario_id: int, relato_id: int) -> None:
    relato = _relato_visivel(db, usuario_id, relato_id)
    if not acesso.pode_alterar_relato(usuario_id, relato.autor_id):
        raise SemPermissao


def ligar(db: Session, usuario_id: int, relato_id: int, conceito_id: int) -> None:
    """Idempotente. So o autor do relato liga conceitos a ele (T2)."""
    _relato_do_autor(db, usuario_id, relato_id)
    obter(db, conceito_id)
    if db.get(RelatoConceito, (relato_id, conceito_id)) is not None:
        return
    total = db.scalar(select(func.count()).select_from(RelatoConceito).where(RelatoConceito.relato_id == relato_id))
    if total >= MAX_CONCEITOS_POR_RELATO:
        raise LimiteExcedido
    try:
        with db.begin_nested():
            db.add(RelatoConceito(relato_id=relato_id, conceito_id=conceito_id, adicionado_por=usuario_id))
            db.flush()
    except IntegrityError:
        db.expire_all()
        if db.get(RelatoConceito, (relato_id, conceito_id)) is None:
            raise ConceitoNaoEncontrado from None  # conceito excluido durante a corrida


def desligar(db: Session, usuario_id: int, relato_id: int, conceito_id: int) -> None:
    """Idempotente. So o autor do relato desliga."""
    _relato_do_autor(db, usuario_id, relato_id)
    db.execute(
        delete(RelatoConceito).where(
            RelatoConceito.relato_id == relato_id, RelatoConceito.conceito_id == conceito_id
        )
    )
    db.expire_all()
