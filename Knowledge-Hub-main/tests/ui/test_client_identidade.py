"""Cliente HTTP das rotas de senha, codigo de recuperacao, tokens de API e administracao (fase 10)."""

import json
import logging

import httpx
import pytest

from knowledge_hub_ui import client

BASE = "http://api:8000"
JWT = "jwt-secreto"


def _usar(resposta: httpx.Response | Exception):
    pedidos: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        pedidos.append(request)
        if isinstance(resposta, Exception):
            raise resposta
        return resposta

    return httpx.MockTransport(handler), pedidos


CHAMADAS = [
    ("recuperar_senha", lambda tr: client.recuperar_senha(BASE, 5, "a@x.com", "COD", "nova1", transport=tr),
     "POST", "/api/v1/auth/recuperar-senha", {"email": "a@x.com", "codigo": "COD", "senha_nova": "nova1"}, False),
    ("trocar_senha", lambda tr: client.trocar_senha(BASE, 5, JWT, "velha", "nova1", transport=tr),
     "POST", "/api/v1/usuarios/me/senha", {"senha_atual": "velha", "senha_nova": "nova1"}, True),
    ("gerar_codigo", lambda tr: client.gerar_codigo_recuperacao(BASE, 5, JWT, "velha", transport=tr),
     "POST", "/api/v1/usuarios/me/codigo-recuperacao", {"senha_atual": "velha"}, True),
    ("listar_tokens", lambda tr: client.listar_tokens_api(BASE, 5, JWT, transport=tr),
     "GET", "/api/v1/tokens-api", None, True),
    ("criar_token", lambda tr: client.criar_token_api(BASE, 5, JWT, "Audio", "2099-01-01T23:59:59+00:00", transport=tr),
     "POST", "/api/v1/tokens-api", {"nome": "Audio", "expira_em": "2099-01-01T23:59:59+00:00"}, True),
    ("criar_token_sem_data", lambda tr: client.criar_token_api(BASE, 5, JWT, "Audio", transport=tr),
     "POST", "/api/v1/tokens-api", {"nome": "Audio"}, True),
    ("revogar_token", lambda tr: client.revogar_token_api(BASE, 5, JWT, 7, transport=tr),
     "DELETE", "/api/v1/tokens-api/7", None, True),
    ("listar_usuarios", lambda tr: client.listar_usuarios(BASE, 5, JWT, transport=tr),
     "GET", "/api/v1/usuarios", None, True),
    ("criar_usuario", lambda tr: client.criar_usuario(BASE, 5, JWT, "n@x.com", "N", "senha1", transport=tr),
     "POST", "/api/v1/usuarios", {"email": "n@x.com", "nome": "N", "senha": "senha1", "papel": "admin"}, True),
    ("definir_ativo", lambda tr: client.definir_ativo(BASE, 5, JWT, 4, False, transport=tr),
     "PATCH", "/api/v1/usuarios/4", {"ativo": False}, True),
    ("definir_senha", lambda tr: client.definir_senha(BASE, 5, JWT, 4, "temp1", transport=tr),
     "PUT", "/api/v1/usuarios/4/senha", {"senha_nova": "temp1"}, True),
]
IDS = [c[0] for c in CHAMADAS]


@pytest.mark.parametrize(("nome", "chamar", "metodo", "caminho", "corpo", "autenticada"), CHAMADAS, ids=IDS)
def test_cada_rota_usa_metodo_caminho_corpo_e_cabecalho_certos(nome, chamar, metodo, caminho, corpo, autenticada):
    transporte, pedidos = _usar(httpx.Response(200, json={"ok": True}))
    r = chamar(transporte)
    assert r.ok and r.dados == {"ok": True}
    (pedido,) = pedidos
    assert (pedido.method, pedido.url.path) == (metodo, caminho)
    assert (json.loads(pedido.content) if pedido.content else None) == corpo
    assert pedido.url.query == b""  # nada de segredo em query
    assert pedido.headers.get("authorization") == (f"Bearer {JWT}" if autenticada else None)


@pytest.mark.parametrize(("nome", "chamar", "metodo", "caminho", "corpo", "autenticada"), CHAMADAS, ids=IDS)
def test_204_e_sucesso_sem_corpo(nome, chamar, metodo, caminho, corpo, autenticada):
    transporte, _ = _usar(httpx.Response(204))
    r = chamar(transporte)
    assert r.ok and r.status == 204 and r.dados is None


@pytest.mark.parametrize("status", [400, 401, 403, 404, 409, 422])
@pytest.mark.parametrize(("nome", "chamar", "metodo", "caminho", "corpo", "autenticada"), CHAMADAS, ids=IDS)
def test_erros_da_api_voltam_com_a_mensagem_como_veio(nome, chamar, metodo, caminho, corpo, autenticada, status):
    transporte, _ = _usar(httpx.Response(status, json={"detail": "Mensagem da API."}))
    r = chamar(transporte)
    assert not r.ok and r.status == status and r.mensagem == "Mensagem da API."
    assert r.nao_autenticado is (status == 401)


def test_erro_sem_detail_usa_a_mensagem_generica():
    transporte, _ = _usar(httpx.Response(422, json={"detail": [{"msg": "x", "input": "senha-em-eco"}]}))
    r = client.trocar_senha(BASE, 5, JWT, "a", "b", transport=transporte)
    assert r.mensagem == client.MSG_ERRO_GENERICO and "senha-em-eco" not in r.mensagem


@pytest.mark.parametrize("erro", [httpx.ConnectError("api:8000 recusou senha-secreta"), RuntimeError("senha-secreta")])
@pytest.mark.parametrize(("nome", "chamar", "metodo", "caminho", "corpo", "autenticada"), CHAMADAS, ids=IDS)
def test_erro_de_rede_nao_propaga_nem_vaza_segredo_no_log(nome, chamar, metodo, caminho, corpo, autenticada, erro, caplog):
    caplog.set_level(logging.DEBUG)
    transporte, _ = _usar(erro)
    r = chamar(transporte)
    assert not r.ok and r.status == 0 and r.mensagem == client.MSG_INDISPONIVEL
    for segredo in ("senha-secreta", JWT, "nova1", "velha", "temp1", "COD", "api:8000"):
        assert segredo not in caplog.text


def test_cadastro_devolve_o_codigo_de_recuperacao_e_me_o_indicador():
    transporte, _ = _usar(httpx.Response(201, json={"id": 1, "codigo_recuperacao": "AAAAA-BBBBB-CCCCC-DDDDD"}))
    r = client.cadastrar(BASE, 5, "a@x.com", "A", "senha1", transport=transporte)
    assert r.ok and r.dados["codigo_recuperacao"] == "AAAAA-BBBBB-CCCCC-DDDDD"
    transporte, _ = _usar(httpx.Response(200, json={"id": 1, "tem_codigo_recuperacao": False}))
    assert client.meu_usuario(BASE, 5, JWT, transport=transporte).dados["tem_codigo_recuperacao"] is False


def test_id_vai_codificado_no_caminho():
    transporte, pedidos = _usar(httpx.Response(204))
    client.definir_senha(BASE, 5, JWT, "4/../1", "temp1", transport=transporte)
    assert pedidos[0].url.raw_path == b"/api/v1/usuarios/4%2F..%2F1/senha"
