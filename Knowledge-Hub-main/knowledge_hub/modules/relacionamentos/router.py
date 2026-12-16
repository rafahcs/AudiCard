from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from sqlalchemy.orm import Session

from knowledge_hub.core.db import get_db
from knowledge_hub.modules.identidade.deps import UsuarioAutenticado, usuario_atual
from knowledge_hub.modules.relacionamentos import service
from knowledge_hub.modules.relacionamentos.schemas import RelacionadoOut, SugestaoOut
from knowledge_hub.modules.relatos import service as relatos

SUGESTAO_NAO_ENCONTRADA = "Sugestão não encontrada."
SUGESTAO_JA_DECIDIDA = "Sugestão já decidida."
RELATO_NAO_ENCONTRADO = "Relato não encontrado."
RELACIONAMENTO_NAO_ENCONTRADO = "Relacionamento não encontrado."
ACESSO_NEGADO = "Acesso negado."
ID_MAX = 2**63 - 1

router = APIRouter(prefix="/api/v1")

IdPath = Annotated[int, Path(ge=1, le=ID_MAX)]


@router.get("/sugestoes", response_model=list[SugestaoOut])
def listar_sugestoes(
    limite: Annotated[int, Query(ge=1, le=service.LIMITE_SUGESTOES_MAX)] = service.LIMITE_SUGESTOES_PADRAO,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> list[SugestaoOut]:
    return service.listar_sugestoes(db, atual.id, limite)


@router.post("/sugestoes/{sugestao_id}/confirmar", response_model=RelacionadoOut, status_code=201)
def confirmar_sugestao(
    sugestao_id: IdPath,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> RelacionadoOut:
    try:
        saida = service.confirmar(db, atual.id, sugestao_id)
    except service.SugestaoNaoEncontrada:
        raise HTTPException(status_code=404, detail=SUGESTAO_NAO_ENCONTRADA) from None
    except service.SugestaoJaDecidida:
        db.rollback()
        raise HTTPException(status_code=409, detail=SUGESTAO_JA_DECIDIDA) from None
    db.commit()
    return saida


@router.post("/sugestoes/{sugestao_id}/rejeitar", status_code=204)
def rejeitar_sugestao(
    sugestao_id: IdPath,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> Response:
    try:
        service.rejeitar(db, atual.id, sugestao_id)
    except service.SugestaoNaoEncontrada:
        raise HTTPException(status_code=404, detail=SUGESTAO_NAO_ENCONTRADA) from None
    except service.SugestaoJaDecidida:
        db.rollback()
        raise HTTPException(status_code=409, detail=SUGESTAO_JA_DECIDIDA) from None
    db.commit()
    return Response(status_code=204)


@router.get("/relatos/{relato_id}/relacionados", response_model=list[RelacionadoOut])
def relacionados_do_relato(
    relato_id: IdPath,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> list[RelacionadoOut]:
    try:
        return service.relacionados(db, atual.id, relato_id)
    except relatos.RelatoNaoEncontrado:
        raise HTTPException(status_code=404, detail=RELATO_NAO_ENCONTRADO) from None


@router.delete("/relacionamentos/{relacionamento_id}", status_code=204)
def desfazer_relacionamento(
    relacionamento_id: IdPath,
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> Response:
    try:
        service.desfazer(db, atual.id, relacionamento_id)
    except service.RelacionamentoNaoEncontrado:
        raise HTTPException(status_code=404, detail=RELACIONAMENTO_NAO_ENCONTRADO) from None
    except service.DesfazerNegado:
        raise HTTPException(status_code=403, detail=ACESSO_NEGADO) from None
    db.commit()
    return Response(status_code=204)
