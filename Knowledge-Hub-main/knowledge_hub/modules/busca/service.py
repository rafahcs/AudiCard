"""Busca semantica e hibrida (fase 7). Nao tem tabelas: so combina servicos de outros modulos.

Politica primeiro, vetor depois: os candidatos saem de `relatos.service` com a visibilidade no WHERE e
so os vetores deles sao lidos. O texto da consulta nunca e registrado em log nem em mensagem de erro.
"""

import logging
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from sqlalchemy.orm import Session

from knowledge_hub.modules.busca.config import BuscaSettings
from knowledge_hub.modules.busca.schemas import ItemBuscaOut, Modo, ResultadoBuscaOut
from knowledge_hub.modules.embeddings import service as embeddings
from knowledge_hub.modules.embeddings.ollama import (
    GeradorEmbeddings,
    OllamaIndisponivel,
    OllamaRespostaInvalida,
)
from knowledge_hub.modules.relatos import service as relatos
from knowledge_hub.modules.relatos.schemas import AutorOut, RelatoResumoOut

logger = logging.getLogger("knowledge_hub.busca")

CONSULTA_MAX = 200
LIMITE_MAX = 50
LIMITE_PADRAO = 20
RRF_K = 60


class ConsultaInvalida(ValueError):
    """Consulta vazia, longa demais ou com caracteres de controle. A mensagem nunca repete o texto."""


class SemanticaIndisponivel(Exception):
    """Modo `semantica` sem o Ollama: a rota responde 503."""


def normalizar_consulta(q: str) -> str:
    """NFKC, `strip` e espacos internos reduzidos a um; 1 a 200 caracteres, sem controle."""
    q = " ".join(unicodedata.normalize("NFKC", q).split())
    if not 1 <= len(q) <= CONSULTA_MAX or any(unicodedata.category(c) == "Cc" for c in q):
        raise ConsultaInvalida("consulta invalida")
    return q


def fundir(listas: Sequence[Sequence[int]]) -> list[tuple[int, float]]:
    """Reciprocal Rank Fusion: pontuacao = soma de 1 / (60 + posicao), posicao a partir de 1.

    Ordem: pontuacao decrescente; empate por id decrescente.
    """
    pontuacao: dict[int, float] = {}
    for ids in listas:
        for posicao, relato_id in enumerate(ids, start=1):
            pontuacao[relato_id] = pontuacao.get(relato_id, 0.0) + 1.0 / (RRF_K + posicao)
    return sorted(pontuacao.items(), key=lambda par: (-par[1], -par[0]))


@dataclass
class Busca:
    itens: list[ItemBuscaOut]
    modo: Modo
    semantica_disponivel: bool


def buscar(
    db: Session,
    usuario_id: int,
    q: str,
    *,
    modo: Modo,
    escopo: Literal["meus", "todos"],
    visibilidade: str | None,
    limite: int,
    gerador: GeradorEmbeddings,
    config: BuscaSettings,
    modelo: str,
) -> Busca:
    """`q` ja normalizada por `normalizar_consulta`."""
    vetor = None
    semantica_disponivel = True
    if modo != "textual":
        try:
            vetor = embeddings.vetor_da_consulta(gerador, q)
        except (OllamaIndisponivel, OllamaRespostaInvalida) as exc:
            # So a classe do erro: nem a consulta nem a resposta do servidor vao ao log.
            logger.warning("busca semantica indisponivel (%s)", type(exc).__name__)
            if modo == "semantica":
                raise SemanticaIndisponivel from None
            semantica_disponivel = False

    textual: list[tuple[int, float]] = []
    if modo != "semantica":
        textual = relatos.buscar_textual(db, usuario_id, q, escopo, visibilidade, config.busca_candidatos)

    semantica: list[tuple[int, float]] = []
    if vetor is not None:
        semantica = embeddings.mais_proximos(
            db,
            vetor,
            restrito_a=relatos.subconsulta_visiveis(usuario_id, escopo, visibilidade),
            modelo=modelo,
            limite=config.busca_candidatos,
            similaridade_minima=config.busca_similaridade_minima,
        )

    ids_textual = [i for i, _ in textual]
    ids_semantica = [i for i, _ in semantica]
    if modo == "textual":
        ordem = ids_textual
    elif modo == "semantica":
        ordem = ids_semantica
    else:
        ordem = [i for i, _ in fundir([ids_textual, ids_semantica])]

    linhas = relatos.resumos_por_ids(db, usuario_id, ordem[:limite])  # aplica a politica de novo
    nomes = relatos.nomes_dos_autores(db, {linha.autor_id for linha in linhas})
    similaridades = dict(semantica)
    casou_texto = set(ids_textual)
    itens = [
        ItemBuscaOut(
            relato=RelatoResumoOut(
                id=linha.id,
                autor=AutorOut(id=linha.autor_id, nome=nomes.get(linha.autor_id, "")),
                titulo=linha.titulo,
                trecho=linha.trecho,
                visibilidade=linha.visibilidade,
                criado_em=linha.criado_em,
                atualizado_em=linha.atualizado_em,
            ),
            similaridade=round(similaridades[linha.id], 3) if linha.id in similaridades else None,
            textual=linha.id in casou_texto,
        )
        for linha in linhas
    ]
    return Busca(itens=itens, modo=modo, semantica_disponivel=semantica_disponivel)


def resultado(busca: Busca) -> ResultadoBuscaOut:
    return ResultadoBuscaOut(itens=busca.itens, modo=busca.modo, semantica_disponivel=busca.semantica_disponivel)
