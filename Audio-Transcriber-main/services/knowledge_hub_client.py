"""Cliente REST do Knowledge Hub (fase 9).

Regras de segurança:
- só `http://` em 127.0.0.1, localhost ou ::1; sem usuário/senha, query ou fragmento;
- sem proxy do ambiente, sem redirecionamento, com tempo limite;
- token, senha e JWT nunca aparecem em mensagem, exceção, repr ou log (o log só leva evento e código HTTP).
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Mapping
from urllib.parse import urlsplit

import requests

logger = logging.getLogger(__name__)

TEMPO_LIMITE = (3, 15)  # (conectar, ler), em segundos
PREFIXO_CHAVE = "audio-transcriber:"
_HOSTS_PERMITIDOS = {"127.0.0.1", "localhost", "::1"}
_CREDENCIAL_RE = re.compile(r"[\x21-\x7e]+")  # ASCII visível, sem espaço nem quebra de linha
_NOME_ARQUIVO_RE = re.compile(r"[A-Za-z0-9._:-]{1,%d}" % (120 - len(PREFIXO_CHAVE)))
_VISIBILIDADES = ("privado", "colecao", "publico")
_TITULO_MAX = 80  # mesma regra M4 da fase 4 (titulo_de do Knowledge Hub)

MSG_CRIADO = "Relato enviado ao Knowledge Hub."
MSG_REPETIDO = "Este relato já tinha sido enviado. Para corrigir, edite no Knowledge Hub."
MSG_RECUSADO = "O Knowledge Hub recusou o token. Conecte de novo."
MSG_INVALIDO = "O Knowledge Hub não aceitou os dados do relato. Confira o texto e a URL."
MSG_INDISPONIVEL = "Knowledge Hub indisponível. O relato continua salvo neste computador; tente de novo."
MSG_OUTRO = "Não foi possível enviar o relato."
MSG_SEM_ARQUIVO = "Não foi possível identificar o arquivo deste relato; ele não foi enviado."
MSG_VAZIO = "O relato está vazio; não há o que enviar."
MSG_VISIBILIDADE = "Visibilidade inválida; o relato não foi enviado."


class ErroDeConfiguracao(Exception):
    """URL ou credencial inválidas. A mensagem nunca contém o valor recusado."""


def validar_url(url: Any) -> str:
    """Devolve a URL-base (sem barra final) ou levanta ErroDeConfiguracao, antes de qualquer chamada."""
    erro = ErroDeConfiguracao("URL do Knowledge Hub inválida: use http://127.0.0.1:<porta>, sem usuário, senha, query ou fragmento.")
    if not isinstance(url, str):
        raise erro
    url = url.strip()
    if not url or any(ord(c) < 0x21 or ord(c) > 0x7E for c in url) or "\\" in url or "?" in url or "#" in url:
        raise erro
    try:
        partes = urlsplit(url)
        porta = partes.port
        host = partes.hostname
    except ValueError:
        raise erro from None
    if (
        partes.scheme != "http"
        or host not in _HOSTS_PERMITIDOS
        or "@" in partes.netloc
        or partes.netloc.endswith(":")
        or (porta is not None and not 1 <= porta <= 65535)
        or partes.path not in ("", "/")
        or partes.query
        or partes.fragment
    ):
        raise erro
    return f"http://{partes.netloc}"


def validar_credencial(valor: Any) -> str:
    """Token ou JWT que cabe num cabeçalho HTTP; senão, erro de configuração sem eco do valor."""
    if not isinstance(valor, str) or not _CREDENCIAL_RE.fullmatch(valor):
        raise ErroDeConfiguracao("Token com caracteres inválidos ou vazio.")
    return valor


@dataclass(frozen=True)
class Resposta:
    status: int | None  # None: sem conexão, tempo esgotado ou falha de transporte
    dados: Any = None  # JSON decodificado, ou None se não for JSON


class Transporte:
    """Chamadas HTTP com a política de segurança do item 5.1. Nunca levanta erro de rede."""

    def __init__(self, url: Any):
        self._base = validar_url(url)
        self._sessao = requests.Session()
        self._sessao.trust_env = False

    def __repr__(self) -> str:
        return "Transporte()"

    def chamar(self, metodo: str, caminho: str, *, bearer: str | None = None, corpo: Any = None) -> Resposta:
        cabecalhos = {"Accept": "application/json"}
        if bearer is not None:
            cabecalhos["Authorization"] = "Bearer " + validar_credencial(bearer)
        try:
            r = self._sessao.request(
                metodo, self._base + caminho, headers=cabecalhos, json=corpo,
                timeout=TEMPO_LIMITE, allow_redirects=False,
            )
        except Exception:  # noqa: BLE001 - nada da exceção (que pode citar URL ou cabeçalhos) sai daqui
            logger.warning("knowledge_hub_sem_resposta")
            return Resposta(None)
        try:
            status = r.status_code
            try:
                dados = r.json()
            except (ValueError, RecursionError):
                dados = None
        finally:
            r.close()
        logger.info("knowledge_hub_resposta status=%s", status)
        return Resposta(status, dados)


@dataclass(frozen=True)
class ResultadoEnvio:
    sucesso: bool
    repetido: bool
    mensagem: str


@dataclass(frozen=True)
class ResultadoConta:
    estado: str  # "conectado", "recusado" ou "indisponivel"
    nome: str | None
    mensagem: str


def titulo_de(texto: str) -> str:
    """Primeiros 80 caracteres, cortados no último espaço, com reticências quando cortado (M4)."""
    t = " ".join(texto.split())
    if len(t) <= _TITULO_MAX:
        return t
    corte = t[:_TITULO_MAX]
    if t[_TITULO_MAX] != " ":
        i = corte.rfind(" ")
        if i > 0:
            corte = corte[:i]
    return corte.rstrip() + "…"


def chave_externa_de(arquivo: Any) -> str | None:
    """`audio-transcriber:<nome>` com só o nome do arquivo (aceita `\\` e `/`); None se não houver nome válido."""
    if not isinstance(arquivo, str):
        return None
    nome = re.split(r"[\\/]", arquivo.strip())[-1]
    if not _NOME_ARQUIVO_RE.fullmatch(nome) or not nome.strip("."):
        return None
    return PREFIXO_CHAVE + nome


def ocorrido_em_de(data: Any) -> str | None:
    """ISO 8601 com fuso: `data` sem fuso recebe o fuso local da máquina; ausente ou inválida, None."""
    if not isinstance(data, str) or not data.strip():
        return None
    try:
        momento = datetime.fromisoformat(data.strip())
        if momento.tzinfo is None:
            momento = momento.astimezone()
        return momento.isoformat()
    except (ValueError, OverflowError, OSError):
        return None


def _metadados_de(relato: Mapping[str, Any], nome_arquivo: str) -> dict[str, str]:
    limites = {"relator": 200, "prioridade": 50, "origem": 50, "url": 1000, "resposta_dev": 1000}
    meta: dict[str, str] = {}
    for campo, limite in limites.items():
        valor = relato.get(campo)
        if isinstance(valor, str) and valor.strip():
            meta[campo] = valor[:limite]
    meta["arquivo"] = nome_arquivo
    meta["status"] = "Corrigido"
    return meta


class KnowledgeHubClient:
    def __init__(self, url: Any, token: Any):
        self._transporte = Transporte(url)
        self._token = validar_credencial(token.get_secret_value() if hasattr(token, "get_secret_value") else token)

    def __repr__(self) -> str:
        return "KnowledgeHubClient()"

    @classmethod
    def de_configuracao(cls, settings: Any = None) -> "KnowledgeHubClient":
        """Cria o cliente a partir de `config.settings`; ErroDeConfiguracao se URL ou token forem inválidos."""
        if settings is None:
            from config.settings import settings as padrao

            settings = padrao
        return cls(settings.knowledge_hub_url, settings.knowledge_hub_token)

    def conta(self) -> ResultadoConta:
        r = self._transporte.chamar("GET", "/api/v1/usuarios/me", bearer=self._token)
        if r.status == 200 and isinstance(r.dados, dict) and isinstance(r.dados.get("nome"), str):
            nome = "".join(c for c in r.dados["nome"] if c.isprintable())[:120].strip()
            if nome:
                return ResultadoConta("conectado", nome, f"Conectado como {nome}.")
        if r.status == 401:
            return ResultadoConta("recusado", None, MSG_RECUSADO)
        return ResultadoConta("indisponivel", None, MSG_INDISPONIVEL)

    def enviar(self, relato: Mapping[str, Any], visibilidade: str = "privado") -> ResultadoEnvio:
        def falha(msg: str) -> ResultadoEnvio:
            return ResultadoEnvio(False, False, msg)

        if visibilidade not in _VISIBILIDADES:
            return falha(MSG_VISIBILIDADE)
        texto = relato.get("relato")
        if not isinstance(texto, str) or not texto.strip():
            return falha(MSG_VAZIO)
        chave = chave_externa_de(relato.get("file"))
        if chave is None:
            return falha(MSG_SEM_ARQUIVO)
        corpo: dict[str, Any] = {
            "titulo": titulo_de(texto),
            "conteudo": texto,
            "visibilidade": visibilidade,
            "chave_externa": chave,
            "metadados": _metadados_de(relato, chave[len(PREFIXO_CHAVE):]),
        }
        ocorrido = ocorrido_em_de(relato.get("data"))
        if ocorrido is not None:
            corpo["ocorrido_em"] = ocorrido

        r = self._transporte.chamar("POST", "/api/v1/relatos", bearer=self._token, corpo=corpo)
        if r.status in (200, 201):
            if not (isinstance(r.dados, dict) and isinstance(r.dados.get("id"), int)):
                return falha(MSG_OUTRO)
            if r.status == 201:
                return ResultadoEnvio(True, False, MSG_CRIADO)
            return ResultadoEnvio(True, True, MSG_REPETIDO)
        if r.status == 401:
            return falha(MSG_RECUSADO)
        if r.status == 422:
            return falha(MSG_INVALIDO)
        if r.status is None or r.status >= 500:  # 503 de disputa na mesma chave também cai aqui
            return falha(MSG_INDISPONIVEL)
        return falha(MSG_OUTRO)
