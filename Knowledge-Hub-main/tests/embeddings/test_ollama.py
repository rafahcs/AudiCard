import math

import pytest

from knowledge_hub.core.fila import ServicoIndisponivel
from knowledge_hub.modules.embeddings.ollama import (
    ModeloAusente,
    OllamaGerador,
    OllamaIndisponivel,
    OllamaRespostaInvalida,
    desempacotar,
    empacotar,
    normalizar,
)
from tests.embeddings.conftest import config_local, norma, vetor_pequeno

D = 8


def _gerador(servidor, **kw):
    return OllamaGerador(config_local(servidor.porta, embedding_dimensao=D, **kw))


def test_corpo_enviado_e_vetor_normalizado(servidor_ollama):
    servidor_ollama.responder_vetor(vetor_pequeno(D), prompt_eval_count=12)
    r = _gerador(servidor_ollama).gerar("ola mundo")
    caminho, corpo, cab = servidor_ollama.pedidos[0]
    assert caminho == "/api/embed"
    assert corpo == {"model": "bge-m3", "input": "ola mundo", "truncate": True}
    assert cab["Content-Type"] == "application/json"
    valores = desempacotar(r.vetor)
    assert len(r.vetor) == D * 4 and r.dimensao == D
    assert abs(norma(valores) - 1) < 1e-5
    assert valores[0] == pytest.approx(0.6, abs=1e-6) and valores[1] == pytest.approx(0.8, abs=1e-6)
    assert (r.tokens, r.truncado) == (12, False)


def test_ida_e_volta_de_bytes():
    valores = [0.25, -0.5, 1.0, 0.0]
    assert desempacotar(empacotar(valores)) == valores
    assert empacotar([1.0]) == b"\x00\x00\x80\x3f"  # float32 little-endian


def test_normalizar_com_valores_enormes_nao_estoura():
    v = normalizar([1e300, 1e300])
    assert math.isclose(norma(v), 1.0, rel_tol=1e-9)


def test_truncado_pelo_prompt_eval_count(servidor_ollama):
    servidor_ollama.responder_vetor(vetor_pequeno(D), prompt_eval_count=100)
    assert _gerador(servidor_ollama, embedding_contexto=100).gerar("x").truncado is True
    servidor_ollama.responder_vetor(vetor_pequeno(D), prompt_eval_count=99)
    assert _gerador(servidor_ollama, embedding_contexto=100).gerar("x").truncado is False
    servidor_ollama.responder_vetor(vetor_pequeno(D))  # sem contagem
    r = _gerador(servidor_ollama, embedding_contexto=100).gerar("x")
    assert (r.tokens, r.truncado) == (None, False)


def test_proxy_do_ambiente_e_ignorado(servidor_ollama, monkeypatch):
    for nome in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(nome, "http://127.0.0.1:1")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    servidor_ollama.responder_vetor(vetor_pequeno(D))
    _gerador(servidor_ollama).gerar("x")  # com o proxy invalido, falharia
    assert len(servidor_ollama.pedidos) == 1


@pytest.mark.parametrize("status", [301, 302, 307, 308])
def test_redirecionamento_e_erro_que_conta_tentativa(servidor_ollama, status):
    servidor_ollama.status = status
    servidor_ollama.cabecalhos = {"Location": f"http://127.0.0.1:{servidor_ollama.porta}/outro"}
    with pytest.raises(OllamaRespostaInvalida) as exc:
        _gerador(servidor_ollama).gerar("x")
    assert exc.value.codigo == f"http_{status}"
    assert len(servidor_ollama.pedidos) == 1  # nao seguiu o redirecionamento


def test_conexao_recusada_e_indisponivel(porta_fechada):
    g = OllamaGerador(config_local(porta_fechada, embedding_dimensao=D))
    with pytest.raises(OllamaIndisponivel) as exc:
        g.gerar("x")
    assert isinstance(exc.value, ServicoIndisponivel)
    assert exc.value.motivo == "OllamaIndisponivel"


def test_tempo_esgotado_e_indisponivel(servidor_ollama):
    servidor_ollama.responder_vetor(vetor_pequeno(D))
    servidor_ollama.atraso = 2.5
    with pytest.raises(OllamaIndisponivel):
        _gerador(servidor_ollama, ollama_timeout=1).gerar("x")


@pytest.mark.parametrize("status", [500, 502, 503])
def test_http_5xx_e_indisponivel(servidor_ollama, status):
    servidor_ollama.status = status
    servidor_ollama.corpo = b'{"error":"boom com texto"}'
    with pytest.raises(OllamaIndisponivel):
        _gerador(servidor_ollama).gerar("x")


def test_404_de_modelo_ausente(servidor_ollama):
    servidor_ollama.status = 404
    servidor_ollama.corpo = b'{"error":"model \\"bge-m3\\" not found, try pulling it first"}'
    with pytest.raises(ModeloAusente) as exc:
        _gerador(servidor_ollama).gerar("x")
    assert isinstance(exc.value, OllamaIndisponivel)
    assert exc.value.motivo == "ModeloAusente"
    assert "ollama pull bge-m3" in exc.value.aviso


def test_404_sem_ser_modelo_ausente_conta_tentativa(servidor_ollama):
    servidor_ollama.status = 404
    servidor_ollama.corpo = b"404 page not found"
    with pytest.raises(OllamaRespostaInvalida) as exc:
        _gerador(servidor_ollama).gerar("x")
    assert exc.value.codigo == "http_404"


@pytest.mark.parametrize("status", [400, 401, 403, 422])
def test_4xx_conta_tentativa(servidor_ollama, status):
    servidor_ollama.status = status
    servidor_ollama.corpo = b"{}"
    with pytest.raises(OllamaRespostaInvalida) as exc:
        _gerador(servidor_ollama).gerar("x")
    assert exc.value.codigo == f"http_{status}"


@pytest.mark.parametrize(
    ("corpo", "codigo"),
    [
        (b"nao e json", "json"),
        (b"[1, 2]", "quantidade"),
        (b'{"embeddings": []}', "quantidade"),
        (b'{"embeddings": [[1,2,3,4,5,6,7,8],[1,2,3,4,5,6,7,8]]}', "quantidade"),
        (b'{"embeddings": [1,2,3,4,5,6,7,8]}', "quantidade"),
        (b'{"embeddings": [[1,2,3]]}', "dimensao"),
        (b'{"embeddings": [[1,2,3,4,5,6,7,8,9]]}', "dimensao"),
        (b'{"embeddings": [[NaN,2,3,4,5,6,7,8]]}', "valor"),
        (b'{"embeddings": [[Infinity,2,3,4,5,6,7,8]]}', "valor"),
        (b'{"embeddings": [["a",2,3,4,5,6,7,8]]}', "valor"),
        (b'{"embeddings": [[true,2,3,4,5,6,7,8]]}', "valor"),
        (b'{"embeddings": [[0,0,0,0,0,0,0,0]]}', "norma"),
    ],
)
def test_resposta_invalida(servidor_ollama, corpo, codigo):
    servidor_ollama.status = 200
    servidor_ollama.corpo = corpo
    with pytest.raises(OllamaRespostaInvalida) as exc:
        _gerador(servidor_ollama).gerar("x")
    assert exc.value.codigo == codigo
