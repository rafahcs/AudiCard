import json
import math
import random
import socket
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from sqlalchemy import text

from knowledge_hub.modules.embeddings.config import EmbeddingSettings
from knowledge_hub.modules.embeddings.ollama import Resultado, empacotar, normalizar

SEGREDO = "Texto secreto do relato ZXCVB"


def config_local(porta: int | None = None, **kw) -> EmbeddingSettings:
    url = f"http://127.0.0.1:{porta}" if porta else "http://127.0.0.1:1"
    return EmbeddingSettings(ollama_base_url=url, **kw)


class GeradorFalso:
    """Gerador deterministico (vetor derivado do texto) que registra as chamadas."""

    def __init__(self, dimensao: int = 1024, tokens: int | None = 10, truncado: bool = False) -> None:
        self.dimensao = dimensao
        self.tokens = tokens
        self.truncado = truncado
        self.chamadas: list[str] = []
        self.ao_gerar = None  # callback chamado no meio da geracao
        self.erro: Exception | None = None

    def gerar(self, texto: str) -> Resultado:
        self.chamadas.append(texto)
        if self.ao_gerar:
            self.ao_gerar()
        if self.erro:
            raise self.erro
        rng = random.Random(texto)
        bruto = [rng.uniform(-1, 1) for _ in range(self.dimensao)]
        return Resultado(empacotar(normalizar(bruto)), self.dimensao, self.tokens, self.truncado)


@pytest.fixture
def gerador():
    return GeradorFalso()


@dataclass
class ServidorOllama:
    porta: int
    status: int = 200
    corpo: bytes = b""
    cabecalhos: dict = field(default_factory=dict)
    atraso: float = 0
    pedidos: list = field(default_factory=list)  # (caminho, json, cabecalhos)

    def responder_vetor(self, vetor, **extra):
        self.status = 200
        self.corpo = json.dumps({"model": "bge-m3", "embeddings": [vetor], **extra}).encode()


@pytest.fixture
def servidor_ollama():
    estado: ServidorOllama

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            corpo = self.rfile.read(n)
            estado.pedidos.append((self.path, json.loads(corpo), dict(self.headers)))
            if estado.atraso:
                import time

                time.sleep(estado.atraso)
            self.send_response(estado.status)
            for k, v in estado.cabecalhos.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(estado.corpo)))
            self.end_headers()
            self.wfile.write(estado.corpo)

        def log_message(self, *args):  # silencioso
            pass

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    estado = ServidorOllama(porta=servidor.server_address[1])
    thread = threading.Thread(target=servidor.serve_forever, daemon=True)
    thread.start()
    yield estado
    servidor.shutdown()
    servidor.server_close()
    thread.join(timeout=5)


@pytest.fixture
def porta_fechada() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def vetor_pequeno(dimensao: int = 8) -> list[float]:
    return [3.0, 4.0] + [0.0] * (dimensao - 2)


def norma(valores: list[float]) -> float:
    return math.sqrt(sum(v * v for v in valores))


def inserir_relato(db, autor_id, titulo="Titulo", conteudo=SEGREDO) -> int:
    db.execute(
        text(
            "INSERT INTO relatos (autor_id, titulo, conteudo, visibilidade, fonte, criado_em, atualizado_em) "
            "VALUES (:a, :t, :c, 'privado', 'manual', NOW(6), NOW(6))"
        ),
        {"a": autor_id, "t": titulo, "c": conteudo},
    )
    return db.execute(text("SELECT LAST_INSERT_ID()")).scalar_one()


@pytest.fixture
def autor(criar_usuario_teste):
    usuario, _ = criar_usuario_teste()
    return usuario
