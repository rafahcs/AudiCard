from datetime import datetime

from pydantic import BaseModel

from knowledge_hub.modules.relatos.schemas import RelatoResumoOut


class SugestaoOut(BaseModel):
    """Nunca traz similaridade, modelo nem ids de usuario."""

    id: int
    meu_relato: RelatoResumoOut
    outro_relato: RelatoResumoOut
    gerada_em: datetime


class RelacionadoOut(BaseModel):
    relacionamento_id: int
    relato: RelatoResumoOut
    criado_em: datetime
