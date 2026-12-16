"""Comando: python -m knowledge_hub.modules.identidade.cli criar-admin --email X --nome Y [--senha-stdin]

A senha vem de `getpass` ou, com `--senha-stdin`, da entrada padrao; nunca de argumento nem de
variavel de ambiente. A saida nunca contem a senha.
Codigos de saida: 0 sucesso, 1 erro de execucao (inclui e-mail ja cadastrado), 2 configuracao ou
dados invalidos (inclui uso incorreto).
"""

import argparse
import getpass
import logging
import sys
from collections.abc import Callable

from pydantic import ValidationError
from sqlalchemy.orm import Session

from knowledge_hub.core.config import AuthSettings
from knowledge_hub.modules.identidade import service
from knowledge_hub.modules.identidade.schemas import CadastroIn

logger = logging.getLogger("knowledge_hub.identidade")

SAIDA_OK, SAIDA_ERRO, SAIDA_INVALIDO = 0, 1, 2


class _Parser(argparse.ArgumentParser):
    """Nao ecoa os argumentos recebidos no erro de uso: alguem pode ter passado a senha por engano."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, allow_abbrev=False, **kwargs)

    def error(self, message: str):  # noqa: ARG002 - a mensagem pode conter o valor recebido
        self.print_usage(sys.stderr)
        print("Erro: argumentos invalidos (a senha so e aceita por getpass ou --senha-stdin).", file=sys.stderr)
        raise SystemExit(SAIDA_INVALIDO)


def _parser() -> argparse.ArgumentParser:
    p = _Parser(prog="identidade")
    sub = p.add_subparsers(dest="comando", required=True, parser_class=_Parser)
    ad = sub.add_parser("criar-admin", help="cria um administrador (conta nova)")
    ad.add_argument("--email", required=True)
    ad.add_argument("--nome", required=True)
    ad.add_argument("--senha-stdin", action="store_true", help="le a senha da entrada padrao")
    return p


def _ler_senha(args: argparse.Namespace) -> str:
    if args.senha_stdin:
        linha = sys.stdin.readline()
        return linha[:-1] if linha.endswith("\n") else linha
    senha = getpass.getpass("Senha: ")
    if getpass.getpass("Repita a senha: ") != senha:
        raise ValueError("as senhas nao conferem")
    return senha


def _criar_admin(db: Session, settings: AuthSettings, args: argparse.Namespace) -> int:
    try:
        senha = _ler_senha(args)
    except ValueError:
        print("Erro: as senhas nao conferem.", file=sys.stderr)
        return SAIDA_INVALIDO
    try:
        dados = CadastroIn(email=args.email, nome=args.nome, senha=senha)
    except ValidationError as exc:
        campos = sorted({str(e["loc"][0]) if e["loc"] else "geral" for e in exc.errors()})
        print(f"Erro: dados invalidos (campos: {', '.join(campos)}).", file=sys.stderr)
        return SAIDA_INVALIDO
    try:
        usuario = service.criar_usuario(
            db, settings, email=dados.email, nome=dados.nome, senha=senha, papel="admin"
        )
    except service.EmailJaCadastrado:
        print("Erro: e-mail ja cadastrado; nada foi alterado.", file=sys.stderr)
        return SAIDA_ERRO
    except service.EmailReservado:
        print("Erro: dominio de e-mail reservado.", file=sys.stderr)
        return SAIDA_INVALIDO
    db.commit()
    logger.info("usuario_criado usuario_id=%s papel=admin por=cli", usuario.id)
    print(f"Administrador criado (id {usuario.id}).")
    return SAIDA_OK


def main(argv: list[str] | None = None, *, abrir_sessao: Callable[[], Session] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s", stream=sys.stderr)
    args = _parser().parse_args(argv)
    try:
        settings = AuthSettings()  # type: ignore[call-arg]
    except ValidationError as exc:
        campos = sorted({".".join(map(str, e["loc"])) or "geral" for e in exc.errors()})
        print(f"Erro: configuracao invalida (campos: {', '.join(campos)}).", file=sys.stderr)
        return SAIDA_INVALIDO
    if abrir_sessao is None:
        from knowledge_hub.core.db import SessionLocal

        abrir_sessao = SessionLocal
    db = None
    try:
        db = abrir_sessao()
        return _criar_admin(db, settings, args)
    except Exception as exc:  # noqa: BLE001 - mensagem generica, sem traceback nem dados
        if db is not None:
            db.rollback()
        logger.error("identidade_cli_falha tipo=%s", type(exc).__name__)
        print("Erro inesperado (detalhes omitidos).", file=sys.stderr)
        return SAIDA_ERRO
    finally:
        if db is not None:
            db.close()


if __name__ == "__main__":
    raise SystemExit(main())
