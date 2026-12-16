from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from sqlalchemy.orm import Session

from knowledge_hub.core import acesso
from knowledge_hub.core.db import get_db
from knowledge_hub.modules.identidade.deps import UsuarioAutenticado, usuario_atual
from knowledge_hub.modules.relatos import service
from knowledge_hub.modules.relatos.models import Relato
from knowledge_hub.modules.relatos.schemas import (
    AutorOut,
    PaginaRelatosOut,
    RelatoAlterarIn,
    RelatoCriarIn,
    RelatoOut,
    RelatoResumoOut,
    Visibilidade,
)

NAO_ENCONTRADO = "Relato não encontrado."
ACESSO_NEGADO = "Acesso negado."
CONFLITO_TENTE_DE_NOVO = "Não foi possível concluir agora. Tente novamente."
ID_MAX = 2**63 - 1

router = APIRouter(prefix="/api/v1/relatos")

RelatoId = Annotated[int, Path(ge=1, le=ID_MAX)]


def _saida(db: Session, usuario_id: int, relato: Relato) -> RelatoOut:
    nome = service.nomes_dos_autores(db, [relato.autor_id]).get(relato.autor_id, "")
    return RelatoOut(
        id=relato.id,
        autor=AutorOut(id=relato.autor_id, nome=nome),
        titulo=relato.titulo,
        conteudo=relato.conteudo,
        visibilidade=relato.visibilidade,
        fonte=relato.fonte,
        ocorrido_em=relato.ocorrido_em,
        metadados=relato.metadados,
        criado_em=relato.criado_em,
        atualizado_em=relato.atualizado_em,
        pode_alterar=acesso.pode_alterar_relato(usuario_id, relato.autor_id),
    )


@router.post("", response_model=RelatoOut, status_code=201)
def criar_relato(
    dados: RelatoCriarIn,
    response: Response,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> RelatoOut:
    # A fonte vem da credencial, nunca do corpo.
    fonte = "integracao" if atual.via == "token_api" else "manual"
    try:
        relato, criado = service.criar_ou_obter(db, atual.id, dados, fonte=fonte)
    except service.ConflitoDeChave:
        db.rollback()
        raise HTTPException(status_code=503, detail=CONFLITO_TENTE_DE_NOVO) from None
    db.commit()
    if not criado:
        response.status_code = 200  # repeticao da mesma chave: relato existente, intacto
    return _saida(db, atual.id, relato)


@router.get("", response_model=PaginaRelatosOut)
def listar_relatos(
    escopo: Literal["meus", "todos"] = "todos",
    visibilidade: Visibilidade | None = None,
    limite: Annotated[int, Query(ge=1, le=service.LIMITE_MAX)] = service.LIMITE_PADRAO,
    antes_de_id: Annotated[int | None, Query(ge=1, le=ID_MAX)] = None,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> PaginaRelatosOut:
    linhas, proximo = service.listar(
        db, atual.id, escopo=escopo, visibilidade=visibilidade, limite=limite, antes_de_id=antes_de_id
    )
    nomes = service.nomes_dos_autores(db, {linha.autor_id for linha in linhas})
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


@router.get("/{relato_id}", response_model=RelatoOut)
def obter_relato(
    relato_id: RelatoId,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> RelatoOut:
    try:
        relato = service.obter(db, atual.id, relato_id)
    except service.RelatoNaoEncontrado:
        raise HTTPException(status_code=404, detail=NAO_ENCONTRADO) from None
    return _saida(db, atual.id, relato)


@router.patch("/{relato_id}", response_model=RelatoOut)
def alterar_relato(
    relato_id: RelatoId,
    dados: RelatoAlterarIn,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> RelatoOut:
    try:
        relato = service.alterar(db, atual.id, relato_id, dados)
    except service.RelatoNaoEncontrado:
        raise HTTPException(status_code=404, detail=NAO_ENCONTRADO) from None
    except service.AlteracaoNegada:
        raise HTTPException(status_code=403, detail=ACESSO_NEGADO) from None
    db.commit()
    return _saida(db, atual.id, relato)


@router.delete("/{relato_id}", status_code=204)
def excluir_relato(
    relato_id: RelatoId,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> Response:
    try:
        service.excluir(db, atual.id, relato_id)
    except service.RelatoNaoEncontrado:
        raise HTTPException(status_code=404, detail=NAO_ENCONTRADO) from None
    except service.AlteracaoNegada:
        raise HTTPException(status_code=403, detail=ACESSO_NEGADO) from None
    db.commit()
    return Response(status_code=204)
