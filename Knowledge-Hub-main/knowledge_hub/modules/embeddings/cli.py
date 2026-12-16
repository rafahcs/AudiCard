"""Comando: python -m knowledge_hub.modules.embeddings.cli <situacao|reindexar|reprocessar-falhas>

Codigos de saida: 0 sucesso, 1 erro de execucao, 2 configuracao invalida (ou uso incorreto).
A saida tem so numeros e ids: nunca titulo ou texto de relato.
"""

import argparse
import logging
import sys
from collections.abc import Callable

from pydantic import ValidationError
from sqlalchemy.orm import Session

from knowledge_hub.core import fila
from knowledge_hub.modules.embeddings import service
from knowledge_hub.modules.embeddings.config import EmbeddingSettings
from knowledge_hub.modules.relatos.service import EVENTO_TEXTO_ALTERADO

logger = logging.getLogger("knowledge_hub.embeddings")

SAIDA_OK, SAIDA_ERRO, SAIDA_CONFIG = 0, 1, 2


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="embeddings")
    sub = p.add_subparsers(dest="comando", required=True)
    sub.add_parser("situacao", help="contagens de relatos, embeddings e jobs (so numeros e ids)")
    rei = sub.add_parser("reindexar", help="enfileira relatos para (re)indexar")
    rei.add_argument("--todos", action="store_true", help="todos os relatos, nao so os sem embedding atual")
    rei.add_argument(
        "--forcar",
        action="store_true",
        help="com --todos: recalcula mesmo com texto igual (ex.: o modelo foi atualizado com `ollama pull`)",
    )
    rei.add_argument("--dry-run", action="store_true", help="so diz quantos enfileiraria")
    sub.add_parser("reprocessar-falhas", help="jobs que falharam voltam a pendente com tentativas = 0")
    return p


def _situacao(db: Session, config: EmbeddingSettings) -> int:
    s = service.situacao(db, config)
    print(f"Modelo configurado: {s['modelo']}")
    print(f"Relatos: {s['relatos']}")
    print(f"  com embedding do modelo atual: {s['modelo_atual']}")
    print(f"  com embedding de outro modelo: {s['outro_modelo']}")
    print(f"  sem embedding: {s['sem_embedding']}")
    print(f"  truncados (texto maior que o contexto): {s['truncados']}")
    print("Jobs por estado:")
    for estado, n in s["jobs"].items():
        print(f"  {estado}: {n}")
    if s["falhas"]:
        print("Falhas recentes (job, relato, erro):")
        for job_id, relato_id, erro in s["falhas"]:
            print(f"  job={job_id} relato={relato_id} erro={erro or '-'}")
    return SAIDA_OK


def _reindexar(db: Session, config: EmbeddingSettings, args: argparse.Namespace) -> int:
    examinados, enfileirados = service.reindexar(
        db, config, todos=args.todos, forcar=args.forcar, dry_run=args.dry_run
    )
    if args.dry_run:
        print("SIMULACAO (nada foi gravado)")
        print(f"Relatos examinados: {examinados}")
        print(f"Enfileiraria: {enfileirados}")
    else:
        print(f"Relatos examinados: {examinados}")
        print(f"Jobs enfileirados: {enfileirados}")
    return SAIDA_OK


def _reprocessar(db: Session) -> int:
    n = fila.reprocessar_falhas(db, EVENTO_TEXTO_ALTERADO)
    db.commit()
    print(f"Jobs devolvidos a pendente: {n}")
    return SAIDA_OK


def main(argv: list[str] | None = None, *, abrir_sessao: Callable[[], Session] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s", stream=sys.stderr)
    parser = _parser()
    args = parser.parse_args(argv)
    if args.comando == "reindexar" and args.forcar and not args.todos:
        parser.error("--forcar so vale junto com --todos")  # sai com codigo 2
    try:
        config = EmbeddingSettings()
    except ValidationError as exc:
        campos = sorted({".".join(map(str, e["loc"])) or "geral" for e in exc.errors()})
        print(f"Erro: configuracao invalida (campos: {', '.join(campos)}).", file=sys.stderr)
        return SAIDA_CONFIG
    if abrir_sessao is None:
        from knowledge_hub.core.db import SessionLocal

        abrir_sessao = SessionLocal
    db = None
    try:
        db = abrir_sessao()
        if args.comando == "situacao":
            return _situacao(db, config)
        if args.comando == "reindexar":
            return _reindexar(db, config, args)
        return _reprocessar(db)
    except Exception as exc:  # noqa: BLE001 - mensagem generica, sem traceback nem dados
        if db is not None:
            db.rollback()
        logger.error("embeddings_cli_falha tipo=%s", type(exc).__name__)
        print("Erro inesperado (detalhes omitidos).", file=sys.stderr)
        return SAIDA_ERRO
    finally:
        if db is not None:
            db.close()


if __name__ == "__main__":
    raise SystemExit(main())
