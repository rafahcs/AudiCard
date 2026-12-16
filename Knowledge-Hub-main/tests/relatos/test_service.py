from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from knowledge_hub.modules.identidade import service as identidade
from knowledge_hub.modules.relatos import service
from knowledge_hub.modules.relatos.schemas import RelatoAlterarIn, RelatoCriarIn


def _novo(**kw):
    return RelatoCriarIn(**({"titulo": "Titulo", "conteudo": "Conteudo"} | kw))


@pytest.fixture
def a(criar_usuario_teste):
    return criar_usuario_teste(nome="Ana")[0]


@pytest.fixture
def b(criar_usuario_teste):
    return criar_usuario_teste(nome="Beto")[0]


def test_criar_define_autor_fonte_e_padrao_privado(db_session, a):
    r = service.criar(db_session, a.id, _novo())
    assert r.autor_id == a.id and r.fonte == "manual" and r.visibilidade == "privado"
    assert r.criado_em.tzinfo is not None


def test_schema_nao_aceita_autor_fonte_ou_desconhecido():
    for extra in ({"autor_id": 1}, {"fonte": "migracao"}, {"criado_em": "2026-01-01T00:00:00Z"}, {"x": 1}):
        with pytest.raises(ValidationError):
            _novo(**extra)
        with pytest.raises(ValidationError):
            RelatoAlterarIn(**extra)


@pytest.mark.parametrize(
    "campos",
    [
        {"titulo": ""},
        {"titulo": "   "},
        {"titulo": "x" * 201},
        {"conteudo": ""},
        {"conteudo": "  "},
        {"conteudo": "x" * 50_001},
        {"visibilidade": "outro"},
        {"ocorrido_em": datetime(2026, 1, 1)},
        {"metadados": {f"k{i}": 1 for i in range(31)}},
        {"metadados": {"": 1}},
        {"metadados": {"a-b": 1}},
        {"metadados": {"k" * 51: 1}},
        {"metadados": {"k": "x" * 1001}},
        {"metadados": {"k": [1]}},
        {"metadados": {"k": float("inf")}},
        {"metadados": {f"k{i}": "x" * 1000 for i in range(20)}},
    ],
)
def test_limites_rejeitados(campos):
    with pytest.raises(ValidationError):
        _novo(**campos)


def test_limites_aceitos_nas_bordas(db_session, a):
    dados = _novo(
        titulo="  " + "t" * 200 + "  ",
        conteudo="c" * 50_000,
        metadados={**{f"k{i}": i for i in range(29)}, "ok": "x" * 1000},
    )
    assert len(dados.titulo) == 200
    r = service.criar(db_session, a.id, dados)
    assert len(r.conteudo) == 50_000


def test_metadados_preservam_tipos(db_session, a):
    m = {"s": "x", "i": 3, "f": 1.5, "b": True, "n": None}
    r = service.criar(db_session, a.id, _novo(metadados=m))
    db_session.expire(r)
    assert r.metadados == m and r.metadados["b"] is True


def test_data_sem_fuso_e_erro(db_session, a):
    dados = RelatoCriarIn.model_construct(
        titulo="t", conteudo="c", visibilidade="privado", ocorrido_em=datetime(2026, 1, 1), metadados=None
    )
    with pytest.raises(ValueError):
        service.criar(db_session, a.id, dados)


def test_ocorrido_em_com_fuso_volta_utc(db_session, a):
    r = service.criar(db_session, a.id, _novo(ocorrido_em="2026-03-01T10:00:00-03:00"))
    db_session.expire(r)
    assert r.ocorrido_em == datetime(2026, 3, 1, 13, 0, tzinfo=UTC)


def test_alterar_parcial_e_limpar_campos(db_session, a):
    r = service.criar(
        db_session, a.id, _novo(ocorrido_em="2026-03-01T10:00:00Z", metadados={"k": 1})
    )
    antes = r.atualizado_em
    service.alterar(db_session, a.id, r.id, RelatoAlterarIn(titulo="Novo"))
    assert r.titulo == "Novo" and r.conteudo == "Conteudo" and r.metadados == {"k": 1}
    assert r.atualizado_em > antes
    service.alterar(db_session, a.id, r.id, RelatoAlterarIn(ocorrido_em=None, metadados=None))
    assert r.ocorrido_em is None and r.metadados is None
    assert r.autor_id == a.id and r.fonte == "manual"


def test_alterar_corpo_vazio_ou_null_invalido():
    for corpo in ({}, {"titulo": None}, {"conteudo": None}, {"visibilidade": None}):
        with pytest.raises(ValidationError):
            RelatoAlterarIn(**corpo)


def test_alterar_e_excluir_de_outro_autor(db_session, a, b):
    r = service.criar(db_session, a.id, _novo(visibilidade="publico"))
    with pytest.raises(service.AlteracaoNegada):
        service.alterar(db_session, b.id, r.id, RelatoAlterarIn(titulo="x"))
    with pytest.raises(service.AlteracaoNegada):
        service.excluir(db_session, b.id, r.id)
    p = service.criar(db_session, a.id, _novo())
    with pytest.raises(service.RelatoNaoEncontrado):
        service.alterar(db_session, b.id, p.id, RelatoAlterarIn(titulo="x"))
    with pytest.raises(service.RelatoNaoEncontrado):
        service.excluir(db_session, b.id, p.id)
    with pytest.raises(service.RelatoNaoEncontrado):
        service.obter(db_session, b.id, p.id)


def test_excluir_remove_a_linha(db_session, a):
    r = service.criar(db_session, a.id, _novo())
    service.excluir(db_session, a.id, r.id)
    with pytest.raises(service.RelatoNaoEncontrado):
        service.obter(db_session, a.id, r.id)


def test_paginacao_sem_repetir_nem_pular(db_session, a, b):
    criados = [
        service.criar(db_session, a.id, _novo(titulo=f"r{i}", visibilidade="publico" if i % 2 else "privado")).id
        for i in range(11)
    ]
    esperado = sorted((i for i in criados), reverse=True)
    vistos, cursor = [], None
    while True:
        linhas, cursor = service.listar(db_session, a.id, escopo="meus", limite=4, antes_de_id=cursor)
        vistos += [linha.id for linha in linhas]
        if cursor is None:
            break
    assert vistos == esperado
    # B so enxerga os publicos, tambem paginados
    vistos_b, cursor = [], None
    while True:
        linhas, cursor = service.listar(db_session, b.id, limite=2, antes_de_id=cursor)
        vistos_b += [linha.id for linha in linhas]
        if cursor is None:
            break
    assert vistos_b == [i for i in esperado if i in set(vistos_b)] and len(vistos_b) == 5


def test_ultima_pagina_exata_nao_tem_proximo(db_session, a):
    for i in range(4):
        service.criar(db_session, a.id, _novo(titulo=str(i)))
    linhas, proximo = service.listar(db_session, a.id, escopo="meus", limite=4)
    assert len(linhas) == 4 and proximo is None


def test_trecho_limitado_a_280(db_session, a):
    service.criar(db_session, a.id, _novo(conteudo="é" * 1000))
    linhas, _ = service.listar(db_session, a.id, escopo="meus", limite=1)
    assert len(linhas[0].trecho) == 280


def test_filtro_visibilidade_fica_dentro_do_visivel(db_session, a, b):
    service.criar(db_session, a.id, _novo(visibilidade="privado"))
    linhas, _ = service.listar(db_session, b.id, visibilidade="privado")
    assert linhas == []


def test_limite_invalido(db_session, a):
    for limite in (0, 101):
        with pytest.raises(ValueError):
            service.listar(db_session, a.id, limite=limite)


def test_nomes_por_ids(db_session, a, b):
    assert identidade.nomes_por_ids(db_session, []) == {}
    assert identidade.nomes_por_ids(db_session, [a.id, b.id, a.id, 999_999_999]) == {a.id: "Ana", b.id: "Beto"}
    assert service.nomes_dos_autores(db_session, [a.id]) == {a.id: "Ana"}
