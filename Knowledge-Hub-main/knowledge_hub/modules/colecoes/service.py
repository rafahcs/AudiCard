"""Servico de colecoes. Faz apenas flush; o commit e da rota.

Fronteiras: este modulo so escreve SQL sobre as proprias tabelas. Relatos entram por
`relatos.service` (`obter`, `listar(restrito_a=...)`) e e-mails por `identidade.service`.
"""

from datetime import UTC, datetime

from sqlalchemy import ColumnElement, Row, Select, delete, exists, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from knowledge_hub.modules.colecoes.models import Colecao, ColecaoMembro, ColecaoRelato
from knowledge_hub.modules.colecoes.schemas import ColecaoAlterarIn, ColecaoCriarIn
from knowledge_hub.modules.identidade import service as identidade
from knowledge_hub.modules.relatos import service as relatos


class ColecaoNaoEncontrada(Exception):
    """Inexistente ou o usuario nao e membro: a mesma excecao, para nao revelar existencia."""


class RelatoNaoEncontrado(Exception):
    """Relato inexistente ou nao visivel para o usuario."""


class VinculoNaoEncontrado(Exception):
    pass


class UsuarioNaoEncontrado(Exception):
    pass


class SemPermissao(Exception):
    """Membro sem o papel exigido (403)."""


class AmpliacaoNegada(Exception):
    """Regra 5: so o autor coloca um relato `colecao` seu numa colecao coletiva (403)."""


class NomeRepetido(Exception):
    pass


class ColecaoPessoal(Exception):
    """Colecao pessoal nao tem membros alem do dono (409)."""


class JaMembro(Exception):
    pass


class DonoNaoSai(Exception):
    """O dono nao sai nem e removido; para encerrar, exclui a colecao (409)."""


def condicao_compartilhado(usuario_id: int | ColumnElement, relato_id_col: ColumnElement, autor_col: ColumnElement):
    """EXISTS da secao 4.1: o relato `colecao` esta compartilhado com o usuario.

    Colecao coletiva, usuario membro, vinculo feito pelo proprio autor e autor ainda membro.
    Registrada em `core.acesso` por `create_app()`.
    """
    vinculo = aliased(ColecaoRelato)
    colecao = aliased(Colecao)
    visor = aliased(ColecaoMembro)
    membro_autor = aliased(ColecaoMembro)
    return exists(
        select(1)
        .select_from(vinculo)
        .join(colecao, colecao.id == vinculo.colecao_id)
        .join(visor, (visor.colecao_id == vinculo.colecao_id) & (visor.usuario_id == usuario_id))
        .join(membro_autor, (membro_autor.colecao_id == vinculo.colecao_id) & (membro_autor.usuario_id == autor_col))
        .where(
            vinculo.relato_id == relato_id_col,
            colecao.tipo == "coletiva",
            vinculo.adicionado_por == autor_col,
        )
    )


def _membro(db: Session, usuario_id: int, colecao_id: int) -> ColecaoMembro | None:
    return db.get(ColecaoMembro, (colecao_id, usuario_id))


def obter(db: Session, usuario_id: int, colecao_id: int) -> tuple[Colecao, str]:
    """Devolve (colecao, papel do usuario). Nao membro e inexistente sao indistinguiveis."""
    membro = _membro(db, usuario_id, colecao_id)
    colecao = db.get(Colecao, colecao_id) if membro is not None else None
    if membro is None or colecao is None:
        raise ColecaoNaoEncontrada
    return colecao, membro.papel


def _exigir_dono(papel: str) -> None:
    if papel != "dono":
        raise SemPermissao


def criar(db: Session, usuario_id: int, dados: ColecaoCriarIn) -> Colecao:
    """O dono vem do backend e consta como membro `dono` (regra 1)."""
    colecao = Colecao(dono_id=usuario_id, nome=dados.nome, descricao=dados.descricao, tipo=dados.tipo)
    try:
        with db.begin_nested():
            db.add(colecao)
            db.flush()
    except IntegrityError as exc:
        raise NomeRepetido from exc
    db.add(ColecaoMembro(colecao_id=colecao.id, usuario_id=usuario_id, papel="dono"))
    db.flush()
    return colecao


def listar(db: Session, usuario_id: int) -> list[tuple[Colecao, str]]:
    linhas = db.execute(
        select(Colecao, ColecaoMembro.papel)
        .join(ColecaoMembro, ColecaoMembro.colecao_id == Colecao.id)
        .where(ColecaoMembro.usuario_id == usuario_id)
        .order_by(Colecao.nome, Colecao.id)
    )
    return [(c, papel) for c, papel in linhas]


def alterar(db: Session, usuario_id: int, colecao_id: int, dados: ColecaoAlterarIn) -> Colecao:
    colecao, papel = obter(db, usuario_id, colecao_id)
    _exigir_dono(papel)
    try:
        with db.begin_nested():
            for campo in dados.model_fields_set:
                setattr(colecao, campo, getattr(dados, campo))
            colecao.atualizado_em = datetime.now(UTC)
            db.flush()
    except IntegrityError as exc:
        db.refresh(colecao)
        raise NomeRepetido from exc
    return colecao


def excluir(db: Session, usuario_id: int, colecao_id: int) -> None:
    """Apaga a colecao; membros e vinculos caem em cascata no banco. Os relatos ficam."""
    colecao, papel = obter(db, usuario_id, colecao_id)
    _exigir_dono(papel)
    db.execute(delete(Colecao).where(Colecao.id == colecao.id))
    db.expire_all()


def listar_membros(db: Session, usuario_id: int, colecao_id: int) -> list[ColecaoMembro]:
    obter(db, usuario_id, colecao_id)
    return list(
        db.scalars(
            select(ColecaoMembro)
            .where(ColecaoMembro.colecao_id == colecao_id)
            .order_by(ColecaoMembro.adicionado_em, ColecaoMembro.usuario_id)
        )
    )


def adicionar_membro(db: Session, usuario_id: int, colecao_id: int, email: str) -> ColecaoMembro:
    colecao, papel = obter(db, usuario_id, colecao_id)
    _exigir_dono(papel)
    if colecao.tipo == "pessoal":
        raise ColecaoPessoal
    novo_id = identidade.id_por_email(db, email)
    if novo_id is None:
        raise UsuarioNaoEncontrado
    if _membro(db, novo_id, colecao_id) is not None:
        raise JaMembro
    membro = ColecaoMembro(colecao_id=colecao_id, usuario_id=novo_id, papel="membro")
    db.add(membro)
    db.flush()
    return membro


def remover_membro(db: Session, usuario_id: int, colecao_id: int, alvo_id: int) -> None:
    """Sair (alvo = o proprio usuario) ou remover (so o dono). Regra 8: apaga os vinculos que o alvo adicionou."""
    _, papel = obter(db, usuario_id, colecao_id)
    if alvo_id == usuario_id:
        if papel == "dono":
            raise DonoNaoSai
    else:
        _exigir_dono(papel)
    alvo = _membro(db, alvo_id, colecao_id)
    if alvo is None:
        raise UsuarioNaoEncontrado
    db.execute(
        delete(ColecaoRelato).where(
            ColecaoRelato.colecao_id == colecao_id, ColecaoRelato.adicionado_por == alvo_id
        )
    )
    db.execute(
        delete(ColecaoMembro).where(
            ColecaoMembro.colecao_id == colecao_id, ColecaoMembro.usuario_id == alvo_id
        )
    )
    db.expire_all()


def _relatos_da_colecao(colecao_id: int) -> Select:
    return select(ColecaoRelato.relato_id).where(ColecaoRelato.colecao_id == colecao_id)


def listar_relatos(
    db: Session,
    usuario_id: int,
    colecao_id: int,
    *,
    limite: int = relatos.LIMITE_PADRAO,
    antes_de_id: int | None = None,
) -> tuple[list[Row], int | None]:
    """So relatos visiveis ao usuario (a visibilidade e aplicada no SQL pelo servico de relatos)."""
    obter(db, usuario_id, colecao_id)
    return relatos.listar(
        db,
        usuario_id,
        escopo="todos",
        limite=limite,
        antes_de_id=antes_de_id,
        restrito_a=_relatos_da_colecao(colecao_id),
    )


def _relato_visivel(db: Session, usuario_id: int, relato_id: int):
    try:
        return relatos.obter(db, usuario_id, relato_id)
    except relatos.RelatoNaoEncontrado:
        raise RelatoNaoEncontrado from None


def adicionar_relato(db: Session, usuario_id: int, colecao_id: int, relato_id: int) -> None:
    """Idempotente. Qualquer membro adiciona o que enxerga; so o autor amplia um relato `colecao` (regra 5)."""
    colecao, _ = obter(db, usuario_id, colecao_id)
    relato = _relato_visivel(db, usuario_id, relato_id)
    if colecao.tipo == "coletiva" and relato.visibilidade == "colecao" and relato.autor_id != usuario_id:
        raise AmpliacaoNegada
    if db.get(ColecaoRelato, (colecao_id, relato_id)) is not None:
        return
    try:
        with db.begin_nested():
            db.add(ColecaoRelato(colecao_id=colecao_id, relato_id=relato_id, adicionado_por=usuario_id))
            db.flush()
    except IntegrityError:
        return  # corrida: outro pedido inseriu o mesmo vinculo


def remover_relato(db: Session, usuario_id: int, colecao_id: int, relato_id: int) -> None:
    _, papel = obter(db, usuario_id, colecao_id)
    _relato_visivel(db, usuario_id, relato_id)
    vinculo = db.get(ColecaoRelato, (colecao_id, relato_id))
    if vinculo is None:
        raise VinculoNaoEncontrado
    if papel != "dono" and vinculo.adicionado_por != usuario_id:
        raise SemPermissao
    db.delete(vinculo)
    db.flush()


def colecoes_do_relato(db: Session, usuario_id: int, relato_id: int) -> list[Row]:
    """Colecoes (id, nome) em que o usuario e membro e que contem o relato visivel a ele."""
    _relato_visivel(db, usuario_id, relato_id)
    return list(
        db.execute(
            select(Colecao.id, Colecao.nome)
            .join(ColecaoRelato, ColecaoRelato.colecao_id == Colecao.id)
            .join(ColecaoMembro, ColecaoMembro.colecao_id == Colecao.id)
            .where(ColecaoRelato.relato_id == relato_id, ColecaoMembro.usuario_id == usuario_id)
            .order_by(Colecao.nome, Colecao.id)
        )
    )


def colecoes_dos_relatos(db: Session, usuario_id: int, relato_ids: list[int]) -> list[Row]:
    """(relato_id, id, nome, tipo) das colecoes em que o usuario e membro, para varios relatos de uma vez.

    Uma unica consulta. A visibilidade dos relatos e filtrada no SQL por `relatos.subconsulta_visiveis`;
    relato inexistente, invisivel ou sem colecao listavel simplesmente nao aparece.
    """
    if not relato_ids:
        return []
    return list(
        db.execute(
            select(ColecaoRelato.relato_id, Colecao.id, Colecao.nome, Colecao.tipo)
            .join(Colecao, Colecao.id == ColecaoRelato.colecao_id)
            .join(ColecaoMembro, ColecaoMembro.colecao_id == Colecao.id)
            .where(
                ColecaoMembro.usuario_id == usuario_id,
                ColecaoRelato.relato_id.in_(relato_ids),
                ColecaoRelato.relato_id.in_(relatos.subconsulta_visiveis(usuario_id)),
            )
            .order_by(ColecaoRelato.relato_id, Colecao.nome, Colecao.id)
        )
    )
