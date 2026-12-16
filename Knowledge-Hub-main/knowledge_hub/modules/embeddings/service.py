"""Servico de embeddings (fase 6): tratador do evento de texto alterado e reindexacao.

Le relatos so por `relatos.service.texto_para_indexacao` e `ids_para_indexacao`; escreve so em
`relato_embeddings`. Nunca registra texto de relato em log, job ou mensagem de erro.
"""

import hashlib
import heapq
import math
import sys
from array import array
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Session

from knowledge_hub.core import fila
from knowledge_hub.modules.embeddings.config import EmbeddingSettings
from knowledge_hub.modules.embeddings.models import RelatoEmbedding
from knowledge_hub.modules.embeddings.ollama import GeradorEmbeddings, OllamaGerador
from knowledge_hub.modules.relatos import service as relatos

LOTE_IDS = 500

# Nome do evento da fila quando o vetor de um relato e gravado ou trocado (fase 8). Quem trata e
# registrado no bootstrap; este modulo so enfileira.
EVENTO_EMBEDDING_ATUALIZADO = "relato_embedding_atualizado"


def montar_texto(titulo: str, conteudo: str) -> str:
    """Texto indexado (E2): titulo + conteudo, como estao no banco."""
    return f"{titulo}\n\n{conteudo}"


def calcular_hash(modelo: str, texto: str) -> str:
    return hashlib.sha256(f"{modelo}\0{texto}".encode("utf-8")).hexdigest()


def _transacao(abrir_sessao: Callable[[], Session], operacao: Callable[[Session], Any]) -> Any:
    db = abrir_sessao()
    try:
        retorno = operacao(db)
        db.commit()
        return retorno
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def tratar_relato_texto_alterado(
    abrir_sessao: Callable[[], Session],
    job: fila.JobPego,
    *,
    gerador: GeradorEmbeddings,
    config: EmbeddingSettings,
) -> None:
    """Tratador do evento `relato_texto_alterado` (secao 6.2). Conclui o job na transacao final."""
    modelo = config.embedding_model
    forcar = bool((job.parametros or {}).get("forcar"))

    # 1. Leitura (transacao curta): texto, hash e idempotencia.
    def _ler(db: Session) -> tuple[str, str] | str:
        dados = relatos.texto_para_indexacao(db, job.alvo_id)
        if dados is None:
            fila.concluir(db, job.id, "alvo_inexistente")
            return "alvo_inexistente"
        texto = montar_texto(*dados)
        hash_ = calcular_hash(modelo, texto)
        if not forcar:
            gravado = db.scalar(
                select(RelatoEmbedding.texto_hash).where(
                    RelatoEmbedding.relato_id == job.alvo_id, RelatoEmbedding.modelo == modelo
                )
            )
            if gravado == hash_:
                fila.concluir(db, job.id, "sem_mudanca")
                return "sem_mudanca"
        return texto, hash_

    leitura = _transacao(abrir_sessao, _ler)
    if isinstance(leitura, str):
        return
    texto, hash_ = leitura

    # 2. Chamada ao Ollama, sem transacao aberta.
    resultado = gerador.gerar(texto)

    # 3. Gravacao: reconfere o texto; o vetor so entra se ainda corresponde ao texto atual.
    def _gravar(db: Session) -> None:
        dados = relatos.texto_para_indexacao(db, job.alvo_id)
        if dados is None:
            fila.concluir(db, job.id, "alvo_inexistente")
            return
        if calcular_hash(modelo, montar_texto(*dados)) != hash_:
            fila.concluir(db, job.id, "substituido")  # o job novo, ja enfileirado, cuida do texto novo
            return
        valores = {
            "relato_id": job.alvo_id,
            "modelo": modelo,
            "dimensao": resultado.dimensao,
            "vetor": resultado.vetor,
            "texto_hash": hash_,
            "tokens": resultado.tokens,
            "truncado": resultado.truncado,
            "gerado_em": datetime.now(UTC),
        }
        stmt = mysql.insert(RelatoEmbedding).values(**valores)
        db.execute(stmt.on_duplicate_key_update(**{k: v for k, v in valores.items() if k != "relato_id"}))
        # Vetor novo: o modulo de relacionamentos reavalia as sugestoes do relato (mesma transacao).
        fila.enfileirar(db, EVENTO_EMBEDDING_ATUALIZADO, job.alvo_id)
        fila.concluir(db, job.id, "indexado")

    _transacao(abrir_sessao, _gravar)


# --- Reindexacao e situacao (usadas pelo comando de linha) -----------------------------------------------


def _paginas_de_ids(db: Session):
    apos = 0
    while True:
        ids = relatos.ids_para_indexacao(db, apos, LOTE_IDS)
        if not ids:
            return
        yield ids
        apos = ids[-1]


def reindexar(
    db: Session,
    config: EmbeddingSettings,
    *,
    todos: bool = False,
    forcar: bool = False,
    dry_run: bool = False,
) -> tuple[int, int]:
    """Enfileira relatos para indexar; devolve (examinados, enfileirados). Um commit por lote (se nao dry_run)."""
    examinados = enfileirados = 0
    for ids in _paginas_de_ids(db):
        examinados += len(ids)
        if todos:
            alvos = ids
        else:
            com_modelo_atual = set(
                db.scalars(
                    select(RelatoEmbedding.relato_id).where(
                        RelatoEmbedding.relato_id.in_(ids), RelatoEmbedding.modelo == config.embedding_model
                    )
                )
            )
            alvos = [i for i in ids if i not in com_modelo_atual]
        enfileirados += len(alvos)
        if dry_run:
            continue
        for relato_id in alvos:
            fila.enfileirar(db, relatos.EVENTO_TEXTO_ALTERADO, relato_id, {"forcar": True} if forcar else None)
        db.commit()
    return examinados, enfileirados


def situacao(db: Session, config: EmbeddingSettings) -> dict[str, Any]:
    """Contagens e ids; nunca titulo ou texto."""
    total = sum(len(ids) for ids in _paginas_de_ids(db))
    atual = db.scalar(
        select(func.count()).select_from(RelatoEmbedding).where(RelatoEmbedding.modelo == config.embedding_model)
    )
    outro = db.scalar(
        select(func.count()).select_from(RelatoEmbedding).where(RelatoEmbedding.modelo != config.embedding_model)
    )
    truncados = db.scalar(select(func.count()).select_from(RelatoEmbedding).where(RelatoEmbedding.truncado == 1))
    return {
        "modelo": config.embedding_model,
        "relatos": total,
        "modelo_atual": atual,
        "outro_modelo": outro,
        "sem_embedding": total - atual - outro,
        "truncados": truncados,
        "jobs": fila.contar_por_estado(db),
        "falhas": fila.falhas_recentes(db, relatos.EVENTO_TEXTO_ALTERADO, 10),
    }


# --- Busca semantica (fase 7) -----------------------------------------------------------------------------
# Exceções do Ollama (`OllamaIndisponivel`, `ModeloAusente`, `OllamaRespostaInvalida`) sobem sem mudanca.


def criar_gerador_de_consulta(timeout: float, config: EmbeddingSettings | None = None) -> OllamaGerador:
    """Gerador para consultas de busca: mesmo modelo e mesma lista de hosts locais, timeout proprio."""
    base = config or EmbeddingSettings()
    return OllamaGerador(EmbeddingSettings(**{**base.model_dump(), "ollama_timeout": timeout}))


def _como_array(dados: bytes) -> array:
    vetor = array("f")
    vetor.frombytes(dados)
    if sys.byteorder == "big":
        vetor.byteswap()
    return vetor


def vetor_da_consulta(gerador: GeradorEmbeddings, texto: str) -> array:
    """Vetor (norma 1) do texto da consulta. Nada e guardado: o vetor vive so na requisicao."""
    return _como_array(gerador.gerar(texto).vetor)


def _ler_vetor(dados: bytes) -> array:
    return _como_array(dados)


def mais_proximos(
    db: Session,
    vetor: array,
    *,
    restrito_a: Select,
    modelo: str,
    limite: int,
    similaridade_minima: float,
) -> list[tuple[int, float]]:
    """(relato_id, cosseno) dos `limite` vetores mais proximos, do maior para o menor.

    So os vetores de `restrito_a` (subconsulta de relatos autorizados, com a politica no WHERE) saem do
    banco. Vetores com norma 1: o cosseno e o produto escalar. Empate de similaridade: maior id primeiro.
    """
    stmt = select(RelatoEmbedding.relato_id, RelatoEmbedding.vetor).where(
        RelatoEmbedding.modelo == modelo, RelatoEmbedding.relato_id.in_(restrito_a)
    )
    dimensao = len(vetor)

    def _pares():
        for relato_id, dados in db.execute(stmt):
            candidato = _ler_vetor(dados)
            if len(candidato) != dimensao:
                continue
            similaridade = math.sumprod(vetor, candidato)
            if similaridade >= similaridade_minima:
                yield similaridade, relato_id

    melhores = heapq.nlargest(limite, _pares())
    return [(relato_id, similaridade) for similaridade, relato_id in melhores]


# --- Leitura de vetores para o modulo de relacionamentos (fase 8) ----------------------------------------


def vetor_do_relato(db: Session, relato_id: int, modelo: str) -> array | None:
    """Vetor (norma 1) do relato para o modelo; None se nao ha. Sem filtro de visibilidade.

    Uso exclusivo do worker e de comandos; nunca em rota.
    """
    dados = db.scalar(
        select(RelatoEmbedding.vetor).where(RelatoEmbedding.relato_id == relato_id, RelatoEmbedding.modelo == modelo)
    )
    return None if dados is None else _como_array(dados)


def ids_com_vetor(db: Session, modelo: str, apos_id: int, limite: int) -> list[int]:
    """Ids de relato com vetor do modelo, em ordem crescente, a partir de `apos_id` (exclusive)."""
    if limite < 1:
        raise ValueError("limite fora da faixa")
    return list(
        db.scalars(
            select(RelatoEmbedding.relato_id)
            .where(RelatoEmbedding.modelo == modelo, RelatoEmbedding.relato_id > apos_id)
            .order_by(RelatoEmbedding.relato_id)
            .limit(limite)
        )
    )
