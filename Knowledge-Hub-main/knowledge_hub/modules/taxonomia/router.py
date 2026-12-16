from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from knowledge_hub.core.db import get_db
from knowledge_hub.modules.identidade import service as identidade
from knowledge_hub.modules.identidade.deps import UsuarioAutenticado, usuario_atual
from knowledge_hub.modules.relatos.schemas import AutorOut, PaginaRelatosOut, RelatoResumoOut
from knowledge_hub.modules.taxonomia import service
from knowledge_hub.modules.taxonomia.models import Conceito
from knowledge_hub.modules.taxonomia.schemas import (
    ConceitoAlterarIn,
    ConceitoCriarIn,
    ConceitoOut,
    PaginaConceitosOut,
    RelatosPorTermoOut,
    TermoCriarIn,
    TermoOut,
    VincularIn,
)

CONCEITO_NAO_ENCONTRADO = "Conceito não encontrado."
TERMO_NAO_ENCONTRADO = "Termo não encontrado."
RELATO_NAO_ENCONTRADO = "Relato não encontrado."
ACESSO_NEGADO = "Acesso negado."
TERMO_DE_OUTRO = "Termo já pertence a outro conceito."
TERMO_NESTE = "O termo já existe neste conceito."
LIMITE_TERMOS = "Limite de termos por conceito atingido."
LIMITE_CONCEITOS = "Limite de conceitos por relato atingido."
PREFERIDO_NAO_REMOVE = "O termo preferido não pode ser removido; escolha outro antes."
CONFLITO_PREFERIDO = "Conflito ao trocar o termo preferido; tente novamente."
CONCEITO_EM_USO = "Conceito em uso por relatos."
ID_MAX = 2**63 - 1

router = APIRouter(prefix="/api/v1")

ConceitoId = Annotated[int, Path(ge=1, le=ID_MAX)]
TermoId = Annotated[int, Path(ge=1, le=ID_MAX)]
RelatoId = Annotated[int, Path(ge=1, le=ID_MAX)]
Limite = Annotated[int, Query(ge=1, le=100)]
AntesDeId = Annotated[int | None, Query(ge=1, le=ID_MAX)]


def _http(status: int, detail: str) -> HTTPException:
    return HTTPException(status_code=status, detail=detail)


def _conflito_termo(exc: service.TermoJaExiste) -> JSONResponse:
    conteudo: dict = {"detail": TERMO_NESTE if exc.neste_conceito else TERMO_DE_OUTRO}
    if exc.conceito_id is not None:
        conteudo["conceito_id"] = exc.conceito_id
    return JSONResponse(status_code=409, content=conteudo)


def _invalido(campo: str) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={"detail": "Requisição inválida.", "campos": [{"campo": campo, "erro": "value_error"}]},
    )


def _conceitos_out(db: Session, conceitos: list[Conceito], atual: UsuarioAutenticado) -> list[ConceitoOut]:
    termos = service.termos_de(db, [c.id for c in conceitos])
    nomes = identidade.nomes_por_ids(db, {c.criado_por for c in conceitos})
    admin = atual.papel == "admin"
    saida = []
    for c in conceitos:
        lista = termos.get(c.id, [])
        preferido = next((t.termo for t in lista if t.preferido), "")
        saida.append(
            ConceitoOut(
                id=c.id,
                termo_preferido=preferido,
                termos=[TermoOut(id=t.id, termo=t.termo, preferido=bool(t.preferido)) for t in lista],
                descricao=c.descricao,
                criado_por=AutorOut(id=c.criado_por, nome=nomes.get(c.criado_por, "")),
                criado_em=c.criado_em,
                pode_editar=service.pode_editar(c, atual.id, admin),
            )
        )
    return saida


def _conceito_out(db: Session, conceito: Conceito, atual: UsuarioAutenticado) -> ConceitoOut:
    return _conceitos_out(db, [conceito], atual)[0]


def _pagina_relatos(db: Session, linhas, proximo: int | None) -> PaginaRelatosOut:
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


@router.post("/conceitos", response_model=ConceitoOut, status_code=201)
def criar_conceito(
    dados: ConceitoCriarIn,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
):
    try:
        conceito = service.criar(db, atual.id, dados)
    except service.TermoJaExiste as exc:
        return _conflito_termo(exc)
    db.commit()
    return _conceito_out(db, conceito, atual)


@router.get("/conceitos", response_model=PaginaConceitosOut)
def listar_conceitos(
    q: Annotated[str | None, Query(max_length=200)] = None,
    limite: Limite = 20,
    antes_de_id: AntesDeId = None,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> PaginaConceitosOut:
    conceitos, proximo = service.listar(db, q=q, limite=limite, antes_de_id=antes_de_id)
    return PaginaConceitosOut(itens=_conceitos_out(db, conceitos, atual), proximo_antes_de_id=proximo)


@router.get("/conceitos/{conceito_id}", response_model=ConceitoOut)
def obter_conceito(
    conceito_id: ConceitoId,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> ConceitoOut:
    try:
        conceito = service.obter(db, conceito_id)
    except service.ConceitoNaoEncontrado:
        raise _http(404, CONCEITO_NAO_ENCONTRADO) from None
    return _conceito_out(db, conceito, atual)


@router.patch("/conceitos/{conceito_id}", response_model=ConceitoOut)
def alterar_conceito(
    conceito_id: ConceitoId,
    dados: ConceitoAlterarIn,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> ConceitoOut:
    try:
        conceito = service.alterar(db, atual.id, atual.papel == "admin", conceito_id, dados)
    except service.ConceitoNaoEncontrado:
        raise _http(404, CONCEITO_NAO_ENCONTRADO) from None
    except service.SemPermissao:
        raise _http(403, ACESSO_NEGADO) from None
    db.commit()
    return _conceito_out(db, conceito, atual)


@router.delete("/conceitos/{conceito_id}", status_code=204)
def excluir_conceito(
    conceito_id: ConceitoId,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> Response:
    try:
        service.excluir(db, atual.id, atual.papel == "admin", conceito_id)
    except service.ConceitoNaoEncontrado:
        raise _http(404, CONCEITO_NAO_ENCONTRADO) from None
    except service.SemPermissao:
        raise _http(403, ACESSO_NEGADO) from None
    except service.ConceitoEmUso:
        raise _http(409, CONCEITO_EM_USO) from None
    db.commit()
    return Response(status_code=204)


@router.post("/conceitos/{conceito_id}/termos", response_model=ConceitoOut, status_code=201)
def adicionar_termo(
    conceito_id: ConceitoId,
    dados: TermoCriarIn,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
):
    try:
        conceito = service.adicionar_termo(db, atual.id, atual.papel == "admin", conceito_id, dados.termo)
    except service.ConceitoNaoEncontrado:
        raise _http(404, CONCEITO_NAO_ENCONTRADO) from None
    except service.SemPermissao:
        raise _http(403, ACESSO_NEGADO) from None
    except service.TermoJaExiste as exc:
        return _conflito_termo(exc)
    except service.LimiteExcedido:
        raise _http(409, LIMITE_TERMOS) from None
    db.commit()
    return _conceito_out(db, conceito, atual)


@router.delete("/conceitos/{conceito_id}/termos/{termo_id}", status_code=204)
def remover_termo(
    conceito_id: ConceitoId,
    termo_id: TermoId,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> Response:
    try:
        service.remover_termo(db, atual.id, atual.papel == "admin", conceito_id, termo_id)
    except service.ConceitoNaoEncontrado:
        raise _http(404, CONCEITO_NAO_ENCONTRADO) from None
    except service.TermoNaoEncontrado:
        raise _http(404, TERMO_NAO_ENCONTRADO) from None
    except service.SemPermissao:
        raise _http(403, ACESSO_NEGADO) from None
    except service.PreferidoNaoRemove:
        raise _http(409, PREFERIDO_NAO_REMOVE) from None
    db.commit()
    return Response(status_code=204)


@router.put("/conceitos/{conceito_id}/termos/{termo_id}/preferido", response_model=ConceitoOut)
def tornar_preferido(
    conceito_id: ConceitoId,
    termo_id: TermoId,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> ConceitoOut:
    try:
        conceito = service.definir_preferido(db, atual.id, atual.papel == "admin", conceito_id, termo_id)
    except service.ConceitoNaoEncontrado:
        raise _http(404, CONCEITO_NAO_ENCONTRADO) from None
    except service.TermoNaoEncontrado:
        raise _http(404, TERMO_NAO_ENCONTRADO) from None
    except service.SemPermissao:
        raise _http(403, ACESSO_NEGADO) from None
    except service.ConflitoPreferido:
        raise _http(409, CONFLITO_PREFERIDO) from None
    db.commit()
    return _conceito_out(db, conceito, atual)


@router.get("/conceitos/{conceito_id}/relatos", response_model=PaginaRelatosOut)
def listar_relatos_do_conceito(
    conceito_id: ConceitoId,
    limite: Limite = 20,
    antes_de_id: AntesDeId = None,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> PaginaRelatosOut:
    try:
        linhas, proximo = service.listar_relatos(db, atual.id, conceito_id, limite=limite, antes_de_id=antes_de_id)
    except service.ConceitoNaoEncontrado:
        raise _http(404, CONCEITO_NAO_ENCONTRADO) from None
    return _pagina_relatos(db, linhas, proximo)


@router.get("/termos/relatos", response_model=RelatosPorTermoOut)
def relatos_por_termo(
    termo: Annotated[str, Query(min_length=1, max_length=200)],
    limite: Limite = 20,
    antes_de_id: AntesDeId = None,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
):
    try:
        conceito, linhas, proximo = service.listar_relatos_por_termo(
            db, atual.id, termo, limite=limite, antes_de_id=antes_de_id
        )
    except service.TermoInvalido:
        return _invalido("termo")
    return RelatosPorTermoOut(
        conceito=_conceito_out(db, conceito, atual) if conceito is not None else None,
        relatos=_pagina_relatos(db, linhas, proximo),
    )


@router.get("/relatos/{relato_id}/conceitos", response_model=list[ConceitoOut])
def conceitos_do_relato(
    relato_id: RelatoId,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> list[ConceitoOut]:
    try:
        conceitos = service.conceitos_do_relato(db, atual.id, relato_id)
    except service.RelatoNaoEncontrado:
        raise _http(404, RELATO_NAO_ENCONTRADO) from None
    return _conceitos_out(db, conceitos, atual)


@router.post("/relatos/{relato_id}/conceitos", status_code=204)
def ligar_conceito(
    relato_id: RelatoId,
    dados: VincularIn,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> Response:
    if not 1 <= dados.conceito_id <= ID_MAX:
        raise _http(404, CONCEITO_NAO_ENCONTRADO)
    try:
        service.ligar(db, atual.id, relato_id, dados.conceito_id)
    except service.RelatoNaoEncontrado:
        raise _http(404, RELATO_NAO_ENCONTRADO) from None
    except service.ConceitoNaoEncontrado:
        raise _http(404, CONCEITO_NAO_ENCONTRADO) from None
    except service.SemPermissao:
        raise _http(403, ACESSO_NEGADO) from None
    except service.LimiteExcedido:
        raise _http(409, LIMITE_CONCEITOS) from None
    db.commit()
    return Response(status_code=204)


@router.delete("/relatos/{relato_id}/conceitos/{conceito_id}", status_code=204)
def desligar_conceito(
    relato_id: RelatoId,
    conceito_id: ConceitoId,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> Response:
    try:
        service.desligar(db, atual.id, relato_id, conceito_id)
    except service.RelatoNaoEncontrado:
        raise _http(404, RELATO_NAO_ENCONTRADO) from None
    except service.SemPermissao:
        raise _http(403, ACESSO_NEGADO) from None
    db.commit()
    return Response(status_code=204)
