"""Parte semantica da busca (fase 7, subtarefa 7.2): `mais_proximos` e `vetor_da_consulta`."""

from array import array

import pytest

from knowledge_hub.modules.embeddings import service
from knowledge_hub.modules.embeddings.models import RelatoEmbedding
from knowledge_hub.modules.embeddings.ollama import (
    ModeloAusente,
    OllamaIndisponivel,
    OllamaRespostaInvalida,
    empacotar,
    normalizar,
)
from knowledge_hub.modules.relatos import service as relatos
from tests.embeddings.conftest import config_local, inserir_relato, vetor_pequeno

D = 4


def _unit(*valores: float) -> list[float]:
    return normalizar(list(valores))


def _gravar(db, relato_id, valores, modelo="bge-m3"):
    db.add(
        RelatoEmbedding(
            relato_id=relato_id,
            modelo=modelo,
            dimensao=len(valores),
            vetor=empacotar(valores),
            texto_hash="0" * 64,
            tokens=None,
            truncado=False,
        )
    )
    db.flush()


def _consulta(*valores: float) -> array:
    return array("f", _unit(*valores))


def _proximos(db, usuario_id, consulta, **kw):
    kw.setdefault("limite", 100)
    kw.setdefault("similaridade_minima", 0.0)
    kw.setdefault("modelo", "bge-m3")
    return service.mais_proximos(db, consulta, restrito_a=relatos.subconsulta_visiveis(usuario_id), **kw)


@pytest.fixture
def tres(db_session, autor):
    """Tres relatos do autor com vetores a angulos diferentes da consulta (1, 0, 0, 0)."""
    ids = {}
    for nome, vetor in (("igual", (1, 0, 0, 0)), ("perto", (3, 4, 0, 0)), ("longe", (0, 0, 1, 0))):
        ids[nome] = inserir_relato(db_session, autor.id, nome)
        _gravar(db_session, ids[nome], _unit(*vetor))
    return ids


def test_ordena_pelo_cosseno(db_session, autor, tres):
    pares = _proximos(db_session, autor.id, _consulta(1, 0, 0, 0))
    assert [i for i, _ in pares] == [tres["igual"], tres["perto"], tres["longe"]]
    assert pares[0][1] == pytest.approx(1.0, abs=1e-6)
    assert pares[1][1] == pytest.approx(0.6, abs=1e-6)
    assert pares[2][1] == pytest.approx(0.0, abs=1e-6)


def test_respeita_o_limite(db_session, autor, tres):
    pares = _proximos(db_session, autor.id, _consulta(1, 0, 0, 0), limite=2)
    assert [i for i, _ in pares] == [tres["igual"], tres["perto"]]


def test_respeita_o_corte_minimo(db_session, autor, tres):
    pares = _proximos(db_session, autor.id, _consulta(1, 0, 0, 0), similaridade_minima=0.5)
    assert [i for i, _ in pares] == [tres["igual"], tres["perto"]]
    # o corte vale para o cosseno de cada vetor: com a consulta (0, 1, 0, 0), so "perto" (0,8) passa de 0,7
    pares = _proximos(db_session, autor.id, _consulta(0, 1, 0, 0), similaridade_minima=0.7)
    assert [i for i, _ in pares] == [tres["perto"]]


def test_ignora_vetor_de_outro_modelo(db_session, autor, tres):
    outro = inserir_relato(db_session, autor.id, "outro modelo")
    _gravar(db_session, outro, _unit(1, 0, 0, 0), modelo="outro-modelo")
    ids = [i for i, _ in _proximos(db_session, autor.id, _consulta(1, 0, 0, 0))]
    assert outro not in ids
    assert [i for i, _ in _proximos(db_session, autor.id, _consulta(1, 0, 0, 0), modelo="outro-modelo")] == [outro]


def test_ignora_vetor_de_outra_dimensao(db_session, autor, tres):
    esquisito = inserir_relato(db_session, autor.id, "dimensao diferente")
    _gravar(db_session, esquisito, _unit(1, 0, 0))
    ids = [i for i, _ in _proximos(db_session, autor.id, _consulta(1, 0, 0, 0))]
    assert esquisito not in ids and tres["igual"] in ids


def test_sem_vetores_devolve_vazio(db_session, autor):
    inserir_relato(db_session, autor.id, "sem vetor")
    assert _proximos(db_session, autor.id, _consulta(1, 0, 0, 0)) == []


def test_empate_de_similaridade_prefere_o_id_maior(db_session, autor):
    a = inserir_relato(db_session, autor.id, "a")
    b = inserir_relato(db_session, autor.id, "b")
    for i in (a, b):
        _gravar(db_session, i, _unit(1, 0, 0, 0))
    assert [i for i, _ in _proximos(db_session, autor.id, _consulta(1, 0, 0, 0))] == [b, a]


def test_nao_carrega_vetor_nao_autorizado(db_session, criar_usuario_teste, monkeypatch):
    a, _ = criar_usuario_teste(nome="Ana")
    b, _ = criar_usuario_teste(nome="Beto")
    privado_de_a = inserir_relato(db_session, a.id, "segredo de A")
    do_b = inserir_relato(db_session, b.id, "de B")
    _gravar(db_session, privado_de_a, _unit(1, 0, 0, 0))  # identico a consulta
    _gravar(db_session, do_b, _unit(0, 1, 0, 0))

    lidos: list[bytes] = []
    original = service._ler_vetor

    def espiao(dados: bytes):
        lidos.append(bytes(dados))
        return original(dados)

    monkeypatch.setattr(service, "_ler_vetor", espiao)
    pares = _proximos(db_session, b.id, _consulta(1, 0, 0, 0))
    assert [i for i, _ in pares] == [do_b]
    # so o vetor autorizado foi lido da memoria do banco; o de A nem chegou a API
    assert lidos == [empacotar(_unit(0, 1, 0, 0))]
    assert empacotar(_unit(1, 0, 0, 0)) not in lidos


def test_restringe_ao_escopo_pedido(db_session, autor):
    meu = inserir_relato(db_session, autor.id, "meu")
    _gravar(db_session, meu, _unit(1, 0, 0, 0))
    vazia = relatos.subconsulta_visiveis(autor.id, "todos", "publico")
    assert service.mais_proximos(
        db_session, _consulta(1, 0, 0, 0), restrito_a=vazia, modelo="bge-m3", limite=10, similaridade_minima=0
    ) == []


# --- vetor_da_consulta e gerador de consulta --------------------------------------------------------------


def _gerador(servidor, timeout=5):
    return service.criar_gerador_de_consulta(timeout, config_local(servidor.porta, embedding_dimensao=8))


def test_vetor_da_consulta_devolve_vetor_normalizado(servidor_ollama):
    servidor_ollama.responder_vetor(vetor_pequeno(8))
    vetor = service.vetor_da_consulta(_gerador(servidor_ollama), "demora para abrir")
    assert isinstance(vetor, array) and len(vetor) == 8
    assert vetor[0] == pytest.approx(0.6, abs=1e-6) and vetor[1] == pytest.approx(0.8, abs=1e-6)
    assert servidor_ollama.pedidos[0][1]["input"] == "demora para abrir"
    assert servidor_ollama.pedidos[0][1]["model"] == "bge-m3"


def test_gerador_de_consulta_usa_o_timeout_da_busca(servidor_ollama):
    gerador = _gerador(servidor_ollama, timeout=7)
    assert gerador._config.ollama_timeout == 7
    assert gerador._config.embedding_model == "bge-m3"  # o mesmo modelo da indexacao


def test_timeout_da_busca_esgota_a_espera(servidor_ollama):
    servidor_ollama.responder_vetor(vetor_pequeno(8))
    servidor_ollama.atraso = 2.5
    with pytest.raises(OllamaIndisponivel):
        service.vetor_da_consulta(_gerador(servidor_ollama, timeout=1), "x")


def test_gerador_de_consulta_mantem_a_lista_de_hosts_locais():
    from pydantic import ValidationError

    from knowledge_hub.modules.embeddings.config import EmbeddingSettings

    with pytest.raises(ValidationError):
        service.criar_gerador_de_consulta(5, EmbeddingSettings.model_construct(ollama_base_url="http://exemplo.com"))


def test_propaga_ollama_indisponivel(porta_fechada):
    gerador = service.criar_gerador_de_consulta(2, config_local(porta_fechada, embedding_dimensao=8))
    with pytest.raises(OllamaIndisponivel):
        service.vetor_da_consulta(gerador, "x")


def test_propaga_modelo_ausente(servidor_ollama):
    servidor_ollama.status = 404
    servidor_ollama.corpo = b'{"error":"model \\"bge-m3\\" not found, try pulling it first"}'
    with pytest.raises(ModeloAusente):
        service.vetor_da_consulta(_gerador(servidor_ollama), "x")


def test_propaga_resposta_invalida(servidor_ollama):
    servidor_ollama.status = 200
    servidor_ollama.corpo = b"nao e json"
    with pytest.raises(OllamaRespostaInvalida):
        service.vetor_da_consulta(_gerador(servidor_ollama), "x")
