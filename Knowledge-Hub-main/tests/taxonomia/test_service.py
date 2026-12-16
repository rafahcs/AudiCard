import pytest
from pydantic import ValidationError

from knowledge_hub.modules.taxonomia import service
from knowledge_hub.modules.taxonomia.schemas import (
    ConceitoAlterarIn,
    ConceitoCriarIn,
    TermoCriarIn,
    TermoInvalido,
    normalizar_termo,
)


def _nomes(db, conceito):
    return [(t.termo, bool(t.preferido)) for t in service.termos_de(db, [conceito.id])[conceito.id]]


# --- normalizacao -----------------------------------------------------------------------------

def test_normalizacao_espacos_e_nfkc_preservando_grafia():
    assert normalizar_termo("  Lentidão \t de   tela  ") == "Lentidão de tela"
    assert normalizar_termo("ＡＢＣ") == "ABC"  # NFKC: largura total
    assert normalizar_termo("a b") == "a b"  # espaco nao separavel
    assert normalizar_termo("Pão") == "Pão"  # acento e caixa preservados


@pytest.mark.parametrize("ruim", ["", "   ", "x" * 101, "a\x00b", "a​b"])
def test_normalizacao_recusa_invalidos(ruim):
    with pytest.raises(TermoInvalido):
        normalizar_termo(ruim)


def test_normalizacao_limite_de_100_apos_normalizar():
    assert len(normalizar_termo("  " + "x" * 100 + "  ")) == 100


def test_schema_recusa_repeticao_na_propria_lista():
    with pytest.raises(ValidationError):
        ConceitoCriarIn(termo_preferido="Lentidão", sinonimos=["demora", "LENTIDAO"])
    with pytest.raises(ValidationError):
        ConceitoCriarIn(termo_preferido="A", sinonimos=["b", "B "])


def test_schema_limite_de_sinonimos_e_campos_extras():
    ConceitoCriarIn(termo_preferido="x", sinonimos=[f"s{i}" for i in range(49)])
    with pytest.raises(ValidationError):
        ConceitoCriarIn(termo_preferido="x", sinonimos=[f"s{i}" for i in range(50)])
    with pytest.raises(ValidationError):
        ConceitoCriarIn(termo_preferido="x", criado_por=1)
    with pytest.raises(ValidationError):
        ConceitoAlterarIn()


# --- criar ------------------------------------------------------------------------------------

def test_criar_com_sinonimos(db_session, usuarios, novo_conceito):
    a = usuarios["A"][0]
    c = novo_conceito(a, "  Lentidão  ", ["demora", " Travando "], "nota")
    assert c.criado_por == a.id and c.descricao == "nota"
    assert _nomes(db_session, c) == [("Lentidão", True), ("demora", False), ("Travando", False)]


def test_criar_termo_de_outro_conceito_identifica_o_dono(db_session, usuarios, novo_conceito):
    a, b = usuarios["A"][0], usuarios["B"][0]
    c1 = novo_conceito(a)
    with pytest.raises(service.TermoJaExiste) as exc:
        novo_conceito(b, "Outro", ["DEMORA"])
    assert exc.value.conceito_id == c1.id
    # nada foi gravado do conceito recusado
    assert service.conceito_por_termo(db_session, "Outro") is None


def test_termo_preferido_conflita_ignorando_acento_e_caixa(db_session, usuarios, novo_conceito):
    a = usuarios["A"][0]
    c1 = novo_conceito(a)
    with pytest.raises(service.TermoJaExiste) as exc:
        novo_conceito(a, "lentidao", [])
    assert exc.value.conceito_id == c1.id


# --- preferido --------------------------------------------------------------------------------

def test_trocar_preferido_sempre_exatamente_um(db_session, usuarios, novo_conceito):
    a = usuarios["A"][0]
    c = novo_conceito(a)
    termos = service.termos_de(db_session, [c.id])[c.id]
    demora = next(t for t in termos if t.termo == "demora")
    service.definir_preferido(db_session, a.id, False, c.id, demora.id)
    resultado = _nomes(db_session, c)
    assert resultado[0] == ("demora", True)
    assert sum(1 for _, p in resultado if p) == 1
    assert ("Lentidão", False) in resultado
    # trocar para o que ja e preferido nao muda nada
    service.definir_preferido(db_session, a.id, False, c.id, demora.id)
    assert sum(1 for _, p in _nomes(db_session, c) if p) == 1


def test_nao_remove_o_preferido_mas_remove_sinonimo(db_session, usuarios, novo_conceito):
    a = usuarios["A"][0]
    c = novo_conceito(a)
    termos = service.termos_de(db_session, [c.id])[c.id]
    with pytest.raises(service.PreferidoNaoRemove):
        service.remover_termo(db_session, a.id, False, c.id, termos[0].id)
    service.remover_termo(db_session, a.id, False, c.id, termos[1].id)
    assert len(_nomes(db_session, c)) == 2


def test_termo_de_outro_conceito_na_rota_de_termo_e_404(db_session, usuarios, novo_conceito):
    a = usuarios["A"][0]
    c1 = novo_conceito(a)
    c2 = novo_conceito(a, "Login", ["entrar"])
    t2 = service.termos_de(db_session, [c2.id])[c2.id][1]
    with pytest.raises(service.TermoNaoEncontrado):
        service.remover_termo(db_session, a.id, False, c1.id, t2.id)
    with pytest.raises(service.TermoNaoEncontrado):
        service.definir_preferido(db_session, a.id, False, c1.id, t2.id)


# --- adicionar termo e limites ----------------------------------------------------------------

def test_adicionar_termo(db_session, usuarios, novo_conceito):
    a = usuarios["A"][0]
    c = novo_conceito(a)
    service.adicionar_termo(db_session, a.id, False, c.id, "lerdeza")
    assert ("lerdeza", False) in _nomes(db_session, c)


def test_adicionar_termo_repetido(db_session, usuarios, novo_conceito):
    a = usuarios["A"][0]
    c1 = novo_conceito(a)
    c2 = novo_conceito(a, "Login", ["entrar"])
    with pytest.raises(service.TermoJaExiste) as exc:
        service.adicionar_termo(db_session, a.id, False, c2.id, "Demora")
    assert exc.value.conceito_id == c1.id and not exc.value.neste_conceito
    with pytest.raises(service.TermoJaExiste) as exc:
        service.adicionar_termo(db_session, a.id, False, c2.id, "ENTRAR")
    assert exc.value.conceito_id == c2.id and exc.value.neste_conceito


def test_limite_de_termos_por_conceito(db_session, usuarios, novo_conceito, monkeypatch):
    a = usuarios["A"][0]
    monkeypatch.setattr(service, "MAX_TERMOS_POR_CONCEITO", 3)
    c = novo_conceito(a)  # 3 termos
    with pytest.raises(service.LimiteExcedido):
        service.adicionar_termo(db_session, a.id, False, c.id, "mais um")


def test_limite_de_50_termos_real(db_session, usuarios):
    a = usuarios["A"][0]
    c = service.criar(
        db_session, a.id, ConceitoCriarIn(termo_preferido="p", sinonimos=[f"s{i}" for i in range(49)])
    )
    assert len(_nomes(db_session, c)) == 50
    with pytest.raises(service.LimiteExcedido):
        service.adicionar_termo(db_session, a.id, False, c.id, "extra")


def test_limite_de_conceitos_por_relato(db_session, usuarios, novo_conceito, novo_relato, monkeypatch):
    a = usuarios["A"][0]
    monkeypatch.setattr(service, "MAX_CONCEITOS_POR_RELATO", 2)
    r = novo_relato(a)
    cs = [novo_conceito(a, f"C{i}", []) for i in range(3)]
    service.ligar(db_session, a.id, r.id, cs[0].id)
    service.ligar(db_session, a.id, r.id, cs[1].id)
    service.ligar(db_session, a.id, r.id, cs[1].id)  # idempotente, nao conta como novo
    with pytest.raises(service.LimiteExcedido):
        service.ligar(db_session, a.id, r.id, cs[2].id)


# --- permissoes (secao 4) ---------------------------------------------------------------------

def test_permissoes_de_edicao_criador_admin_e_outro(db_session, usuarios, novo_conceito):
    a, b, d = usuarios["A"][0], usuarios["B"][0], usuarios["D"][0]
    c = novo_conceito(a)
    termos = service.termos_de(db_session, [c.id])[c.id]
    sin = termos[1]
    assert service.pode_editar(c, a.id, False) and service.pode_editar(c, d.id, True)
    assert not service.pode_editar(c, b.id, False)
    with pytest.raises(service.SemPermissao):
        service.alterar(db_session, b.id, False, c.id, ConceitoAlterarIn(descricao="x"))
    with pytest.raises(service.SemPermissao):
        service.adicionar_termo(db_session, b.id, False, c.id, "novo")
    with pytest.raises(service.SemPermissao):
        service.remover_termo(db_session, b.id, False, c.id, sin.id)
    with pytest.raises(service.SemPermissao):
        service.definir_preferido(db_session, b.id, False, c.id, sin.id)
    with pytest.raises(service.SemPermissao):
        service.excluir(db_session, b.id, False, c.id)
    service.alterar(db_session, d.id, True, c.id, ConceitoAlterarIn(descricao="do admin"))
    assert c.descricao == "do admin"
    service.alterar(db_session, a.id, False, c.id, ConceitoAlterarIn(descricao=None))
    assert c.descricao is None


def test_so_o_autor_liga_e_desliga(db_session, usuarios, novo_conceito, novo_relato):
    a, b, d = usuarios["A"][0], usuarios["B"][0], usuarios["D"][0]
    c = novo_conceito(a)
    publico = novo_relato(a, "publico")
    privado = novo_relato(a, "privado")
    with pytest.raises(service.SemPermissao):
        service.ligar(db_session, b.id, publico.id, c.id)
    with pytest.raises(service.SemPermissao):
        service.ligar(db_session, d.id, publico.id, c.id)  # admin nao tem privilegio sobre relatos
    with pytest.raises(service.RelatoNaoEncontrado):
        service.ligar(db_session, b.id, privado.id, c.id)
    with pytest.raises(service.ConceitoNaoEncontrado):
        service.ligar(db_session, a.id, publico.id, 999_999_999)
    service.ligar(db_session, a.id, publico.id, c.id)
    with pytest.raises(service.SemPermissao):
        service.desligar(db_session, b.id, publico.id, c.id)
    with pytest.raises(service.RelatoNaoEncontrado):
        service.desligar(db_session, b.id, privado.id, c.id)
    service.desligar(db_session, a.id, publico.id, c.id)
    service.desligar(db_session, a.id, publico.id, c.id)  # idempotente
    assert service.conceitos_do_relato(db_session, a.id, publico.id) == []


# --- exclusao ---------------------------------------------------------------------------------

def test_excluir_conceito_em_uso_e_recusado_e_livre_e_apagado(db_session, usuarios, novo_conceito, novo_relato):
    a = usuarios["A"][0]
    em_uso = novo_conceito(a, "Em uso", ["x1"])
    livre = novo_conceito(a, "Livre", ["x2"])
    r = novo_relato(a)
    service.ligar(db_session, a.id, r.id, em_uso.id)
    with pytest.raises(service.ConceitoEmUso):
        service.excluir(db_session, a.id, False, em_uso.id)
    service.excluir(db_session, a.id, False, livre.id)
    with pytest.raises(service.ConceitoNaoEncontrado):
        service.obter(db_session, livre.id)
    assert service.conceito_por_termo(db_session, "x2") is None
    service.desligar(db_session, a.id, r.id, em_uso.id)
    service.excluir(db_session, a.id, False, em_uso.id)


# --- busca ------------------------------------------------------------------------------------

def test_busca_por_trecho_ignora_caixa_e_acento(db_session, usuarios, novo_conceito):
    a = usuarios["A"][0]
    c = novo_conceito(a)
    novo_conceito(a, "Login", ["entrar"])
    ids = [x.id for x in service.listar(db_session, q="DEMO")[0]]
    assert ids == [c.id]
    assert [x.id for x in service.listar(db_session, q="lentidao")[0]] == [c.id]


def test_busca_trata_percent_underscore_e_barra_como_literais(db_session, usuarios, novo_conceito):
    a = usuarios["A"][0]
    c_pct = novo_conceito(a, "100% pronto", [])
    c_und = novo_conceito(a, "a_b", [])
    c_bar = novo_conceito(a, "a\\b", [])
    novo_conceito(a, "axb", [])
    novo_conceito(a, "qualquer coisa", [])
    assert [x.id for x in service.listar(db_session, q="%")[0]] == [c_pct.id]
    assert [x.id for x in service.listar(db_session, q="a_b")[0]] == [c_und.id]
    assert [x.id for x in service.listar(db_session, q="\\")[0]] == [c_bar.id]
    assert len(service.listar(db_session)[0]) == 5


def test_listar_pagina_por_antes_de_id(db_session, usuarios, novo_conceito):
    a = usuarios["A"][0]
    cs = [novo_conceito(a, f"Conceito {i}", []) for i in range(3)]
    pagina, proximo = service.listar(db_session, limite=2)
    assert [c.id for c in pagina] == [cs[2].id, cs[1].id] and proximo == cs[1].id
    pagina2, proximo2 = service.listar(db_session, limite=2, antes_de_id=proximo)
    assert [c.id for c in pagina2] == [cs[0].id] and proximo2 is None
    with pytest.raises(ValueError):
        service.listar(db_session, limite=0)


# --- relatos por conceito / termo --------------------------------------------------------------

def test_relatos_por_termo_so_visiveis_e_mesmo_resultado_que_por_conceito(
    db_session, usuarios, novo_conceito, novo_relato
):
    a, b = usuarios["A"][0], usuarios["B"][0]
    c = novo_conceito(a)
    pub = novo_relato(a, "publico")
    priv = novo_relato(a, "privado")
    for r in (pub, priv):
        service.ligar(db_session, a.id, r.id, c.id)
    por_conceito, _ = service.listar_relatos(db_session, b.id, c.id)
    assert [x.id for x in por_conceito] == [pub.id]
    for termo in ("demora", "DEMORA", "demóra", "  Demora "):
        conceito, linhas, _ = service.listar_relatos_por_termo(db_session, b.id, termo)
        assert conceito.id == c.id and [x.id for x in linhas] == [pub.id]
    _, do_autor, _ = service.listar_relatos_por_termo(db_session, a.id, "demora")
    assert {x.id for x in do_autor} == {pub.id, priv.id}


def test_termo_desconhecido_devolve_vazio(db_session, usuarios):
    conceito, linhas, proximo = service.listar_relatos_por_termo(db_session, usuarios["A"][0].id, "nao existe")
    assert conceito is None and linhas == [] and proximo is None
    with pytest.raises(TermoInvalido):
        service.listar_relatos_por_termo(db_session, usuarios["A"][0].id, "   ")


def test_conceitos_do_relato_ordenados_pelo_preferido(db_session, usuarios, novo_conceito, novo_relato):
    a = usuarios["A"][0]
    r = novo_relato(a)
    cz = novo_conceito(a, "Zebra", [])
    ca = novo_conceito(a, "Alfa", [])
    for c in (cz, ca):
        service.ligar(db_session, a.id, r.id, c.id)
    assert [c.id for c in service.conceitos_do_relato(db_session, a.id, r.id)] == [ca.id, cz.id]
