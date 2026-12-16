"""Funcoes de busca de relatos (fase 7, subtarefa 7.1).

Usa a fixture `mundo` (dados com commit): o FULLTEXT do InnoDB so enxerga linhas confirmadas.
"""

import pytest

from knowledge_hub.modules.relatos import service


def _ids(pares):
    return [i for i, _ in pares]


@pytest.fixture
def cenario(mundo):
    a = mundo.usuario("Ana")
    b = mundo.usuario("Beto")
    ids = {
        "priv": mundo.relato(a, "Zangado privado", "palavraunica no conteudo", "privado"),
        "col": mundo.relato(a, "Zangado colecao", "palavraunica no conteudo", "colecao"),
        "pub": mundo.relato(a, "Zangado publico", "palavraunica no conteudo", "publico"),
        "do_b": mundo.relato(b, "Zangado de Beto", "palavraunica no conteudo", "privado"),
    }
    return mundo, a, b, ids


def test_acha_por_palavra_do_titulo_e_do_conteudo(mundo):
    a = mundo.usuario()
    r1 = mundo.relato(a, "Lentidão no sistema", "texto qualquer")
    r2 = mundo.relato(a, "Outro assunto", "o relatório demora para abrir")
    assert _ids(service.buscar_textual(mundo.db, a.id, "lentidao")) == [r1]
    assert _ids(service.buscar_textual(mundo.db, a.id, "RELATORIO")) == [r2]
    assert _ids(service.buscar_textual(mundo.db, a.id, "Lentidão")) == [r1]


def test_devolve_pontuacao_positiva_ordenada(mundo):
    a = mundo.usuario()
    mundo.relato(a, "banco", "banco de dados lento")
    mundo.relato(a, "banco banco banco", "banco banco")
    pares = service.buscar_textual(mundo.db, a.id, "banco")
    assert len(pares) == 2 and all(p > 0 for _, p in pares)
    assert pares[0][1] >= pares[1][1]


@pytest.mark.parametrize("q", ["+", "-", "*", '"', "%", '+lentidao -outro* "a b" %', "(", ")", "@", "<>~", "\\", "'"])
def test_consulta_com_operadores_nao_da_erro(mundo, q):
    a = mundo.usuario()
    mundo.relato(a, "Lentidão no sistema", "texto")
    service.buscar_textual(mundo.db, a.id, q)  # nao levanta


def test_operadores_nao_mudam_o_sentido(mundo):
    a = mundo.usuario()
    r1 = mundo.relato(a, "gatos", "texto sobre gatos")
    mundo.relato(a, "cachorros", "texto sobre cachorros")
    # em modo natural, "-cachorros" nao exclui nada nem "+" exige nada: so a palavra conta
    assert r1 in _ids(service.buscar_textual(mundo.db, a.id, "gatos -cachorros"))
    assert r1 in _ids(service.buscar_textual(mundo.db, a.id, "+gatos*"))
    assert _ids(service.buscar_textual(mundo.db, a.id, "%")) == []


def test_consulta_vazia_nao_acha_nada(mundo):
    a = mundo.usuario()
    mundo.relato(a, "algo", "algo")
    assert service.buscar_textual(mundo.db, a.id, "   ") == []


MATRIZ = [
    # (quem, ids visiveis entre priv, col, pub, do_b)
    ("A", {"priv", "col", "pub"}),
    ("B", {"pub", "do_b"}),
]


@pytest.mark.parametrize(("quem", "esperado"), MATRIZ)
def test_textual_respeita_visibilidade(cenario, quem, esperado):
    mundo, a, b, ids = cenario
    usuario = a if quem == "A" else b
    achados = set(_ids(service.buscar_textual(mundo.db, usuario.id, "palavraunica")))
    assert achados == {ids[k] for k in esperado}


@pytest.mark.parametrize(("quem", "esperado"), MATRIZ)
def test_subconsulta_e_resumos_respeitam_visibilidade(cenario, quem, esperado):
    mundo, a, b, ids = cenario
    usuario = a if quem == "A" else b
    visiveis = set(mundo.db.scalars(service.subconsulta_visiveis(usuario.id)))
    assert {ids[k] for k in esperado} <= visiveis
    assert not {ids[k] for k in ids} - {ids[k] for k in esperado} & visiveis
    resumos = service.resumos_por_ids(mundo.db, usuario.id, list(ids.values()))
    assert {r.id for r in resumos} == {ids[k] for k in esperado}


def test_membro_de_colecao_coletiva_ve_relato_colecao(cenario):
    mundo, a, b, ids = cenario
    c = mundo.usuario("Caio")
    mundo.colecao_coletiva(a, membros=[c], relatos=[ids["col"]])
    # B nao e membro; C e membro
    assert ids["col"] not in _ids(service.buscar_textual(mundo.db, b.id, "palavraunica"))
    assert ids["col"] in _ids(service.buscar_textual(mundo.db, c.id, "palavraunica"))
    assert ids["col"] in set(mundo.db.scalars(service.subconsulta_visiveis(c.id)))
    assert ids["col"] not in set(mundo.db.scalars(service.subconsulta_visiveis(b.id)))
    assert ids["col"] in {r.id for r in service.resumos_por_ids(mundo.db, c.id, [ids["col"]])}
    assert service.resumos_por_ids(mundo.db, b.id, [ids["col"]]) == []
    # privado de A continua invisivel para o membro
    assert ids["priv"] not in _ids(service.buscar_textual(mundo.db, c.id, "palavraunica"))


def test_filtros_escopo_e_visibilidade(cenario):
    mundo, a, b, ids = cenario
    q = "palavraunica"
    meus = _ids(service.buscar_textual(mundo.db, b.id, q, escopo="meus"))
    assert meus == [ids["do_b"]]
    so_publico = _ids(service.buscar_textual(mundo.db, b.id, q, visibilidade="publico"))
    assert so_publico == [ids["pub"]]
    assert set(mundo.db.scalars(service.subconsulta_visiveis(b.id, "meus"))) >= {ids["do_b"]}
    assert ids["pub"] not in set(mundo.db.scalars(service.subconsulta_visiveis(b.id, "meus")))
    assert set(mundo.db.scalars(service.subconsulta_visiveis(b.id, "todos", "privado"))) >= {ids["do_b"]}
    assert ids["pub"] not in set(mundo.db.scalars(service.subconsulta_visiveis(b.id, "todos", "privado")))


def test_limite_da_busca_textual(cenario):
    mundo, a, _, _ = cenario
    assert len(service.buscar_textual(mundo.db, a.id, "palavraunica", limite=2)) == 2


def test_resumos_descartam_invisivel_e_inexistente_e_mantem_a_ordem(cenario):
    mundo, a, b, ids = cenario
    ordem = [ids["pub"], 999_999_999, ids["priv"], ids["do_b"]]
    # para B: pub visivel, inexistente some, priv de A some, do_b visivel
    resumos = service.resumos_por_ids(mundo.db, b.id, ordem)
    assert [r.id for r in resumos] == [ids["pub"], ids["do_b"]]
    assert service.resumos_por_ids(mundo.db, b.id, []) == []
    assert service.resumos_por_ids(mundo.db, b.id, [ids["pub"], ids["pub"]]) == resumos[:1]
    r = resumos[0]
    assert r.trecho and r.titulo and r.autor_id == a.id
