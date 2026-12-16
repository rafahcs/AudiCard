"""Comando: python -m knowledge_hub.modules.relacionamentos.cli <situacao|gerar>

Codigos de saida: 0 sucesso, 1 erro de execucao, 2 configuracao invalida (ou uso incorreto).
A saida tem so numeros: nunca titulo ou texto de relato.
"""

import argparse
import logging
import sys
from collections.abc import Callable

from pydantic import ValidationError
from sqlalchemy.orm import Session

from knowledge_hub.modules.embeddings.config import EmbeddingSettings
from knowledge_hub.modules.relacionamentos import service

logger = logging.getLogger("knowledge_hub.relacionamentos")

SAIDA_OK, SAIDA_ERRO, SAIDA_CONFIG = 0, 1, 2


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="relacionamentos")
    sub = p.add_subparsers(dest="comando", required=True)
    sub.add_parser("situacao", help="contagens de sugestoes, relacionamentos e jobs (so numeros)")
    ger = sub.add_parser("gerar", help="enfileira a geracao de sugestoes")
    ger.add_argument("--todos", action="store_true", required=True, help="todo relato com vetor")
    ger.add_argument("--dry-run", action="store_true", help="so diz quantos enfileiraria")
    return p


def _situacao(db: Session) -> int:
    s = service.situacao(db)
    print("Sugestoes por estado:")
    for estado, n in s["sugestoes"].items():
        print(f"  {estado}: {n}")
    print(f"Relacionamentos: {s['relacionamentos']}")
    print("Jobs de sugestao por estado:")
    for estado, n in s["jobs"].items():
        print(f"  {estado}: {n}")
    return SAIDA_OK


def _gerar(db: Session, modelo: str, args: argparse.Namespace) -> int:
    examinados, enfileirados = service.gerar_todos(db, modelo, dry_run=args.dry_run)
    if args.dry_run:
        print("SIMULACAO (nada foi gravado)")
        print(f"Relatos com vetor: {examinados}")
        print(f"Enfileiraria: {enfileirados}")
    else:
        print(f"Relatos com vetor: {examinados}")
        print(f"Jobs enfileirados: {enfileirados}")
    return SAIDA_OK


def main(argv: list[str] | None = None, *, abrir_sessao: Callable[[], Session] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s", stream=sys.stderr)
    args = _parser().parse_args(argv)
    try:
        modelo = EmbeddingSettings().embedding_model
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
            return _situacao(db)
        return _gerar(db, modelo, args)
    except Exception as exc:  # noqa: BLE001 - mensagem generica, sem traceback nem dados
        if db is not None:
            db.rollback()
        logger.error("relacionamentos_cli_falha tipo=%s", type(exc).__name__)
        print("Erro inesperado (detalhes omitidos).", file=sys.stderr)
        return SAIDA_ERRO
    finally:
        if db is not None:
            db.close()


if __name__ == "__main__":
    raise SystemExit(main())
