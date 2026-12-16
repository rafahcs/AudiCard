import ast
import logging
from pathlib import Path

import httpx
import pytest

from knowledge_hub_ui.client import MESSAGES, ApiStatus, check_api
from knowledge_hub_ui.config import load_ui_settings

UI_DIR = Path(__file__).resolve().parent.parent / "knowledge_hub_ui"
BASE = "http://api:8000"


def _transport(response: httpx.Response) -> httpx.MockTransport:
    return httpx.MockTransport(lambda request: response)


@pytest.mark.parametrize("base_url", [BASE, BASE + "/"])
def test_ok(base_url):
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(200, json={"status": "ok", "database": "ok"})

    assert check_api(base_url, 1, httpx.MockTransport(handler)) is ApiStatus.OK
    assert paths == ["/health"]


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (httpx.Response(503, json={"status": "degraded"}), ApiStatus.DEGRADED),
        (httpx.Response(500), ApiStatus.UNAVAILABLE),
        (httpx.Response(200, text="<html>"), ApiStatus.UNAVAILABLE),
        (httpx.Response(200, json=["ok"]), ApiStatus.UNAVAILABLE),
    ],
)
def test_other_responses(response, expected):
    assert check_api(BASE, 1, _transport(response)) is expected


def test_connection_error_does_not_leak(caplog):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("api:8000 refused")

    caplog.set_level(logging.DEBUG)
    assert check_api(BASE, 1, httpx.MockTransport(handler)) is ApiStatus.UNAVAILABLE
    assert "ConnectError" in caplog.text
    assert "api:8000" not in caplog.text


def test_messages_have_no_internal_details():
    assert set(MESSAGES) == set(ApiStatus)
    for message in MESSAGES.values():
        for forbidden in ("http", "api:", "Traceback", "mysql", "Exception"):
            assert forbidden not in message


def test_default_settings():
    settings = load_ui_settings({})
    assert settings.api_base_url == BASE
    assert settings.api_timeout == 10.0


@pytest.mark.parametrize(
    "env",
    [
        {"API_BASE_URL": "ftp://x"},
        {"API_BASE_URL": "http://"},
        {"API_BASE_URL": "http://u:p@api:8000"},
        {"API_TIMEOUT": "0"},
        {"API_TIMEOUT": "31"},
        {"API_TIMEOUT": "abc"},
        {"API_TIMEOUT": "nan"},
    ],
)
def test_invalid_settings(env):
    with pytest.raises(ValueError):
        load_ui_settings(env)


def test_ui_is_isolated_from_backend():
    files = list(UI_DIR.rglob("*.py"))
    assert files
    forbidden = {"knowledge_hub", "sqlalchemy", "pymysql", "alembic"}
    for path in files:
        source = path.read_text(encoding="utf-8")
        assert "DATABASE_URL" not in source and "MYSQL" not in source, path.name
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            for name in names:
                assert name.split(".")[0] not in forbidden, f"{path.name}: {name}"


# --- chamadas autenticadas (2.4) -------------------------------------------------

from knowledge_hub_ui import client as ui  # noqa: E402

SENHA = "senha-secreta-12345"
TOKEN = "jwt.token.secreto"


def _mock(status=200, json=None, capturar=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if capturar is not None:
            capturar.append(request)
        return httpx.Response(status, json=json) if json is not None else httpx.Response(status)

    return httpx.MockTransport(handler)


def test_login_ok():
    pedidos: list[httpx.Request] = []
    t = _mock(200, {"access_token": TOKEN, "token_type": "bearer", "expires_in": 1}, pedidos)
    r = ui.login(BASE, 1, "a@x.com", SENHA, t)
    assert r.ok and r.dados["access_token"] == TOKEN
    assert pedidos[0].url.path == "/api/v1/auth/login" and pedidos[0].method == "POST"


def test_login_falho_mostra_mensagem_da_api():
    r = ui.login(BASE, 1, "a@x.com", SENHA, _mock(401, {"detail": "Credenciais inválidas."}))
    assert not r.ok and r.status == 401 and r.mensagem == "Credenciais inválidas."


def test_login_resposta_sem_token_e_invalida():
    r = ui.login(BASE, 1, "a@x.com", SENHA, _mock(200, {"x": 1}))
    assert not r.ok and r.mensagem == ui.MSG_RESPOSTA_INVALIDA


def test_cadastro_ok_e_conflito():
    assert ui.cadastrar(BASE, 1, "a@x.com", "Ana", SENHA, _mock(201, {"id": 1})).ok
    r = ui.cadastrar(BASE, 1, "a@x.com", "Ana", SENHA, _mock(409, {"detail": "E-mail já cadastrado."}))
    assert r.status == 409 and r.mensagem == "E-mail já cadastrado."


def test_401_em_chamada_autenticada_e_sinalizado():
    r = ui.listar_relatos(BASE, 1, TOKEN, transport=_mock(401, {"detail": "Não autenticado."}))
    assert r.nao_autenticado and not r.ok


def test_authorization_header_e_parametros():
    pedidos: list[httpx.Request] = []
    t = _mock(200, {"itens": [], "proximo_antes_de_id": None}, pedidos)
    r = ui.listar_relatos(BASE, 1, TOKEN, escopo="meus", visibilidade="publico", limite=5, antes_de_id=9, transport=t)
    assert r.ok
    req = pedidos[0]
    assert req.headers["authorization"] == f"Bearer {TOKEN}"
    assert dict(req.url.params) == {"escopo": "meus", "visibilidade": "publico", "limite": "5", "antes_de_id": "9"}


def test_rotas_de_relato():
    pedidos: list[httpx.Request] = []
    t = _mock(200, {"id": 3}, pedidos)
    ui.obter_relato(BASE, 1, TOKEN, 3, t)
    ui.criar_relato(BASE, 1, TOKEN, {"titulo": "t", "conteudo": "c"}, t)
    ui.alterar_relato(BASE, 1, TOKEN, 3, {"titulo": "n"}, t)
    ui.excluir_relato(BASE, 1, TOKEN, 3, _mock(204, None, pedidos))
    assert [(p.method, p.url.path) for p in pedidos] == [
        ("GET", "/api/v1/relatos/3"),
        ("POST", "/api/v1/relatos"),
        ("PATCH", "/api/v1/relatos/3"),
        ("DELETE", "/api/v1/relatos/3"),
    ]


def test_excluir_204_ok_sem_corpo():
    r = ui.excluir_relato(BASE, 1, TOKEN, 3, _mock(204))
    assert r.ok and r.dados is None


def test_id_malicioso_nao_altera_o_caminho():
    pedidos: list[httpx.Request] = []
    ui.obter_relato(BASE, 1, TOKEN, "../auth/login", _mock(404, {"detail": "x"}, pedidos))
    assert pedidos[0].url.raw_path.decode() == "/api/v1/relatos/..%2Fauth%2Flogin"


@pytest.mark.parametrize(
    "erro", [httpx.ConnectError("api:8000 recusou"), httpx.ReadTimeout("lento"), RuntimeError("inesperado")]
)
def test_erro_de_rede_nao_propaga_nem_vaza_log(caplog, erro):
    def handler(request: httpx.Request) -> httpx.Response:
        raise erro

    caplog.set_level(logging.DEBUG)
    t = httpx.MockTransport(handler)
    resultados = [
        ui.login(BASE, 1, "a@x.com", SENHA, t),
        ui.cadastrar(BASE, 1, "a@x.com", "Ana", SENHA, t),
        ui.listar_relatos(BASE, 1, TOKEN, transport=t),
        ui.obter_relato(BASE, 1, TOKEN, 1, t),
        ui.criar_relato(BASE, 1, TOKEN, {"titulo": "t", "conteudo": SENHA}, t),
        ui.alterar_relato(BASE, 1, TOKEN, 1, {"titulo": "t"}, t),
        ui.excluir_relato(BASE, 1, TOKEN, 1, t),
    ]
    for r in resultados:
        assert not r.ok and r.status == 0 and r.mensagem == ui.MSG_INDISPONIVEL
    for proibido in (SENHA, TOKEN, "api:8000", "a@x.com"):
        assert proibido not in caplog.text


def test_resposta_nao_json_nao_propaga():
    r = ui.listar_relatos(BASE, 1, TOKEN, transport=httpx.MockTransport(lambda req: httpx.Response(200, text="<html>")))
    assert not r.ok and r.mensagem == ui.MSG_INDISPONIVEL
    r = ui.listar_relatos(BASE, 1, TOKEN, transport=httpx.MockTransport(lambda req: httpx.Response(500, text="boom")))
    assert not r.ok and r.mensagem == ui.MSG_ERRO_GENERICO


def test_sucesso_e_erro_nao_logam_credenciais(caplog):
    caplog.set_level(logging.DEBUG)
    ui.login(BASE, 1, "a@x.com", SENHA, _mock(200, {"access_token": TOKEN}))
    ui.listar_relatos(BASE, 1, TOKEN, transport=_mock(401, {"detail": "Não autenticado."}))
    for proibido in (SENHA, TOKEN):
        assert proibido not in caplog.text


def test_ui_nao_grava_token_em_disco_nem_log():
    fonte = (UI_DIR / "app.py").read_text(encoding="utf-8")
    assert "S.token" in fonte
    for proibido in ("open(", "logging", "logger", "print(", "query_params", "cookies"):
        assert proibido not in fonte


# --- colecoes (3.4) ----------------------------------------------------------------------------


def test_rotas_de_colecoes_metodo_caminho_e_corpo():
    pedidos: list[httpx.Request] = []
    t = _mock(200, {"ok": 1}, pedidos)
    ui.listar_colecoes(BASE, 1, TOKEN, t)
    ui.criar_colecao(BASE, 1, TOKEN, {"nome": "n", "tipo": "coletiva"}, t)
    ui.obter_colecao(BASE, 1, TOKEN, 4, t)
    ui.alterar_colecao(BASE, 1, TOKEN, 4, {"nome": "m"}, t)
    ui.listar_membros(BASE, 1, TOKEN, 4, t)
    ui.adicionar_membro(BASE, 1, TOKEN, 4, "b@x.com", t)
    ui.listar_relatos_da_colecao(BASE, 1, TOKEN, 4, limite=5, antes_de_id=9, transport=t)
    ui.adicionar_relato_a_colecao(BASE, 1, TOKEN, 4, 7, t)
    ui.colecoes_do_relato(BASE, 1, TOKEN, 7, t)
    td = _mock(204, None, pedidos)
    ui.excluir_colecao(BASE, 1, TOKEN, 4, td)
    ui.remover_membro(BASE, 1, TOKEN, 4, 2, td)
    ui.remover_relato_da_colecao(BASE, 1, TOKEN, 4, 7, td)
    assert [(p.method, p.url.path) for p in pedidos] == [
        ("GET", "/api/v1/colecoes"),
        ("POST", "/api/v1/colecoes"),
        ("GET", "/api/v1/colecoes/4"),
        ("PATCH", "/api/v1/colecoes/4"),
        ("GET", "/api/v1/colecoes/4/membros"),
        ("POST", "/api/v1/colecoes/4/membros"),
        ("GET", "/api/v1/colecoes/4/relatos"),
        ("POST", "/api/v1/colecoes/4/relatos"),
        ("GET", "/api/v1/relatos/7/colecoes"),
        ("DELETE", "/api/v1/colecoes/4"),
        ("DELETE", "/api/v1/colecoes/4/membros/2"),
        ("DELETE", "/api/v1/colecoes/4/relatos/7"),
    ]
    assert all(p.headers["authorization"] == f"Bearer {TOKEN}" for p in pedidos)
    import json as _json

    assert _json.loads(pedidos[5].content) == {"email": "b@x.com"}
    assert _json.loads(pedidos[7].content) == {"relato_id": 7}
    assert dict(pedidos[6].url.params) == {"limite": "5", "antes_de_id": "9"}


def test_colecoes_sucesso_lista_e_204():
    r = ui.listar_colecoes(BASE, 1, TOKEN, _mock(200, [{"id": 1, "nome": "X"}]))
    assert r.ok and r.dados == [{"id": 1, "nome": "X"}]
    r = ui.adicionar_relato_a_colecao(BASE, 1, TOKEN, 1, 2, _mock(204))
    assert r.ok and r.status == 204 and r.dados is None


def test_colecoes_403_mostra_a_mensagem_da_api_como_veio():
    msg = "Só o autor pode colocar este relato em uma coleção coletiva."
    r = ui.adicionar_relato_a_colecao(BASE, 1, TOKEN, 1, 2, _mock(403, {"detail": msg}))
    assert not r.ok and r.status == 403 and r.mensagem == msg


def test_colecoes_404_e_401():
    r = ui.obter_colecao(BASE, 1, TOKEN, 1, _mock(404, {"detail": "Coleção não encontrada."}))
    assert not r.ok and r.status == 404 and r.mensagem == "Coleção não encontrada."
    assert ui.listar_colecoes(BASE, 1, TOKEN, _mock(401, {"detail": "Não autenticado."})).nao_autenticado


def test_colecoes_id_malicioso_nao_altera_o_caminho():
    pedidos: list[httpx.Request] = []
    ui.remover_membro(BASE, 1, TOKEN, "1", "../../auth/login", _mock(404, {"detail": "x"}, pedidos))
    assert pedidos[0].url.raw_path.decode() == "/api/v1/colecoes/1/membros/..%2F..%2Fauth%2Flogin"


@pytest.mark.parametrize(
    "erro", [httpx.ConnectError("api:8000 recusou"), httpx.ReadTimeout("lento"), RuntimeError("inesperado")]
)
def test_colecoes_erro_de_rede_nao_propaga_nem_vaza_log(caplog, erro):
    def handler(request: httpx.Request) -> httpx.Response:
        raise erro

    caplog.set_level(logging.DEBUG)
    t = httpx.MockTransport(handler)
    resultados = [
        ui.listar_colecoes(BASE, 1, TOKEN, t),
        ui.criar_colecao(BASE, 1, TOKEN, {"nome": "n", "tipo": "pessoal"}, t),
        ui.obter_colecao(BASE, 1, TOKEN, 1, t),
        ui.alterar_colecao(BASE, 1, TOKEN, 1, {"nome": "n"}, t),
        ui.excluir_colecao(BASE, 1, TOKEN, 1, t),
        ui.listar_membros(BASE, 1, TOKEN, 1, t),
        ui.adicionar_membro(BASE, 1, TOKEN, 1, "outro@x.com", t),
        ui.remover_membro(BASE, 1, TOKEN, 1, 2, t),
        ui.listar_relatos_da_colecao(BASE, 1, TOKEN, 1, transport=t),
        ui.adicionar_relato_a_colecao(BASE, 1, TOKEN, 1, 2, t),
        ui.remover_relato_da_colecao(BASE, 1, TOKEN, 1, 2, t),
        ui.colecoes_do_relato(BASE, 1, TOKEN, 1, t),
        ui.meu_usuario(BASE, 1, TOKEN, t),
    ]
    for r in resultados:
        assert not r.ok and r.status == 0 and r.mensagem == ui.MSG_INDISPONIVEL
    for proibido in (TOKEN, "api:8000", "outro@x.com"):
        assert proibido not in caplog.text


def test_aviso_da_visibilidade_colecao_atualizado():
    fonte = (UI_DIR / "app.py").read_text(encoding="utf-8")
    assert "por enquanto" not in fonte
    assert "você e os membros das coleções coletivas em que você colocar este relato" in fonte


def test_meu_usuario():
    pedidos: list[httpx.Request] = []
    r = ui.meu_usuario(BASE, 1, TOKEN, _mock(200, {"id": 3, "nome": "Ana"}, pedidos))
    assert r.ok and r.dados["id"] == 3
    assert (pedidos[0].method, pedidos[0].url.path) == ("GET", "/api/v1/usuarios/me")


# --- taxonomia (5.4) ---------------------------------------------------------------------------


def test_rotas_de_taxonomia_metodo_caminho_e_corpo():
    import json as _json

    pedidos: list[httpx.Request] = []
    t = _mock(200, {"ok": 1}, pedidos)
    ui.listar_conceitos(BASE, 1, TOKEN, q="dem", limite=5, antes_de_id=9, transport=t)
    ui.criar_conceito(BASE, 1, TOKEN, {"termo_preferido": "L", "sinonimos": ["d"]}, t)
    ui.obter_conceito(BASE, 1, TOKEN, 4, t)
    ui.alterar_conceito(BASE, 1, TOKEN, 4, {"descricao": "x"}, t)
    ui.adicionar_termo(BASE, 1, TOKEN, 4, "lerdeza", t)
    ui.tornar_termo_preferido(BASE, 1, TOKEN, 4, 6, t)
    ui.listar_relatos_do_conceito(BASE, 1, TOKEN, 4, limite=3, antes_de_id=8, transport=t)
    ui.relatos_por_termo(BASE, 1, TOKEN, "demóra", limite=2, antes_de_id=7, transport=t)
    ui.conceitos_do_relato(BASE, 1, TOKEN, 7, t)
    ui.ligar_conceito(BASE, 1, TOKEN, 7, 4, t)
    td = _mock(204, None, pedidos)
    ui.excluir_conceito(BASE, 1, TOKEN, 4, td)
    ui.remover_termo(BASE, 1, TOKEN, 4, 6, td)
    ui.desligar_conceito(BASE, 1, TOKEN, 7, 4, td)
    assert [(p.method, p.url.path) for p in pedidos] == [
        ("GET", "/api/v1/conceitos"),
        ("POST", "/api/v1/conceitos"),
        ("GET", "/api/v1/conceitos/4"),
        ("PATCH", "/api/v1/conceitos/4"),
        ("POST", "/api/v1/conceitos/4/termos"),
        ("PUT", "/api/v1/conceitos/4/termos/6/preferido"),
        ("GET", "/api/v1/conceitos/4/relatos"),
        ("GET", "/api/v1/termos/relatos"),
        ("GET", "/api/v1/relatos/7/conceitos"),
        ("POST", "/api/v1/relatos/7/conceitos"),
        ("DELETE", "/api/v1/conceitos/4"),
        ("DELETE", "/api/v1/conceitos/4/termos/6"),
        ("DELETE", "/api/v1/relatos/7/conceitos/4"),
    ]
    assert all(p.headers["authorization"] == f"Bearer {TOKEN}" for p in pedidos)
    assert dict(pedidos[0].url.params) == {"limite": "5", "q": "dem", "antes_de_id": "9"}
    assert dict(pedidos[7].url.params) == {"termo": "demóra", "limite": "2", "antes_de_id": "7"}
    assert _json.loads(pedidos[4].content) == {"termo": "lerdeza"}
    assert _json.loads(pedidos[9].content) == {"conceito_id": 4}


def test_taxonomia_sucesso_e_204():
    r = ui.relatos_por_termo(BASE, 1, TOKEN, "x", transport=_mock(200, {"conceito": None, "relatos": {"itens": []}}))
    assert r.ok and r.dados["conceito"] is None
    r = ui.ligar_conceito(BASE, 1, TOKEN, 1, 2, _mock(204))
    assert r.ok and r.status == 204 and r.dados is None


def test_taxonomia_403_404_e_401_mostram_a_mensagem_da_api():
    r = ui.ligar_conceito(BASE, 1, TOKEN, 1, 2, _mock(403, {"detail": "Acesso negado."}))
    assert not r.ok and r.status == 403 and r.mensagem == "Acesso negado."
    r = ui.obter_conceito(BASE, 1, TOKEN, 1, _mock(404, {"detail": "Conceito não encontrado."}))
    assert not r.ok and r.status == 404 and r.mensagem == "Conceito não encontrado."
    assert ui.listar_conceitos(BASE, 1, TOKEN, transport=_mock(401, {"detail": "Não autenticado."})).nao_autenticado


def test_taxonomia_409_traz_mensagem_e_conceito_dono_do_termo():
    corpo = {"detail": "Termo já pertence a outro conceito.", "conceito_id": 12}
    r = ui.adicionar_termo(BASE, 1, TOKEN, 3, "demora", _mock(409, corpo))
    assert not r.ok and r.status == 409
    assert r.mensagem == "Termo já pertence a outro conceito." and r.conceito_id == 12
    r = ui.remover_termo(BASE, 1, TOKEN, 3, 1, _mock(409, {"detail": "O termo preferido não pode ser removido; escolha outro antes."}))
    assert r.status == 409 and r.conceito_id is None and "preferido" in r.mensagem
    r = ui.excluir_conceito(BASE, 1, TOKEN, 3, _mock(409, {"detail": "Conceito em uso por relatos.", "conceito_id": True}))
    assert r.conceito_id is None  # so inteiro de verdade


def test_taxonomia_id_malicioso_nao_altera_o_caminho():
    pedidos: list[httpx.Request] = []
    ui.remover_termo(BASE, 1, TOKEN, "1", "../../auth/login", _mock(404, {"detail": "x"}, pedidos))
    assert pedidos[0].url.raw_path.decode() == "/api/v1/conceitos/1/termos/..%2F..%2Fauth%2Flogin"


@pytest.mark.parametrize(
    "erro", [httpx.ConnectError("api:8000 recusou"), httpx.ReadTimeout("lento"), RuntimeError("inesperado")]
)
def test_taxonomia_erro_de_rede_nao_propaga_nem_vaza_log(caplog, erro):
    def handler(request: httpx.Request) -> httpx.Response:
        raise erro

    caplog.set_level(logging.DEBUG)
    t = httpx.MockTransport(handler)
    resultados = [
        ui.listar_conceitos(BASE, 1, TOKEN, transport=t),
        ui.criar_conceito(BASE, 1, TOKEN, {"termo_preferido": "n"}, t),
        ui.obter_conceito(BASE, 1, TOKEN, 1, t),
        ui.alterar_conceito(BASE, 1, TOKEN, 1, {"descricao": None}, t),
        ui.excluir_conceito(BASE, 1, TOKEN, 1, t),
        ui.adicionar_termo(BASE, 1, TOKEN, 1, "outro-termo", t),
        ui.remover_termo(BASE, 1, TOKEN, 1, 2, t),
        ui.tornar_termo_preferido(BASE, 1, TOKEN, 1, 2, t),
        ui.listar_relatos_do_conceito(BASE, 1, TOKEN, 1, transport=t),
        ui.relatos_por_termo(BASE, 1, TOKEN, "segredo-busca", transport=t),
        ui.conceitos_do_relato(BASE, 1, TOKEN, 1, t),
        ui.ligar_conceito(BASE, 1, TOKEN, 1, 2, t),
        ui.desligar_conceito(BASE, 1, TOKEN, 1, 2, t),
    ]
    for r in resultados:
        assert not r.ok and r.status == 0 and r.mensagem == ui.MSG_INDISPONIVEL
    for proibido in (TOKEN, "api:8000", "outro-termo", "segredo-busca"):
        assert proibido not in caplog.text


def test_telas_de_taxonomia_declaradas_no_app():
    fonte = (UI_DIR / "app.py").read_text(encoding="utf-8")
    assert '"Conceitos"' in fonte
    assert "Conceitos são vistos por todos os usuários" in fonte
    assert "Conceito encontrado:" in fonte
    assert "Relatos com este conceito" in fonte


# --- busca (fase 7) ---------------------------------------------------------------------------------------


def test_buscar_chama_a_rota_com_os_parametros():
    pedidos: list[httpx.Request] = []
    t = _mock(200, {"itens": [], "modo": "textual", "semantica_disponivel": True}, pedidos)
    r = ui.buscar(BASE, 1, TOKEN, "demora para abrir", modo="textual", escopo="todos", visibilidade="publico", limite=5, transport=t)
    assert r.ok and r.dados["modo"] == "textual"
    p = pedidos[0]
    assert p.method == "GET" and p.url.path == "/api/v1/busca"
    assert dict(p.url.params) == {
        "q": "demora para abrir",
        "modo": "textual",
        "escopo": "todos",
        "visibilidade": "publico",
        "limite": "5",
    }
    assert p.headers["Authorization"] == f"Bearer {TOKEN}"


def test_buscar_padroes_e_sem_visibilidade():
    pedidos: list[httpx.Request] = []
    ui.buscar(BASE, 1, TOKEN, "x", transport=_mock(200, {"itens": []}, pedidos))
    assert dict(pedidos[0].url.params) == {"q": "x", "modo": "hibrida", "escopo": "todos", "limite": "20"}


def test_buscar_caracteres_especiais_vao_codificados_na_query():
    pedidos: list[httpx.Request] = []
    ui.buscar(BASE, 1, TOKEN, "a&b=c ?#/", transport=_mock(200, {"itens": []}, pedidos))
    assert pedidos[0].url.params["q"] == "a&b=c ?#/"
    assert pedidos[0].url.path == "/api/v1/busca"


def test_buscar_trata_422_e_503_com_a_mensagem_da_api():
    r422 = ui.buscar(BASE, 1, TOKEN, "x", transport=_mock(422, {"detail": "Requisição inválida.", "campos": []}))
    assert not r422.ok and r422.status == 422 and r422.mensagem == "Requisição inválida."
    r503 = ui.buscar(
        BASE, 1, TOKEN, "x", modo="semantica", transport=_mock(503, {"detail": "Busca semântica indisponível no momento."})
    )
    assert not r503.ok and r503.status == 503
    assert r503.mensagem == "Busca semântica indisponível no momento."
    assert ui.buscar(BASE, 1, TOKEN, "x", transport=_mock(401, {"detail": "Não autenticado."})).nao_autenticado


def test_buscar_espera_mais_que_o_timeout_padrao_da_ui():
    capturado = {}

    class Transporte(httpx.BaseTransport):
        def handle_request(self, request):
            capturado["timeout"] = request.extensions["timeout"]["read"]
            return httpx.Response(200, json={"itens": []})

    ui.buscar(BASE, 10, TOKEN, "x", transport=Transporte())
    assert capturado["timeout"] == ui.TIMEOUT_BUSCA_MIN


@pytest.mark.parametrize(
    "erro", [httpx.ConnectError("api:8000 recusou"), httpx.ReadTimeout("lento"), RuntimeError("inesperado")]
)
def test_buscar_erro_de_rede_nao_propaga_nem_loga_a_consulta(caplog, erro):
    def handler(request: httpx.Request) -> httpx.Response:
        raise erro

    caplog.set_level(logging.DEBUG)
    r = ui.buscar(BASE, 1, TOKEN, "consulta-secreta-xyz", transport=httpx.MockTransport(handler))
    assert not r.ok and r.status == 0 and r.mensagem == ui.MSG_INDISPONIVEL
    for proibido in (TOKEN, "api:8000", "consulta-secreta-xyz"):
        assert proibido not in caplog.text


def test_tela_de_busca_declarada_no_app():
    fonte = (UI_DIR / "app.py").read_text(encoding="utf-8")
    assert '"Buscar"' in fonte
    assert "Busca semântica indisponível; mostrando só resultados por texto." in fonte
    assert 'MODO_BUSCA = "hibrida"' in fonte
    assert "Modo da busca" not in fonte and "st.radio" not in fonte.split("def _tela_lista", 1)[1].split("\ndef ", 1)[0]
    assert "similaridade" not in fonte  # a tela não mostra a similaridade (decisão do usuário)


# --- sugestoes e relacionamentos (fase 8) -------------------------------------------------------------------


def test_listar_sugestoes_chama_a_rota():
    pedidos: list[httpx.Request] = []
    r = ui.listar_sugestoes(BASE, 1, TOKEN, limite=7, transport=_mock(200, [], pedidos))
    assert r.ok and r.dados == []
    p = pedidos[0]
    assert p.method == "GET" and p.url.path == "/api/v1/sugestoes" and dict(p.url.params) == {"limite": "7"}
    assert p.headers["Authorization"] == f"Bearer {TOKEN}"


@pytest.mark.parametrize(
    ("funcao", "metodo", "caminho", "status_ok"),
    [
        (ui.confirmar_sugestao, "POST", "/api/v1/sugestoes/12/confirmar", 201),
        (ui.rejeitar_sugestao, "POST", "/api/v1/sugestoes/12/rejeitar", 204),
        (ui.relacionados_do_relato, "GET", "/api/v1/relatos/12/relacionados", 200),
        (ui.desfazer_relacionamento, "DELETE", "/api/v1/relacionamentos/12", 204),
    ],
)
def test_chamadas_de_decisao_e_relacionados(funcao, metodo, caminho, status_ok):
    pedidos: list[httpx.Request] = []
    corpo = None if status_ok == 204 else ({} if status_ok == 201 else [])
    r = funcao(BASE, 1, TOKEN, 12, transport=_mock(status_ok, corpo, pedidos))
    assert r.ok and r.status == status_ok
    assert pedidos[0].method == metodo and pedidos[0].url.path == caminho
    assert pedidos[0].headers["Authorization"] == f"Bearer {TOKEN}"


@pytest.mark.parametrize("status", [403, 404, 409])
@pytest.mark.parametrize("funcao", [ui.confirmar_sugestao, ui.rejeitar_sugestao, ui.desfazer_relacionamento])
def test_decisao_trata_403_404_e_409_com_a_mensagem_da_api(funcao, status):
    r = funcao(BASE, 1, TOKEN, 3, transport=_mock(status, {"detail": "Mensagem da API."}))
    assert not r.ok and r.status == status and r.mensagem == "Mensagem da API."


def test_decisao_401_pede_login_e_rede_nao_propaga():
    assert ui.listar_sugestoes(BASE, 1, TOKEN, transport=_mock(401, {"detail": "Não autenticado."})).nao_autenticado

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("api:8000 recusou")

    r = ui.confirmar_sugestao(BASE, 1, TOKEN, 1, transport=httpx.MockTransport(handler))
    assert not r.ok and r.status == 0 and r.mensagem == ui.MSG_INDISPONIVEL


def test_id_vai_codificado_no_caminho():
    pedidos: list[httpx.Request] = []
    ui.confirmar_sugestao(BASE, 1, TOKEN, "1/../2", transport=_mock(404, {"detail": "x"}, pedidos))
    assert b"%2F" in pedidos[0].url.raw_path and b"/../" not in pedidos[0].url.raw_path


def test_telas_de_sugestoes_declaradas_no_app():
    fonte = (UI_DIR / "app.py").read_text(encoding="utf-8")
    assert '"Sugestões"' in fonte and "Nenhuma sugestão no momento." in fonte
    assert "Seu relato" in fonte and "Relacionados" in fonte and '"Desfazer"' in fonte
    assert '"Confirmar"' in fonte and '"Rejeitar"' in fonte
    assert "similaridade" not in fonte.lower()
