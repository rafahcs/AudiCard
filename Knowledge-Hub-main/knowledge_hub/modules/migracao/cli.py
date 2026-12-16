"""Comando: python -m knowledge_hub.modules.migracao.cli importar --pasta ... --mapa ... [--dry-run]

Codigos de saida: 0 sucesso (conflitos e recusas sao informativos), 1 erro generico,
2 mapa invalido ou contas faltando, 3 divergencia de checksum.
"""

import argparse
import json
import logging
import os
import sys
from collections.abc import Callable
from pathlib import Path

from sqlalchemy.orm import Session

from knowledge_hub.bootstrap import registrar_extensoes
from knowledge_hub.modules.migracao import service

logger = logging.getLogger("knowledge_hub.migracao")

PASTA_PADRAO = "/dados/reports"  # montagens do servico `migracao` no docker-compose
MAPA_PADRAO = "/dados/mapa/mapa_relatores.json"

SAIDA_OK, SAIDA_ERRO, SAIDA_MAPA, SAIDA_CHECKSUM = 0, 1, 2, 3


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="migracao")
    sub = p.add_subparsers(dest="comando", required=True)
    imp = sub.add_parser("importar", help="importa os JSON do Audio-Transcriber")
    imp.add_argument("--pasta", type=Path, default=Path(PASTA_PADRAO))
    imp.add_argument("--mapa", type=Path, default=Path(MAPA_PADRAO))
    imp.add_argument("--dry-run", action="store_true")
    imp.add_argument("--relatorio-json", type=Path, default=None)
    return p


def _imprimir(rel: dict, dry_run: bool) -> None:
    modo = "SIMULACAO (nada foi gravado)" if dry_run else "EXECUCAO"
    print(f"Migracao dos JSON: {modo}")
    print(f"Arquivos lidos: {rel['arquivos_lidos']}")
    for acao, n in rel["contagem"].items():
        print(f"  {acao}: {n}")
    for acao, itens in rel["acoes"].items():
        if not itens:
            continue
        print(f"[{acao}]")
        for it in itens:
            extra = "".join(f" {k}={v}" for k, v in it.items() if k != "arquivo")
            print(f"  {it['arquivo']}{extra}")
    if rel["relatores_nao_mapeados"]:
        print("Relatores nao mapeados (relatos vao para o usuario legado):")
        for it in rel["relatores_nao_mapeados"]:
            print(f"  {it['relator']}: {it['arquivos']} arquivo(s)")
    if rel["mapa_diverge_do_dono"]:
        print(f"Arquivos cujo dono atual difere do mapa: {len(rel['mapa_diverge_do_dono'])}")
    for aviso in rel["avisos"]:
        print(f"AVISO: {aviso}")
    c = rel["checksums"]
    if c["iguais"]:
        print(f"Checksums SHA-256: iguais antes e depois ({c['conferidos']} arquivos).")
    else:
        print(f"ERRO: checksums divergentes em {len(c['divergentes'])} arquivo(s): {', '.join(c['divergentes'])}")


def executar_importar(args: argparse.Namespace, abrir_sessao: Callable[[], Session]) -> int:
    try:
        fuso = service.parse_fuso(os.environ.get("MIGRACAO_FUSO", service.FUSO_PADRAO))
    except service.FusoInvalido:
        print("Erro: MIGRACAO_FUSO invalido (use +HH:MM ou -HH:MM).", file=sys.stderr)
        return SAIDA_ERRO
    pasta: Path = args.pasta
    if not pasta.is_dir():
        print("Erro: pasta de origem inacessivel.", file=sys.stderr)
        return SAIDA_ERRO
    destino: Path | None = args.relatorio_json
    if destino is not None and (destino.resolve() == pasta.resolve() or pasta.resolve() in destino.resolve().parents):
        print("Erro: o relatorio nao pode ser gravado dentro da pasta de origem.", file=sys.stderr)
        return SAIDA_ERRO

    registrar_extensoes()
    db = abrir_sessao()
    try:
        try:
            rel = service.executar(db, pasta, args.mapa, fuso)
        except service.MapaInvalido as exc:
            db.rollback()
            print(f"Erro no mapa de relatores: {exc}. Nada foi gravado.", file=sys.stderr)
            return SAIDA_MAPA
        except service.ContasFaltando as exc:
            db.rollback()
            print(
                "Erro: o mapa aponta para contas que nao existem (cadastre-as e rode de novo). "
                f"Relatores sem conta: {', '.join(exc.relatores)}. Nada foi gravado.",
                file=sys.stderr,
            )
            return SAIDA_MAPA
        _imprimir(rel, args.dry_run)
        if destino is not None:
            with open(destino, "w", encoding="utf-8") as f:
                json.dump({"dry_run": args.dry_run, **rel}, f, ensure_ascii=False, indent=2)
        if not rel["checksums"]["iguais"]:
            db.rollback()
            print("Nada foi gravado: os arquivos de origem mudaram durante a execucao.", file=sys.stderr)
            return SAIDA_CHECKSUM
        if args.dry_run:
            db.rollback()
        else:
            db.commit()
        return SAIDA_OK
    except Exception as exc:  # noqa: BLE001 - qualquer outra falha: mensagem generica, sem traceback
        db.rollback()
        logger.error("migracao_falha tipo=%s", type(exc).__name__)
        print("Erro inesperado na migracao (detalhes omitidos). Nada foi gravado.", file=sys.stderr)
        return SAIDA_ERRO
    finally:
        db.close()


def main(argv: list[str] | None = None, *, abrir_sessao: Callable[[], Session] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s", stream=sys.stderr)
    args = _parser().parse_args(argv)
    if abrir_sessao is None:
        from knowledge_hub.core.db import SessionLocal

        abrir_sessao = SessionLocal
    return executar_importar(args, abrir_sessao)


if __name__ == "__main__":
    raise SystemExit(main())
