"""Servidor HTTP falso em 127.0.0.1 (porta livre) para os testes do cliente e do script."""
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # silencioso
        pass

    def _tratar(self):
        n = int(self.headers.get("Content-Length") or 0)
        corpo = self.rfile.read(n) if n else b""
        srv = self.server
        req = {"metodo": self.command, "caminho": self.path, "cabecalhos": dict(self.headers), "corpo": corpo}
        with srv.trava:
            srv.requisicoes.append(req)
            regra = srv.rotas.get((self.command, self.path))
        if srv.atraso:
            time.sleep(srv.atraso)
        if regra is None:
            regra = (404, {})
        if callable(regra):
            regra = regra(req)
        status, corpo_resp, *resto = regra
        extra = resto[0] if resto else {}
        dados = corpo_resp if isinstance(corpo_resp, bytes) else json.dumps(corpo_resp).encode()
        try:
            self.send_response(status)
            for k, v in extra.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(dados)))
            self.end_headers()
            self.wfile.write(dados)
        except OSError:
            pass

    do_GET = do_POST = do_DELETE = do_PUT = _tratar


class ServidorFalso:
    """`rotas[(metodo, caminho)] = (status, corpo[, cabecalhos])` ou função(req) -> essa tupla."""

    def __init__(self):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.httpd.daemon_threads = True
        self.httpd.trava = threading.Lock()
        self.httpd.requisicoes = []
        self.httpd.rotas = {}
        self.httpd.atraso = 0
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self._t = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    rotas = property(lambda s: s.httpd.rotas)
    requisicoes = property(lambda s: s.httpd.requisicoes)

    def atrasar(self, segundos):
        self.httpd.atraso = segundos

    def __enter__(self):
        self._t.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


def url_sem_servidor():
    """URL de uma porta livre em que nada escuta."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{s.getsockname()[1]}"
