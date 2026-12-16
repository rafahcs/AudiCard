from typing import Literal

from pydantic import BaseModel

from knowledge_hub.modules.relatos.schemas import RelatoResumoOut

Modo = Literal["hibrida", "semantica", "textual"]


class ItemBuscaOut(BaseModel):
    relato: RelatoResumoOut
    similaridade: float | None  # cosseno com 3 casas, quando veio da parte semantica
    textual: bool  # casou pela parte textual


class ResultadoBuscaOut(BaseModel):
    itens: list[ItemBuscaOut]
    modo: Modo
    semantica_disponivel: bool
