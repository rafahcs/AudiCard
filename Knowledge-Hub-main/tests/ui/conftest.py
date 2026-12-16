"""API falsa em memoria para as telas (AppTest). Nenhuma rede real: o httpx recebe um MockTransport."""

import json
import re
from pathlib import Path

import httpx
import pytest
from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parent.parent.parent / "knowledge_hub_ui" / "app.py"
SENHA = "senha-correta-123"

IMG = "![](http://x/y.png)"
LINK = "[clique](http://x)"
HTML = "<img src=x onerror=alert(1)>"


class FakeApi:
    def __init__(self) -> None:
        self.usuarios = {"ana@x.com": (1, "Ana", SENHA), "admin@x.com": (3, "Admin", SENHA)}
        self.contas = {
            1: self._conta(1, "Ana", "ana@x.com", "usuario"),
            3: self._conta(3, "Admin", "admin@x.com", "admin"),
            4: self._conta(4, f"Caio {IMG}", "caio@x.com", "usuario"),
            5: self._conta(5, "Dora", "dora@x.com", "admin"),
        }
        self.tem_codigo = {1: True, 3: True, 4: True, 5: True}
        self.codigos = {"ana@x.com": "AAAAA-BBBBB-CCCCC-DDDDD"}
        self.tokens: list[dict] = []
        self.limite_tokens = 3
        self.proximo_id = 100
        self.sessoes_expiradas = False
        self.pedidos: list[tuple[str, str, object]] = []
        self.autor = {"id": 2, "nome": f"Bia {IMG}"}
        self.relato = {
            "id": 10,
            "autor": self.autor,
            "titulo": f"Titulo {IMG}",
            "conteudo": f"Linha 1 {LINK}\n{HTML}\n\n- item\n# titulo",
            "visibilidade": "publico",
            "fonte": "integracao",
            "ocorrido_em": "2026-03-01T00:00:00Z",
            "metadados": {
                "relator": "Rita",
                "prioridade": "alta",
                "origem": "site",
                "url": "http://x/a",
                "resposta_dev": f"ok {IMG}",
                "arquivo": "r1.json",
                "status": "aberto",
                "campo_novo": f"v {LINK}",
            },
            "criado_em": "2026-03-02T10:00:00Z",
            "atualizado_em": "2026-03-02T10:00:00Z",
            "pode_alterar": False,
        }
        self.resumo = {
            "id": 10,
            "autor": self.autor,
            "titulo": self.relato["titulo"],
            "trecho": f"Trecho {HTML}",
            "visibilidade": "colecao",
            "criado_em": "2026-03-02T10:00:00Z",
            "atualizado_em": "2026-03-02T10:00:00Z",
        }
        self.conceito = {
            "id": 5,
            "termo_preferido": f"Termo {IMG}",
            "descricao": f"Desc {LINK}",
            "termos": [
                {"id": 1, "termo": f"Termo {IMG}", "preferido": True},
                {"id": 2, "termo": ":blue-badge[x]", "preferido": False},
            ],
            "criado_por": {"id": 2, "nome": f"Bia {IMG}"},
            "criado_em": "2026-03-01T00:00:00Z",
            "pode_editar": False,
        }
        self.colecao = {
            "id": 3,
            "nome": f"Colecao {IMG}",
            "descricao": f"Descricao {HTML}",
            "tipo": "coletiva",
            "meu_papel": "membro",
            "dono": {"id": 2, "nome": f"Bia {IMG}"},
        }
        self.colecoes_lista = [self.colecao]  # GET /colecoes
        self.colecoes_por_relato: dict[int, list[dict]] = {}  # relato_id -> coleções do card
        self.colecoes_dos_relatos_falha = False

    @staticmethod
    def _conta(uid: int, nome: str, email: str, papel: str) -> dict:
        return {
            "id": uid, "nome": nome, "email": email, "papel": papel, "ativo": True,
            "criado_em": "2026-01-01T00:00:00Z",
        }

    def _identidade(self, request: httpx.Request, caminho: str, metodo: str, corpo, uid: int) -> httpx.Response | None:
        """Rotas da identidade que exigem autenticacao. None quando a rota nao e daqui."""
        eu = self.contas[uid]
        if caminho == "/api/v1/usuarios/me" and metodo == "GET":
            return self._json(200, {**eu, "tem_codigo_recuperacao": self.tem_codigo[uid]})
        if caminho == "/api/v1/usuarios/me/senha":
            email = eu["email"]
            if corpo["senha_atual"] != self.usuarios[email][2]:
                return self._json(400, {"detail": "Senha atual incorreta."})
            self.usuarios[email] = (uid, eu["nome"], corpo["senha_nova"])
            return self._json(204)
        if caminho == "/api/v1/usuarios/me/codigo-recuperacao":
            if corpo["senha_atual"] != self.usuarios[eu["email"]][2]:
                return self._json(400, {"detail": "Senha atual incorreta."})
            self.tem_codigo[uid] = True
            return self._json(200, {"codigo_recuperacao": "GERAD-OPELA-CONTA-12345"})
        if caminho == "/api/v1/tokens-api" and metodo == "GET":
            return self._json(200, self.tokens)
        if caminho == "/api/v1/tokens-api" and metodo == "POST":
            if sum(1 for t in self.tokens if not t["revogado_em"]) >= self.limite_tokens:
                return self._json(409, {"detail": "Limite de tokens de API ativos atingido."})
            self.proximo_id += 1
            linha = {
                "id": self.proximo_id, "nome": corpo["nome"], "prefixo": "khub_ab12",
                "criado_em": "2026-03-02T10:00:00Z", "expira_em": corpo.get("expira_em"),
                "revogado_em": None, "ultimo_uso_em": None,
            }
            self.tokens.append(linha)
            return self._json(201, {**linha, "token": "khub_ab12_SEGREDO_DO_TOKEN"})
        if m := re.fullmatch(r"/api/v1/tokens-api/(\d+)", caminho):
            linha = next((t for t in self.tokens if t["id"] == int(m[1])), None)
            if linha is None:
                return self._json(404, {"detail": "Não encontrado."})
            linha["revogado_em"] = "2026-03-03T10:00:00Z"
            return self._json(204)
        if caminho.startswith("/api/v1/usuarios") and caminho != "/api/v1/usuarios/me":
            if eu["papel"] != "admin":
                return self._json(403, {"detail": "Permissão insuficiente."})
            if caminho == "/api/v1/usuarios" and metodo == "GET":
                return self._json(200, list(self.contas.values()))
            if caminho == "/api/v1/usuarios" and metodo == "POST":
                if corpo["email"] in self.usuarios:
                    return self._json(409, {"detail": "E-mail já cadastrado."})
                self.proximo_id += 1
                self.usuarios[corpo["email"]] = (self.proximo_id, corpo["nome"], corpo["senha"])
                self.contas[self.proximo_id] = self._conta(self.proximo_id, corpo["nome"], corpo["email"], corpo["papel"])
                return self._json(201, self.contas[self.proximo_id])
            if m := re.fullmatch(r"/api/v1/usuarios/(\d+)", caminho):
                alvo = self.contas.get(int(m[1]))
                if alvo is None:
                    return self._json(404, {"detail": "Não encontrado."})
                if not corpo["ativo"] and (alvo["id"] == uid or alvo["id"] == 5):
                    return self._json(409, {"detail": "Operação não permitida."})
                alvo["ativo"] = corpo["ativo"]
                return self._json(200, alvo)
            if m := re.fullmatch(r"/api/v1/usuarios/(\d+)/senha", caminho):
                if int(m[1]) == uid:
                    return self._json(409, {"detail": "Use a troca de senha da sua conta."})
                alvo = self.contas.get(int(m[1]))
                if alvo is None:
                    return self._json(404, {"detail": "Não encontrado."})
                self.usuarios[alvo["email"]] = (alvo["id"], alvo["nome"], corpo["senha_nova"])
                return self._json(204)
        return None

    def _json(self, status: int, corpo=None) -> httpx.Response:
        return httpx.Response(status, json=corpo) if corpo is not None else httpx.Response(status)

    def handler(self, request: httpx.Request) -> httpx.Response:
        caminho, metodo = request.url.path, request.method
        corpo = json.loads(request.content) if request.content else None
        self.pedidos.append((metodo, caminho, corpo))
        if caminho == "/health":
            return self._json(200, {"status": "ok", "database": "ok"})
        if caminho == "/api/v1/auth/login":
            cadastro = self.usuarios.get(corpo["email"])
            if cadastro and cadastro[2] == corpo["senha"]:
                return self._json(200, {"access_token": f"jwt-{cadastro[0]}", "token_type": "bearer", "expires_in": 60})
            return self._json(401, {"detail": "Credenciais inválidas."})
        if caminho == "/api/v1/auth/cadastro":
            if corpo["email"] in self.usuarios:
                return self._json(409, {"detail": "E-mail já cadastrado."})
            self.proximo_id += 1
            self.usuarios[corpo["email"]] = (self.proximo_id, corpo["nome"], corpo["senha"])
            self.codigos[corpo["email"]] = "NOVOC-ODIGO-DOCAD-ASTRO"
            conta = self._conta(self.proximo_id, corpo["nome"], corpo["email"], "usuario")
            self.contas[self.proximo_id] = conta
            self.tem_codigo[self.proximo_id] = True
            return self._json(201, {**conta, "codigo_recuperacao": "NOVOC-ODIGO-DOCAD-ASTRO"})
        if caminho == "/api/v1/auth/recuperar-senha":
            email = corpo["email"]
            if email not in self.usuarios or self.codigos.get(email) != corpo["codigo"]:
                return self._json(400, {"detail": "E-mail ou código de recuperação inválido."})
            self.usuarios[email] = (*self.usuarios[email][:2], corpo["senha_nova"])
            self.codigos[email] = "RECUP-ERADO-CODIG-ONOVO"
            return self._json(200, {"codigo_recuperacao": "RECUP-ERADO-CODIG-ONOVO"})
        autorizacao = re.fullmatch(r"Bearer jwt-(\d+)", request.headers.get("authorization", ""))
        if not autorizacao or int(autorizacao[1]) not in self.contas or self.sessoes_expiradas:
            return self._json(401, {"detail": "Não autenticado."})
        resposta = self._identidade(request, caminho, metodo, corpo, int(autorizacao[1]))
        if resposta is not None:
            return resposta
        if caminho == "/api/v1/colecoes-dos-relatos" and metodo == "GET":
            if self.colecoes_dos_relatos_falha:
                return self._json(500, {"detail": "Erro interno."})
            ids = [int(i) for i in request.url.params["ids"].split(",")]
            return self._json(
                200,
                [{"relato_id": i, "colecoes": self.colecoes_por_relato[i]} for i in sorted(set(ids)) if self.colecoes_por_relato.get(i)],
            )
        if metodo == "POST" and (m := re.fullmatch(r"/api/v1/colecoes/(\d+)/relatos", caminho)):
            destino = next(c for c in self.colecoes_lista if c["id"] == int(m[1]))
            self.colecoes_por_relato.setdefault(corpo["relato_id"], []).append(
                {"id": destino["id"], "nome": destino["nome"], "tipo": destino["tipo"]}
            )
            return self._json(204)
        if caminho == "/api/v1/relatos" and metodo == "GET":
            return self._json(200, {"itens": [self.resumo], "proximo_antes_de_id": None})
        if caminho == "/api/v1/relatos" and metodo == "POST":
            return self._json(201, {**self.relato, **corpo, "id": 11})
        if re.fullmatch(r"/api/v1/relatos/\d+", caminho):
            return self._json(200, self.relato)
        if caminho.endswith("/conceitos") and "/relatos/" in caminho:
            return self._json(200, [self.conceito])
        if caminho.endswith("/colecoes") and "/relatos/" in caminho:
            return self._json(200, [self.colecao])
        if caminho.endswith("/relacionados"):
            return self._json(200, [{"relacionamento_id": 7, "relato": self.resumo}])
        if caminho == "/api/v1/colecoes":
            return self._json(200, self.colecoes_lista)
        if re.fullmatch(r"/api/v1/colecoes/\d+", caminho):
            return self._json(200, self.colecao)
        if caminho.endswith("/relatos") and "/colecoes/" in caminho:
            return self._json(200, {"itens": [self.resumo], "proximo_antes_de_id": None})
        if caminho.endswith("/membros"):
            return self._json(200, [{"usuario": {"id": 2, "nome": f"Bia {IMG}"}, "papel": "dono"}])
        if caminho == "/api/v1/conceitos":
            return self._json(200, {"itens": [self.conceito], "proximo_antes_de_id": None})
        if re.fullmatch(r"/api/v1/conceitos/\d+", caminho):
            return self._json(200, self.conceito)
        if caminho.endswith("/relatos") and "/conceitos/" in caminho:
            return self._json(200, {"itens": [self.resumo], "proximo_antes_de_id": None})
        if caminho == "/api/v1/sugestoes":
            return self._json(200, [{"id": 9, "meu_relato": self.resumo, "outro_relato": self.resumo}])
        if caminho == "/api/v1/busca":
            return self._json(200, {"itens": [], "semantica_disponivel": True})
        return self._json(404, {"detail": f"Rota inesperada no teste: {caminho}"})


@pytest.fixture
def api(monkeypatch) -> FakeApi:
    falsa = FakeApi()
    original = httpx.Client

    class ClienteFalso(original):  # type: ignore[misc, valid-type]
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(falsa.handler)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", ClienteFalso)
    return falsa


def novo_app() -> AppTest:
    return AppTest.from_file(str(APP), default_timeout=15).run()


def entrar(at: AppTest, email: str = "ana@x.com", senha: str = SENHA) -> AppTest:
    at.text_input[0].set_value(email)
    at.text_input[1].set_value(senha)
    at.button[0].click()
    return at.run()


@pytest.fixture
def logado(api) -> AppTest:
    at = entrar(novo_app())
    assert at.session_state.token == "jwt-1" and not at.exception
    return at


def textos(at: AppTest) -> list[str]:
    """Todo texto que o navegador interpretaria como markdown: corpo, legendas, mensagens e rotulos."""
    valores: list[str] = []
    for tipo in ("markdown", "caption", "subheader", "title", "info", "warning", "error", "success"):
        valores += [e.value for e in getattr(at, tipo)]
    valores += [b.label for b in at.button]
    return valores


@pytest.fixture
def logado_admin(api) -> AppTest:
    at = entrar(novo_app(), "admin@x.com")
    assert at.session_state.token == "jwt-3" and not at.exception
    return at
