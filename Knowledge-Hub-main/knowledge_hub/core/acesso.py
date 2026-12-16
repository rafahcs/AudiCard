"""Politica de acesso central a relatos (ADR 0002, regra 7 do dominio).

E a unica fonte da regra "quem ve" e "quem altera" um relato. A condicao de
visibilidade e uma expressao SQL: deve entrar no WHERE da propria consulta.
Proibido carregar relatos e filtrar em Python. Este modulo nao importa modelos
de modulos: recebe as colunas como parametros.
"""

from collections.abc import Callable

from sqlalchemy import ColumnElement, and_, or_

# fn(usuario_id, relato_id_col, autor_col) -> expressao SQL (EXISTS) de "compartilhado com o usuario".
# `usuario_id` pode ser um inteiro ou uma coluna (ex.: o autor de outro relato na mesma consulta).
CondicaoCompartilhamento = Callable[[int | ColumnElement, ColumnElement, ColumnElement], ColumnElement[bool]]

_condicao_compartilhamento: CondicaoCompartilhamento | None = None


def registrar_condicao_compartilhamento(fn: CondicaoCompartilhamento) -> None:
    """Ponto de extensao da visibilidade `colecao` (ADR 0002). Um unico registro e aceito.

    `core` nao importa modulos: o modulo de colecoes entrega a funcao e `create_app()` a registra.
    """
    global _condicao_compartilhamento
    if _condicao_compartilhamento is not None:
        raise RuntimeError("condicao de compartilhamento ja registrada")
    _condicao_compartilhamento = fn


def condicao_compartilhamento_registrada() -> bool:
    return _condicao_compartilhamento is not None


def condicao_relato_visivel(
    usuario_id: int | ColumnElement,
    *,
    relato_id_col: ColumnElement,
    autor_col: ColumnElement,
    visibilidade_col: ColumnElement,
) -> ColumnElement[bool]:
    """Expressao SQL: o relato e visivel para o usuario.

    `autor OR publico`, mais `colecao AND <condicao registrada>` quando houver registro.
    Sem registro a falha e fechada: so o autor ve `colecao`. `usuario_id` aceita uma coluna (fase 8:
    "o autor de Y ve X" na mesma consulta); quem passa um inteiro nao percebe diferenca.
    """
    visivel = or_(autor_col == usuario_id, visibilidade_col == "publico")
    if _condicao_compartilhamento is None:
        return visivel
    compartilhado = _condicao_compartilhamento(usuario_id, relato_id_col, autor_col)
    return or_(visivel, and_(visibilidade_col == "colecao", compartilhado))


def pode_alterar_relato(usuario_id: int, autor_id: int) -> bool:
    """So o autor altera ou exclui. O papel admin nao da acesso a relato alheio (ADR 0004)."""
    return usuario_id == autor_id
