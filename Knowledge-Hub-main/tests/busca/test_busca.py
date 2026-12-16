import logging

import pytest
from pydantic import ValidationError

from knowledge_hub.main import create_app
from knowledge_hub.modules.busca import config as busca_config
from knowledge_hub.modules.busca import service
from tests.busca.conftest import URL

PALAVRA = "zorbulax"
IGUAL = [1.0, 0.0, 0.0, 0.0]  # vetor identico ao da consulta do gerador falso


def _ids(resposta):
    assert resposta.status_code == 200, resposta.text
    return [i["relato"]["id"] for i in resposta.json()["itens"]]


def _buscar(cliente, headers, q=PALAVRA, **params):
    return cliente.get(URL, params={"q": q, **params}, headers=headers)


# --- RRF ---------------------------------------------------------------------------------------------------


def test_rrf_relato_nas_duas_listas_vence():
    # 5 e 7 aparecem nas duas; 9 so na primeira, 3 so na segunda
    ordem = [i for i, _ in service.fundir([[5, 9, 7], [7, 5, 3]])]
    # 5: 1/61 + 1/62 ; 7: 1/63 + 1/61 ; 9: 1/62 ; 3: 1/63
    assert ordem == [5, 7, 9, 3]


def test_rrf_pontuacao_exata_e_posicao_a_partir_de_1():
    pares = dict(service.fundir([[10, 20], [20]]))
    assert pares[10] == pytest.approx(1 / 61)
    assert pares[20] == pytest.approx(1 / 62 + 1 / 61)


def test_rrf_empate_vai_para_o_id_maior():
    # 1 e 2 em listas diferentes, mesma posicao: mesma pontuacao
    assert [i for i, _ in service.fundir([[1], [2]])] == [2, 1]


def test_rrf_relato_so_numa_lista_e_listas_vazias():
    assert [i for i, _ in service.fundir([[4, 3], []])] == [4, 3]
    assert service.fundir([[], []]) == []


# --- Normalizacao e 422 ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("bruto", "esperado"),
    [("  ola   mundo \t ", "ola mundo"), ("ｆｕｌｌ", "full"), ("a\nb", "a b")],
)
def test_normaliza_consulta(bruto, esperado):
    assert service.normalizar_consulta(bruto) == esperado


@pytest.mark.parametrize("bruto", ["", "   ", "x" * 201, "a\x00b", "a\x1bb"])
def test_consulta_invalida(bruto):
    with pytest.raises(service.ConsultaInvalida) as exc:
        service.normalizar_consulta(bruto)
    assert bruto.strip() not in str(exc.value) or not bruto.strip()


def test_consulta_de_200_caracteres_e_aceita():
    assert len(service.normalizar_consulta("x" * 200)) == 200


@pytest.mark.parametrize(
    "params",
    [
        {"q": ""},
        {"q": "   "},
        {"q": "SEGREDO" * 40},
        {"q": "SEGREDO\x00"},
        {"q": "SEGREDO", "modo": "SEGREDO"},
        {"q": "SEGREDO", "escopo": "SEGREDO"},
        {"q": "SEGREDO", "visibilidade": "SEGREDO"},
        {"q": "SEGREDO", "limite": 0},
        {"q": "SEGREDO", "limite": 51},
        {"q": "SEGREDO", "limite": "SEGREDO"},
        {},
    ],
)
def test_422_sem_eco_da_consulta(cliente, mundo, params):
    u = mundo.usuario()
    r = cliente.get(URL, params=params, headers=mundo.headers(u))
    assert r.status_code == 422
    assert "SEGREDO" not in r.text
    assert r.json()["detail"] == "Requisição inválida."


def test_sem_token_401(cliente):
    r = cliente.get(URL, params={"q": "x"})
    assert r.status_code == 401 and r.json() == {"detail": "Não autenticado."}


# --- Os tres modos -----------------------------------------------------------------------------------------


@pytest.fixture
def tres_relatos(mundo, vetor_de):
    """r1: palavra + vetor igual; r2: so a palavra; r3: so o vetor (parecido, sem a palavra)."""
    a = mundo.usuario("Ana")
    b = mundo.usuario("Beto")
    r1 = mundo.relato(a, f"{PALAVRA} completo", "texto", "publico")
    r2 = mundo.relato(a, f"{PALAVRA} so texto", "texto", "publico")
    r3 = mundo.relato(a, "outro assunto", "sem a palavra", "publico")
    vetor_de(r1, IGUAL)
    vetor_de(r2, [0, 0, 1, 0])  # longe da consulta: abaixo do corte
    vetor_de(r3, [0.9, 0.1, 0, 0])
    return b, (r1, r2, r3)


def test_modo_textual(cliente, mundo, tres_relatos, gerador):
    b, (r1, r2, r3) = tres_relatos
    r = _buscar(cliente, mundo.headers(b), modo="textual")
    assert set(_ids(r)) == {r1, r2}
    corpo = r.json()
    assert corpo["modo"] == "textual" and corpo["semantica_disponivel"] is True
    assert all(i["textual"] is True and i["similaridade"] is None for i in corpo["itens"])
    assert gerador.chamadas == []  # o modo textual nao chama o Ollama


def test_modo_semantico(cliente, mundo, tres_relatos, gerador):
    b, (r1, r2, r3) = tres_relatos
    r = _buscar(cliente, mundo.headers(b), modo="semantica")
    assert _ids(r) == [r1, r3]
    itens = r.json()["itens"]
    assert itens[0]["similaridade"] == 1.0 and 0.9 < itens[1]["similaridade"] < 1.0
    assert all(i["textual"] is False for i in itens)
    assert gerador.chamadas == [PALAVRA]


def test_modo_hibrido_e_o_padrao(cliente, mundo, tres_relatos):
    b, (r1, r2, r3) = tres_relatos
    r = _buscar(cliente, mundo.headers(b))
    ids = _ids(r)
    assert ids[0] == r1 and set(ids) == {r1, r2, r3}
    corpo = r.json()
    assert corpo["modo"] == "hibrida" and corpo["semantica_disponivel"] is True
    por_id = {i["relato"]["id"]: i for i in corpo["itens"]}
    assert por_id[r1]["textual"] is True and por_id[r1]["similaridade"] == 1.0
    assert por_id[r2]["textual"] is True and por_id[r2]["similaridade"] is None
    assert por_id[r3]["textual"] is False and por_id[r3]["similaridade"] is not None


def test_limite_corta_o_resultado(cliente, mundo, tres_relatos):
    b, _ = tres_relatos
    assert len(_ids(_buscar(cliente, mundo.headers(b), limite=2))) == 2
    assert len(_ids(_buscar(cliente, mundo.headers(b), limite=1))) == 1


def test_filtros_escopo_e_visibilidade(cliente, mundo, tres_relatos):
    b, _ = tres_relatos
    proprio = mundo.relato(b, f"{PALAVRA} de Beto", "x", "privado")
    h = mundo.headers(b)
    assert _ids(_buscar(cliente, h, modo="textual", escopo="meus")) == [proprio]
    assert proprio not in _ids(_buscar(cliente, h, modo="textual", visibilidade="publico"))
    assert _ids(_buscar(cliente, h, modo="textual", visibilidade="privado")) == [proprio]


def test_resposta_sem_email_sem_pontuacao_e_sem_total(cliente, mundo, tres_relatos):
    b, (r1, _, _) = tres_relatos
    r = _buscar(cliente, mundo.headers(b))
    corpo = r.json()
    assert set(corpo) == {"itens", "modo", "semantica_disponivel"}
    for item in corpo["itens"]:
        assert set(item) == {"relato", "similaridade", "textual"}
        assert set(item["relato"]) == {
            "id", "autor", "titulo", "trecho", "visibilidade", "criado_em", "atualizado_em"
        }
        assert set(item["relato"]["autor"]) == {"id", "nome"}
    assert "@" not in r.text
    assert corpo["itens"][0]["relato"]["autor"]["nome"] == "Ana"


def test_modelo_diferente_nao_entra_na_parte_semantica(cliente, mundo, vetor_de):
    a = mundo.usuario()
    rid = mundo.relato(a, "sem a palavra", "x", "publico")
    vetor_de(rid, IGUAL, modelo="modelo-antigo")
    assert _ids(_buscar(cliente, mundo.headers(a), modo="semantica")) == []


# --- Vazamento ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("modo", ["hibrida", "semantica", "textual"])
def test_relato_privado_de_outro_autor_nunca_aparece(cliente, mundo, vetor_de, modo):
    a = mundo.usuario("Ana")
    b = mundo.usuario("Beto")
    secreto = mundo.relato(a, f"{PALAVRA} segredo", f"{PALAVRA} {PALAVRA}", "privado")
    vetor_de(secreto, IGUAL)  # vetor identico ao da consulta e palavras exatas
    assert secreto not in _ids(_buscar(cliente, mundo.headers(b), modo=modo))
    assert secreto in _ids(_buscar(cliente, mundo.headers(a), modo=modo))  # o autor o encontra


@pytest.mark.parametrize("modo", ["hibrida", "semantica", "textual"])
def test_relato_colecao_so_para_membro(cliente, mundo, vetor_de, modo):
    a = mundo.usuario("Ana")
    membro = mundo.usuario("Membro")
    de_fora = mundo.usuario("Fora")
    rid = mundo.relato(a, f"{PALAVRA} colecao", PALAVRA, "colecao")
    vetor_de(rid, IGUAL)
    mundo.colecao_coletiva(a, membros=[membro], relatos=[rid])
    assert rid in _ids(_buscar(cliente, mundo.headers(membro), modo=modo))
    assert rid not in _ids(_buscar(cliente, mundo.headers(de_fora), modo=modo))


@pytest.mark.parametrize("modo", ["hibrida", "semantica", "textual"])
def test_relato_publico_aparece_para_outro_autor(cliente, mundo, vetor_de, modo):
    a = mundo.usuario("Ana")
    b = mundo.usuario("Beto")
    rid = mundo.relato(a, f"{PALAVRA} publico", PALAVRA, "publico")
    vetor_de(rid, IGUAL)
    assert rid in _ids(_buscar(cliente, mundo.headers(b), modo=modo))


# --- Ollama indisponivel -----------------------------------------------------------------------------------


def test_hibrida_cai_para_textual_com_aviso(cliente, mundo, tres_relatos, gerador):
    b, (r1, r2, r3) = tres_relatos
    gerador.fora_do_ar()
    r = _buscar(cliente, mundo.headers(b))
    assert r.status_code == 200
    assert set(_ids(r)) == {r1, r2}  # so a parte textual
    corpo = r.json()
    assert corpo["semantica_disponivel"] is False and corpo["modo"] == "hibrida"
    assert all(i["similaridade"] is None for i in corpo["itens"])


def test_semantica_responde_503_sem_detalhes(cliente, mundo, tres_relatos, gerador):
    b, _ = tres_relatos
    gerador.fora_do_ar()
    r = _buscar(cliente, mundo.headers(b), modo="semantica")
    assert r.status_code == 503
    assert r.json() == {"detail": "Busca semântica indisponível no momento."}


def test_resposta_invalida_do_ollama_tambem_degrada(cliente, mundo, tres_relatos, gerador):
    from knowledge_hub.modules.embeddings.ollama import ModeloAusente, OllamaRespostaInvalida

    b, (r1, r2, _) = tres_relatos
    for erro in (OllamaRespostaInvalida("json"), ModeloAusente("bge-m3")):
        gerador.erro = erro
        r = _buscar(cliente, mundo.headers(b))
        assert r.status_code == 200 and r.json()["semantica_disponivel"] is False
        assert _buscar(cliente, mundo.headers(b), modo="semantica").status_code == 503


def test_textual_nao_chama_o_gerador_nem_com_ollama_fora(cliente, mundo, tres_relatos, gerador):
    b, _ = tres_relatos
    gerador.fora_do_ar()
    assert _buscar(cliente, mundo.headers(b), modo="textual").status_code == 200
    assert gerador.chamadas == []


# --- A consulta nao vai para logs --------------------------------------------------------------------------

SEGREDO = "consultasecretaxyz"


def test_consulta_fora_dos_logs_da_aplicacao(cliente, mundo, tres_relatos, gerador, caplog):
    b, _ = tres_relatos
    h = mundo.headers(b)
    caplog.set_level(logging.DEBUG)
    _buscar(cliente, h, q=SEGREDO)  # sucesso
    gerador.fora_do_ar()
    _buscar(cliente, h, q=SEGREDO)  # degradada
    _buscar(cliente, h, q=SEGREDO, modo="semantica")  # 503
    _buscar(cliente, h, q=SEGREDO, modo="invalido")  # 422
    _buscar(cliente, h, q=SEGREDO + "\x00")  # 422
    # o httpx e o asyncio sao logs do cliente de teste (o TestClient), nao da aplicacao
    da_aplicacao = [r for r in caplog.records if not r.name.startswith(("httpx", "httpcore", "asyncio"))]
    assert any("OllamaIndisponivel" in r.getMessage() for r in da_aplicacao)  # ha o aviso, sem a consulta
    assert all(SEGREDO not in r.getMessage() for r in da_aplicacao)


def test_log_de_acesso_omite_a_query_da_busca(cliente, caplog):
    # `cliente` ja criou o app, que instala o filtro no logger de acesso do Uvicorn
    acesso = logging.getLogger("uvicorn.access")
    caplog.set_level(logging.INFO, logger="uvicorn.access")
    fmt = '%s - "%s %s HTTP/%s" %d'
    acesso.info(fmt, "127.0.0.1:1", "GET", f"/api/v1/busca?q={SEGREDO}&modo=textual", "1.1", 200)
    acesso.info(fmt, "127.0.0.1:1", "GET", "/api/v1/relatos?limite=5", "1.1", 200)
    acesso.info(fmt, "127.0.0.1:1", "GET", "/api/v1/busca", "1.1", 200)
    textos = [r.getMessage() for r in caplog.records]
    assert textos[0] == '127.0.0.1:1 - "GET /api/v1/busca?… HTTP/1.1" 200'
    assert SEGREDO not in caplog.text
    assert textos[1] == '127.0.0.1:1 - "GET /api/v1/relatos?limite=5 HTTP/1.1" 200'  # outras rotas intactas
    assert textos[2] == '127.0.0.1:1 - "GET /api/v1/busca HTTP/1.1" 200'


def test_filtro_de_acesso_e_instalado_uma_so_vez(auth_env):
    from knowledge_hub.modules.busca.router import FiltroConsultaNoLogDeAcesso

    create_app()
    create_app()
    filtros = [f for f in logging.getLogger("uvicorn.access").filters if isinstance(f, FiltroConsultaNoLogDeAcesso)]
    assert len(filtros) == 1


# --- Configuracao ------------------------------------------------------------------------------------------


def test_url_externa_impede_a_api_de_subir(auth_env, monkeypatch):
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://servidor-externo.example.com:11434")
    with pytest.raises(ValidationError) as exc:
        create_app()
    assert "servidor-externo" not in str(exc.value)


def test_padroes_da_configuracao(monkeypatch):
    for nome in ("BUSCA_OLLAMA_TIMEOUT", "BUSCA_SIMILARIDADE_MINIMA", "BUSCA_CANDIDATOS"):
        monkeypatch.delenv(nome, raising=False)
    c = busca_config.BuscaSettings()
    assert (c.busca_ollama_timeout, c.busca_similaridade_minima, c.busca_candidatos) == (15, 0.45, 100)


@pytest.mark.parametrize(
    ("nome", "valor"),
    [
        ("BUSCA_OLLAMA_TIMEOUT", "0"),
        ("BUSCA_OLLAMA_TIMEOUT", "61"),
        ("BUSCA_SIMILARIDADE_MINIMA", "-0.1"),
        ("BUSCA_SIMILARIDADE_MINIMA", "1.1"),
        ("BUSCA_CANDIDATOS", "9"),
        ("BUSCA_CANDIDATOS", "501"),
    ],
)
def test_configuracao_fora_da_faixa_e_recusada(monkeypatch, nome, valor):
    monkeypatch.setenv(nome, valor)
    with pytest.raises(ValidationError):
        busca_config.BuscaSettings()


def test_gerador_da_busca_usa_o_timeout_da_busca(monkeypatch):
    monkeypatch.setenv("BUSCA_OLLAMA_TIMEOUT", "9")
    monkeypatch.setenv("OLLAMA_TIMEOUT", "100")
    gerador = busca_config.get_gerador_de_consulta()
    assert gerador._config.ollama_timeout == 9
