from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from sqlalchemy.orm import Session

from knowledge_hub.core.db import get_db
from knowledge_hub.modules.colecoes import service
from knowledge_hub.modules.colecoes.models import Colecao, ColecaoMembro
from knowledge_hub.modules.colecoes.schemas import (
    ColecaoAlterarIn,
    ColecaoCriarIn,
    ColecaoDoRelatoOut,
    ColecaoNoCardOut,
    ColecaoOut,
    ColecoesDoRelatoOut,
    MembroIn,
    MembroOut,
    VinculoIn,
)
from knowledge_hub.modules.identidade import service as identidade
from knowledge_hub.modules.identidade.deps import UsuarioAutenticado, usuario_atual
from knowledge_hub.modules.relatos.schemas import AutorOut, PaginaRelatosOut, RelatoResumoOut

COLECAO_NAO_ENCONTRADA = "Coleção não encontrada."
RELATO_NAO_ENCONTRADO = "Relato não encontrado."
VINCULO_NAO_ENCONTRADO = "Relato não encontrado na coleção."
USUARIO_NAO_ENCONTRADO = "Usuário não encontrado."
ACESSO_NEGADO = "Acesso negado."
AMPLIACAO_NEGADA = "Só o autor pode colocar este relato em uma coleção coletiva."
NOME_REPETIDO = "Já existe uma coleção com esse nome."
COLECAO_PESSOAL = "Coleção pessoal não tem outros membros."
JA_MEMBRO = "O usuário já é membro da coleção."
DONO_NAO_SAI = "O dono não pode sair; exclua a coleção."
ID_MAX = 2**63 - 1
IDS_MAX = 100
IDS_INVALIDOS = "Requisição inválida."

router = APIRouter(prefix="/api/v1/colecoes")
router_relato = APIRouter(prefix="/api/v1/relatos")
router_lote = APIRouter(prefix="/api/v1/colecoes-dos-relatos")

ColecaoId = Annotated[int, Path(ge=1, le=ID_MAX)]
UsuarioId = Annotated[int, Path(ge=1, le=ID_MAX)]
RelatoId = Annotated[int, Path(ge=1, le=ID_MAX)]


def _http(status: int, detail: str) -> HTTPException:
    return HTTPException(status_code=status, detail=detail)


def _colecao_out(db: Session, colecao: Colecao, papel: str, nomes: dict[int, str] | None = None) -> ColecaoOut:
    if nomes is None:
        nomes = identidade.nomes_por_ids(db, [colecao.dono_id])
    return ColecaoOut(
        id=colecao.id,
        nome=colecao.nome,
        descricao=colecao.descricao,
        tipo=colecao.tipo,
        dono=AutorOut(id=colecao.dono_id, nome=nomes.get(colecao.dono_id, "")),
        meu_papel=papel,
        criado_em=colecao.criado_em,
        atualizado_em=colecao.atualizado_em,
    )


def _membro_out(db: Session, membro: ColecaoMembro, nomes: dict[int, str] | None = None) -> MembroOut:
    if nomes is None:
        nomes = identidade.nomes_por_ids(db, [membro.usuario_id])
    return MembroOut(
        usuario=AutorOut(id=membro.usuario_id, nome=nomes.get(membro.usuario_id, "")),
        papel=membro.papel,
        adicionado_em=membro.adicionado_em,
    )


@router.post("", response_model=ColecaoOut, status_code=201)
def criar_colecao(
    dados: ColecaoCriarIn,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> ColecaoOut:
    try:
        colecao = service.criar(db, atual.id, dados)
    except service.NomeRepetido:
        raise _http(409, NOME_REPETIDO) from None
    db.commit()
    return _colecao_out(db, colecao, "dono")


@router.get("", response_model=list[ColecaoOut])
def listar_colecoes(
    atual: UsuarioAutenticado = Depends(usuario_atual), db: Session = Depends(get_db)
) -> list[ColecaoOut]:
    linhas = service.listar(db, atual.id)
    nomes = identidade.nomes_por_ids(db, {c.dono_id for c, _ in linhas})
    return [_colecao_out(db, c, papel, nomes) for c, papel in linhas]


@router.get("/{colecao_id}", response_model=ColecaoOut)
def obter_colecao(
    colecao_id: ColecaoId,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> ColecaoOut:
    try:
        colecao, papel = service.obter(db, atual.id, colecao_id)
    except service.ColecaoNaoEncontrada:
        raise _http(404, COLECAO_NAO_ENCONTRADA) from None
    return _colecao_out(db, colecao, papel)


@router.patch("/{colecao_id}", response_model=ColecaoOut)
def alterar_colecao(
    colecao_id: ColecaoId,
    dados: ColecaoAlterarIn,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> ColecaoOut:
    try:
        colecao = service.alterar(db, atual.id, colecao_id, dados)
    except service.ColecaoNaoEncontrada:
        raise _http(404, COLECAO_NAO_ENCONTRADA) from None
    except service.SemPermissao:
        raise _http(403, ACESSO_NEGADO) from None
    except service.NomeRepetido:
        raise _http(409, NOME_REPETIDO) from None
    db.commit()
    return _colecao_out(db, colecao, "dono")


@router.delete("/{colecao_id}", status_code=204)
def excluir_colecao(
    colecao_id: ColecaoId,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> Response:
    try:
        service.excluir(db, atual.id, colecao_id)
    except service.ColecaoNaoEncontrada:
        raise _http(404, COLECAO_NAO_ENCONTRADA) from None
    except service.SemPermissao:
        raise _http(403, ACESSO_NEGADO) from None
    db.commit()
    return Response(status_code=204)


@router.get("/{colecao_id}/membros", response_model=list[MembroOut])
def listar_membros(
    colecao_id: ColecaoId,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> list[MembroOut]:
    try:
        membros = service.listar_membros(db, atual.id, colecao_id)
    except service.ColecaoNaoEncontrada:
        raise _http(404, COLECAO_NAO_ENCONTRADA) from None
    nomes = identidade.nomes_por_ids(db, {m.usuario_id for m in membros})
    return [_membro_out(db, m, nomes) for m in membros]


@router.post("/{colecao_id}/membros", response_model=MembroOut, status_code=201)
def adicionar_membro(
    colecao_id: ColecaoId,
    dados: MembroIn,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> MembroOut:
    try:
        membro = service.adicionar_membro(db, atual.id, colecao_id, dados.email)
    except service.ColecaoNaoEncontrada:
        raise _http(404, COLECAO_NAO_ENCONTRADA) from None
    except service.SemPermissao:
        raise _http(403, ACESSO_NEGADO) from None
    except service.ColecaoPessoal:
        raise _http(409, COLECAO_PESSOAL) from None
    except service.UsuarioNaoEncontrado:
        raise _http(404, USUARIO_NAO_ENCONTRADO) from None
    except service.JaMembro:
        raise _http(409, JA_MEMBRO) from None
    db.commit()
    return _membro_out(db, membro)


@router.delete("/{colecao_id}/membros/{usuario_id}", status_code=204)
def remover_membro(
    colecao_id: ColecaoId,
    usuario_id: UsuarioId,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> Response:
    try:
        service.remover_membro(db, atual.id, colecao_id, usuario_id)
    except service.ColecaoNaoEncontrada:
        raise _http(404, COLECAO_NAO_ENCONTRADA) from None
    except service.SemPermissao:
        raise _http(403, ACESSO_NEGADO) from None
    except service.DonoNaoSai:
        raise _http(409, DONO_NAO_SAI) from None
    except service.UsuarioNaoEncontrado:
        raise _http(404, USUARIO_NAO_ENCONTRADO) from None
    db.commit()
    return Response(status_code=204)


@router.get("/{colecao_id}/relatos", response_model=PaginaRelatosOut)
def listar_relatos_da_colecao(
    colecao_id: ColecaoId,
    limite: Annotated[int, Query(ge=1, le=100)] = 20,
    antes_de_id: Annotated[int | None, Query(ge=1, le=ID_MAX)] = None,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> PaginaRelatosOut:
    try:
        linhas, proximo = service.listar_relatos(db, atual.id, colecao_id, limite=limite, antes_de_id=antes_de_id)
    except service.ColecaoNaoEncontrada:
        raise _http(404, COLECAO_NAO_ENCONTRADA) from None
    nomes = identidade.nomes_por_ids(db, {linha.autor_id for linha in linhas})
    itens = [
        RelatoResumoOut(
            id=linha.id,
            autor=AutorOut(id=linha.autor_id, nome=nomes.get(linha.autor_id, "")),
            titulo=linha.titulo,
            trecho=linha.trecho,
            visibilidade=linha.visibilidade,
            criado_em=linha.criado_em,
            atualizado_em=linha.atualizado_em,
        )
        for linha in linhas
    ]
    return PaginaRelatosOut(itens=itens, proximo_antes_de_id=proximo)


@router.post("/{colecao_id}/relatos", status_code=204)
def adicionar_relato(
    colecao_id: ColecaoId,
    dados: VinculoIn,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> Response:
    if not 1 <= dados.relato_id <= ID_MAX:
        raise _http(404, RELATO_NAO_ENCONTRADO)
    try:
        service.adicionar_relato(db, atual.id, colecao_id, dados.relato_id)
    except service.ColecaoNaoEncontrada:
        raise _http(404, COLECAO_NAO_ENCONTRADA) from None
    except service.RelatoNaoEncontrado:
        raise _http(404, RELATO_NAO_ENCONTRADO) from None
    except service.AmpliacaoNegada:
        raise _http(403, AMPLIACAO_NEGADA) from None
    db.commit()
    return Response(status_code=204)


@router.delete("/{colecao_id}/relatos/{relato_id}", status_code=204)
def remover_relato(
    colecao_id: ColecaoId,
    relato_id: RelatoId,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> Response:
    try:
        service.remover_relato(db, atual.id, colecao_id, relato_id)
    except service.ColecaoNaoEncontrada:
        raise _http(404, COLECAO_NAO_ENCONTRADA) from None
    except service.RelatoNaoEncontrado:
        raise _http(404, RELATO_NAO_ENCONTRADO) from None
    except service.VinculoNaoEncontrado:
        raise _http(404, VINCULO_NAO_ENCONTRADO) from None
    except service.SemPermissao:
        raise _http(403, ACESSO_NEGADO) from None
    db.commit()
    return Response(status_code=204)


@router_relato.get("/{relato_id}/colecoes", response_model=list[ColecaoDoRelatoOut])
def colecoes_do_relato(
    relato_id: RelatoId,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> list[ColecaoDoRelatoOut]:
    try:
        linhas = service.colecoes_do_relato(db, atual.id, relato_id)
    except service.RelatoNaoEncontrado:
        raise _http(404, RELATO_NAO_ENCONTRADO) from None
    return [ColecaoDoRelatoOut(id=linha.id, nome=linha.nome) for linha in linhas]


def _ler_ids(bruto: str) -> list[int]:
    """1 a 100 inteiros positivos separados por virgula; repetidos contam uma vez. Nunca ecoa o valor."""
    partes = bruto.split(",")
    ids: list[int] = []
    for parte in partes:
        if not (parte.isascii() and parte.isdigit()) or len(parte) > 19:
            raise _http(422, IDS_INVALIDOS)
        valor = int(parte)
        if not 1 <= valor <= ID_MAX:
            raise _http(422, IDS_INVALIDOS)
        if valor not in ids:
            ids.append(valor)
    if len(ids) > IDS_MAX:
        raise _http(422, IDS_INVALIDOS)
    return ids


@router_lote.get("", response_model=list[ColecoesDoRelatoOut])
def colecoes_dos_relatos(
    ids: Annotated[str, Query(max_length=2200)],
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> list[ColecoesDoRelatoOut]:
    relato_ids = _ler_ids(ids)
    por_relato: dict[int, list[ColecaoNoCardOut]] = {}
    for linha in service.colecoes_dos_relatos(db, atual.id, relato_ids):
        por_relato.setdefault(linha.relato_id, []).append(
            ColecaoNoCardOut(id=linha.id, nome=linha.nome, tipo=linha.tipo)
        )
    return [ColecoesDoRelatoOut(relato_id=rid, colecoes=cs) for rid, cs in por_relato.items()]
