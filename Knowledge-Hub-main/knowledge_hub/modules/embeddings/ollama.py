"""Cliente do Ollama local para embeddings (fase 6, secao 5.2 e 5.3).

So biblioteca padrao. O proxy do sistema e ignorado (`ProxyHandler({})`) e redirecionamentos sao
erro: o texto do relato nunca passa por proxy corporativo nem por outro destino que o configurado.
Mensagens de excecao nunca carregam texto de relato, URL ou resposta do servidor.
"""

import http.client
import json
import math
import socket
import sys
import urllib.error
import urllib.request
from array import array
from dataclasses import dataclass
from typing import Protocol

from knowledge_hub.core.fila import ServicoIndisponivel
from knowledge_hub.modules.embeddings.config import EmbeddingSettings

RESPOSTA_MAX_BYTES = 8 * 1024 * 1024


class OllamaIndisponivel(ServicoIndisponivel):
    """Conexao recusada, DNS, tempo esgotado ou HTTP 5xx: nao conta tentativa."""

    def __init__(self, codigo: str = "indisponivel", aviso: str | None = None) -> None:
        super().__init__("OllamaIndisponivel", aviso)
        self.codigo = codigo


class ModeloAusente(OllamaIndisponivel):
    """HTTP 404 informando que o modelo nao existe no Ollama: igual a indisponivel, com aviso proprio."""

    def __init__(self, modelo: str) -> None:
        super().__init__("modelo_ausente", f"modelo {modelo} ausente no Ollama; rode `ollama pull {modelo}`")
        self.motivo = "ModeloAusente"


class OllamaRespostaInvalida(Exception):
    """Resposta inaceitavel (JSON, quantidade, dimensao, NaN, norma zero, 4xx, 3xx): conta tentativa."""

    def __init__(self, codigo: str) -> None:
        super().__init__(codigo)
        self.codigo = codigo


@dataclass(frozen=True)
class Resultado:
    vetor: bytes  # float32 little-endian, norma 1
    dimensao: int
    tokens: int | None
    truncado: bool


class GeradorEmbeddings(Protocol):
    def gerar(self, texto: str) -> Resultado: ...


def empacotar(valores: list[float]) -> bytes:
    """Lista de floats -> bytes float32 little-endian."""
    dados = array("f", valores)
    if sys.byteorder == "big":
        dados.byteswap()
    return dados.tobytes()


def desempacotar(dados: bytes) -> list[float]:
    """bytes float32 little-endian -> lista de floats."""
    valores = array("f")
    valores.frombytes(dados)
    if sys.byteorder == "big":
        valores.byteswap()
    return valores.tolist()


def normalizar(valores: list[float]) -> list[float]:
    """Divide pela norma euclidiana. Levanta ValueError se a norma for zero ou nao finita."""
    norma = math.hypot(*valores)  # hypot evita estouro em valores muito grandes
    if not math.isfinite(norma) or norma <= 0:
        raise ValueError("norma")
    return [v / norma for v in valores]


class _SemRedirecionamento(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None  # o 3xx vira HTTPError


class OllamaGerador:
    def __init__(self, config: EmbeddingSettings) -> None:
        self._config = config
        self._url = f"{config.ollama_base_url.rstrip('/')}/api/embed"
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _SemRedirecionamento)

    def gerar(self, texto: str) -> Resultado:
        corpo = json.dumps(
            {"model": self._config.embedding_model, "input": texto, "truncate": True}
        ).encode("utf-8")
        pedido = urllib.request.Request(
            self._url, data=corpo, headers={"Content-Type": "application/json"}, method="POST"
        )
        try:
            with self._opener.open(pedido, timeout=self._config.ollama_timeout) as resposta:
                bruto = resposta.read(RESPOSTA_MAX_BYTES + 1)
        except urllib.error.HTTPError as exc:
            raise self._classificar_http(exc) from None
        except (urllib.error.URLError, socket.timeout, http.client.HTTPException, OSError):
            raise OllamaIndisponivel() from None
        if len(bruto) > RESPOSTA_MAX_BYTES:
            raise OllamaRespostaInvalida("resposta_grande")
        return self._interpretar(bruto)

    def _classificar_http(self, exc: urllib.error.HTTPError) -> Exception:
        codigo = exc.code
        try:
            if codigo >= 500:
                return OllamaIndisponivel(f"http_{codigo}")
            if codigo == 404:
                try:
                    erro = str(json.loads(exc.read(65536)).get("error", "")).lower()
                except (ValueError, AttributeError, OSError):
                    erro = ""
                if "not found" in erro:
                    return ModeloAusente(self._config.embedding_model)
            return OllamaRespostaInvalida(f"http_{codigo}")
        finally:
            exc.close()

    def _interpretar(self, bruto: bytes) -> Resultado:
        try:
            dados = json.loads(bruto)
        except (ValueError, UnicodeDecodeError):
            raise OllamaRespostaInvalida("json") from None
        vetores = dados.get("embeddings") if isinstance(dados, dict) else None
        if not isinstance(vetores, list) or len(vetores) != 1 or not isinstance(vetores[0], list):
            raise OllamaRespostaInvalida("quantidade")
        valores = vetores[0]
        if len(valores) != self._config.embedding_dimensao:
            raise OllamaRespostaInvalida("dimensao")
        for v in valores:
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                raise OllamaRespostaInvalida("valor")
        try:
            vetor = normalizar([float(v) for v in valores])
        except ValueError:
            raise OllamaRespostaInvalida("norma") from None
        tokens = dados.get("prompt_eval_count")
        tokens = tokens if isinstance(tokens, int) and not isinstance(tokens, bool) and tokens >= 0 else None
        truncado = tokens is not None and tokens >= self._config.embedding_contexto
        return Resultado(empacotar(vetor), len(vetor), tokens, truncado)
