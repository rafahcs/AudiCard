"""Conecta o Audio-Transcriber ao Knowledge Hub: cria um token de API e o grava no .env.

Uso (da raiz ou de qualquer pasta):
    .\\.venv\\Scripts\\python.exe scripts\\conectar_knowledge_hub.py [--url http://127.0.0.1:8010]

Pede e-mail e senha (a senha por getpass). Nunca mostra senha, JWT nem token.
O .env é preservado byte a byte, exceto as linhas KNOWLEDGE_HUB_URL e KNOWLEDGE_HUB_TOKEN.
"""
from __future__ import annotations

import argparse
import getpass
import os
import re
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from services.knowledge_hub_client import (  # noqa: E402
    ErroDeConfiguracao,
    Transporte,
    validar_credencial,
    validar_url,
)

ENV_PADRAO = RAIZ / ".env"
URL_PADRAO = "http://127.0.0.1:8010"
NOME_DO_TOKEN = "Audio-Transcriber"
CHAVE_URL = "KNOWLEDGE_HUB_URL"
CHAVE_TOKEN = "KNOWLEDGE_HUB_TOKEN"
TAMANHO_PREFIXO = len("khub_") + 8  # prefixo público do token, igual ao guardado pelo Knowledge Hub

_BOM = b"\xef\xbb\xbf"
_LINHA_RE = re.compile(rb"^[ \t]*(?:export[ \t]+)?(KNOWLEDGE_HUB_(?:URL|TOKEN))[ \t]*=(.*?)(\r\n|\n|\r)?$", re.I | re.S)


@dataclass
class Resultado:
    sucesso: bool
    mensagens: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- .env

def _linhas(dados: bytes) -> list[bytes]:
    return dados.splitlines(keepends=True)  # em bytes, só separa em \n, \r\n e \r


def _casar(linha: bytes) -> tuple[str, bytes] | None:
    m = _LINHA_RE.match(linha[len(_BOM):] if linha.startswith(_BOM) else linha)
    return (m.group(1).decode("ascii").upper(), m.group(2)) if m else None


def _valor(bruto: bytes) -> str:
    v = bruto.decode("utf-8", errors="replace").strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
        return v[1:-1]
    return v.split(" #")[0].strip()


def ler_valores(env: Path) -> dict[str, str]:
    """Valores atuais das duas chaves (a última ocorrência vale, como no pydantic-settings)."""
    try:
        dados = env.read_bytes()
    except FileNotFoundError:
        return {}
    achados: dict[str, str] = {}
    for linha in _linhas(dados):
        c = _casar(linha)
        if c:
            achados[c[0]] = _valor(c[1])
    return achados


def gravar_env(env: Path, valores: dict[str, str]) -> None:
    """Troca ou acrescenta só as chaves de `valores`; o restante do arquivo fica byte a byte igual.

    Escreve num temporário na mesma pasta e troca com os.replace; o temporário é apagado em caso de falha.
    """
    try:
        original = env.read_bytes()
    except FileNotFoundError:
        original = b""
    linhas = _linhas(original)
    fim = next((m.group(1) for m in (re.search(rb"(\r\n|\n|\r)$", x) for x in linhas) if m), b"\n")
    restantes = dict(valores)
    novas: list[bytes] = []
    for i, linha in enumerate(linhas):
        c = _casar(linha)
        if c is None or c[0] not in valores:
            novas.append(linha)
            continue
        restantes.pop(c[0], None)
        eol = re.search(rb"(\r\n|\n|\r)$", linha)
        prefixo = _BOM if i == 0 and linha.startswith(_BOM) else b""
        novas.append(prefixo + f"{c[0]}={valores[c[0]]}".encode("utf-8") + (eol.group(1) if eol else b""))
    if restantes:
        if novas and not re.search(rb"(\r\n|\n|\r)$", novas[-1]):
            novas[-1] += fim
        for chave, valor in restantes.items():
            novas.append(f"{chave}={valor}".encode("utf-8") + fim)
    fd, nome_tmp = tempfile.mkstemp(dir=str(env.parent), prefix=".env.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(b"".join(novas))
            f.flush()
            os.fsync(f.fileno())
        os.replace(nome_tmp, env)
    except BaseException:
        try:
            os.unlink(nome_tmp)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------- Knowledge Hub

def _revogar(t: Transporte, jwt: str, token_id: int) -> bool:
    return t.chamar("DELETE", f"/api/v1/tokens-api/{token_id}", bearer=jwt).status == 204


def _revogar_antigo(t: Transporte, jwt: str, antigo: str, msgs: list[str]) -> None:
    aviso = "O token antigo não foi revogado; revogue-o no Knowledge Hub."
    try:
        validar_credencial(antigo)
    except ErroDeConfiguracao:
        msgs.append("O .env tinha um token antigo inválido; nada a revogar.")
        return
    lista = t.chamar("GET", "/api/v1/tokens-api", bearer=jwt)
    if lista.status != 200 or not isinstance(lista.dados, list):
        msgs.append("Não consegui consultar os tokens da conta. " + aviso)
        return
    prefixo = antigo[:TAMANHO_PREFIXO]
    achado = [
        x for x in lista.dados
        if isinstance(x, dict) and x.get("prefixo") == prefixo and isinstance(x.get("id"), int)
    ]
    if not achado:
        msgs.append("O token antigo é de outra conta ou já não existe, então não foi revogado. " + aviso)
    elif achado[0].get("revogado_em"):
        return  # já estava revogado
    elif not _revogar(t, jwt, achado[0]["id"]):
        msgs.append("A conexão foi feita, mas a revogação do token antigo falhou. " + aviso)


def conectar(url: str, email: str, senha: str, env: Path = ENV_PADRAO) -> Resultado:
    msgs: list[str] = []

    def erro(texto: str) -> Resultado:
        return Resultado(False, msgs + [texto])

    try:
        t = Transporte(url)
        base = validar_url(url)
    except ErroDeConfiguracao as e:
        return erro(str(e))
    if not email.strip() or not senha:
        return erro("Informe e-mail e senha.")
    try:
        r = t.chamar("POST", "/api/v1/auth/login", corpo={"email": email.strip(), "senha": senha})
        if r.status is None or r.status >= 500:
            return erro("Knowledge Hub indisponível. Nada foi alterado.")
        if r.status == 401:
            return erro("E-mail ou senha incorretos. Nada foi alterado.")
        if r.status != 200 or not isinstance(r.dados, dict) or not isinstance(r.dados.get("access_token"), str):
            return erro("Não foi possível entrar no Knowledge Hub. Nada foi alterado.")
        jwt = r.dados["access_token"]
        validar_credencial(jwt)

        eu = t.chamar("GET", "/api/v1/usuarios/me", bearer=jwt)
        if eu.status != 200 or not isinstance(eu.dados, dict) or not isinstance(eu.dados.get("nome"), str):
            return erro("Não foi possível consultar a conta no Knowledge Hub. Nada foi alterado.")
        nome = "".join(c for c in eu.dados["nome"] if c.isprintable())[:120]

        antigo = ler_valores(env).get(CHAVE_TOKEN, "")
        c = t.chamar("POST", "/api/v1/tokens-api", bearer=jwt, corpo={"nome": NOME_DO_TOKEN})
        if c.status == 409:
            return erro("Limite de tokens da conta atingido. Revogue algum no Knowledge Hub. Nada foi alterado.")
        if (
            c.status != 201 or not isinstance(c.dados, dict)
            or not isinstance(c.dados.get("token"), str) or not isinstance(c.dados.get("id"), int)
        ):
            return erro("Não foi possível criar o token no Knowledge Hub. Nada foi alterado.")
        novo, novo_id = c.dados["token"], c.dados["id"]

        try:
            validar_credencial(novo)
            gravar_env(env, {CHAVE_URL: base, CHAVE_TOKEN: novo})
        except (ErroDeConfiguracao, OSError):
            if _revogar(t, jwt, novo_id):
                return erro("Não foi possível gravar o .env; o token criado foi revogado. Nada foi alterado.")
            return erro(
                f"Não foi possível gravar o .env, e o token criado (id {novo_id}) não foi revogado; "
                "revogue-o no Knowledge Hub."
            )

        msgs.append(f"Conectado como {nome}.")
        if antigo and antigo != novo:
            _revogar_antigo(t, jwt, antigo, msgs)
        msgs.append("Reinicie o Audio-Transcriber para usar a nova conexão.")
        return Resultado(True, msgs)
    except ErroDeConfiguracao:
        return erro("Resposta inesperada do Knowledge Hub. Nada foi alterado.")


def main(argv: list[str] | None = None, ler_email=input, ler_senha=getpass.getpass, saida=print, env: Path = ENV_PADRAO) -> int:
    ap = argparse.ArgumentParser(description="Conecta o Audio-Transcriber ao Knowledge Hub.")
    ap.add_argument("--url", default=None, help=f"URL do Knowledge Hub (padrão: a do .env ou {URL_PADRAO})")
    args = ap.parse_args(argv)
    try:
        url = args.url or ler_valores(env).get(CHAVE_URL) or URL_PADRAO
        email = ler_email("E-mail do Knowledge Hub: ")
        senha = ler_senha("Senha (não aparece na tela): ")
        res = conectar(url, email, senha, env)
    except (KeyboardInterrupt, EOFError):
        saida("Cancelado. Nada foi alterado.")
        return 130
    except Exception:  # noqa: BLE001 - sem traceback: ele poderia expor dados sensíveis
        saida("Erro inesperado. Verifique o .env e tente de novo.")
        return 1
    for m in res.mensagens:
        saida(m)
    return 0 if res.sucesso else 1


if __name__ == "__main__":
    sys.exit(main())
