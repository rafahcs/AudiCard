"""Fase 10.4: linha de coleções no card do relato (`GET /colecoes-dos-relatos`)."""

import httpx

from tests.ui.conftest import IMG, entrar, novo_app

ROTA = "/api/v1/colecoes-dos-relatos"


def _col(i: int, nome: str | None = None, tipo: str = "coletiva") -> dict:
    return {"id": i, "nome": nome or f"Col{i}", "tipo": tipo}


def _linhas(at) -> list[str]:
    return [c.value for c in at.caption if c.value.startswith("📁")]


def _em_ordem(no):
    """Elementos da tela na ordem em que aparecem (percorre containers)."""
    for filho in no.children.values():
        if hasattr(filho, "children") and filho.type not in ("markdown", "caption"):
            yield from _em_ordem(filho)
        else:
            yield filho


def _chamadas(api) -> list:
    return [p for p in api.pedidos if p[1] == ROTA]


def _ir(at, pagina):
    at.sidebar.radio[0].set_value(pagina)
    return at.run()


def test_sem_colecao_nao_ha_linha(api):
    at = entrar(novo_app())
    assert not at.exception and _linhas(at) == []
    assert len(_chamadas(api)) == 1


def test_com_colecao_mostra_uma_linha_entre_a_legenda_e_o_trecho(api):
    api.colecoes_por_relato[10] = [_col(3, "Estudos"), _col(7, "Pessoal", "pessoal")]
    at = entrar(novo_app())
    assert not at.exception
    assert _linhas(at) == [r"📁 :blue-badge[Estudos] :blue-badge[Pessoal]"]
    valores = [e.value for e in _em_ordem(at.main) if e.type in ("markdown", "caption")]
    legenda = next(i for i, v in enumerate(valores) if "Membros das coleções" in v)
    linha = next(i for i, v in enumerate(valores) if v.startswith("📁"))
    trecho = next(i for i, v in enumerate(valores) if v.startswith("Trecho"))
    assert legenda < linha < trecho


def test_ate_tres_etiquetas_e_mais_n(api):
    api.colecoes_por_relato[10] = [_col(i) for i in range(1, 4)]
    at = entrar(novo_app())
    assert _linhas(at) == ["📁 :blue-badge[Col1] :blue-badge[Col2] :blue-badge[Col3]"]
    api.colecoes_por_relato[10] = [_col(i) for i in range(1, 7)]
    at = entrar(novo_app())
    assert _linhas(at) == [r"📁 :blue-badge[Col1] :blue-badge[Col2] :blue-badge[Col3] \+3"]


def test_nome_de_colecao_com_markdown_aparece_como_texto(api):
    api.colecoes_por_relato[10] = [_col(3, f"Col {IMG} :red[x]")]
    at = entrar(novo_app())
    assert _linhas(at) == [r"📁 :blue-badge[Col \!\[\]\(http\:\/\/x\/y\.png\) \:red\[x\]]"]


def test_explorar_tambem_mostra_a_linha(api):
    api.colecoes_por_relato[10] = [_col(3, "Estudos")]
    at = _ir(entrar(novo_app()), "Explorar")
    assert not at.exception
    assert _linhas(at) == [r"📁 :blue-badge[Estudos]"]


def test_uma_chamada_por_lista_e_nada_a_mais_ao_voltar(api):
    api.colecoes_por_relato[10] = [_col(3, "Estudos")]
    at = entrar(novo_app())
    assert len(_chamadas(api)) == 1
    assert _chamadas(api)[0][2] is None
    at = _ir(at, "Explorar")
    assert len(_chamadas(api)) == 2
    at = _ir(at, "Meus relatos")
    assert len(_chamadas(api)) == 2  # a lista e o resultado ficaram guardados
    assert _linhas(at) == [r"📁 :blue-badge[Estudos]"]
    assert sorted(k for k in at.session_state if str(k).startswith("colcard_")) == ["colcard_meus", "colcard_todos"]


def test_carregar_mais_busca_so_os_ids_da_nova_pagina(api):
    original = api.handler

    def handler(request):
        if request.url.path == "/api/v1/relatos" and request.method == "GET":
            if request.url.params.get("antes_de_id") == "10":
                return httpx.Response(200, json={"itens": [{**api.resumo, "id": 9}], "proximo_antes_de_id": None})
            return httpx.Response(200, json={"itens": [api.resumo], "proximo_antes_de_id": 10})
        return original(request)

    api.handler = handler
    api.colecoes_por_relato[10] = [_col(3, "Estudos")]
    api.colecoes_por_relato[9] = [_col(4, "Outra")]
    at = entrar(novo_app())
    assert _linhas(at) == [r"📁 :blue-badge[Estudos]"]
    at.button(key="mais_meus").click()
    at = at.run()
    assert not at.exception
    assert _linhas(at) == [r"📁 :blue-badge[Estudos]", r"📁 :blue-badge[Outra]"]
    ids = [request_ids for _, c, request_ids in api.pedidos if c == ROTA]
    assert len(ids) == 2  # uma por página


def test_na_lista_de_uma_colecao_ela_mesma_nao_aparece(api):
    api.colecoes_por_relato[10] = [_col(3, "Esta"), _col(7, "Outra")]
    at = _ir(entrar(novo_app()), "Coleções")
    at.button(key="abrir_colecao_3").click()
    at = at.run()
    assert not at.exception
    assert _linhas(at) == [r"📁 :blue-badge[Outra]"]
    api.colecoes_por_relato[10] = [_col(3, "Esta")]
    at = _ir(at, "Meus relatos")
    at = _ir(at, "Coleções")
    at.button(key="abrir_colecao_3").click()
    at = at.run()
    assert _linhas(at) == []


def test_lista_de_relatos_de_um_conceito_mostra_a_linha(api):
    api.colecoes_por_relato[10] = [_col(3, "Estudos")]
    at = _ir(entrar(novo_app()), "Conceitos")
    at.button(key="abrir_conceito_5").click()
    at = at.run()
    assert not at.exception
    assert _linhas(at) == [r"📁 :blue-badge[Estudos]"]


def test_relacionados_nao_mostram_a_linha(api):
    api.colecoes_por_relato[10] = [_col(3, "Estudos")]
    at = entrar(novo_app())
    at.button(key="abrir_meus_10").click()
    at = at.run()
    assert not at.exception
    assert _linhas(at) == []


def test_adicionar_o_relato_a_uma_colecao_atualiza_a_linha(api):
    api.colecoes_lista = [api.colecao, _col(7, "Nova")]
    api.colecoes_por_relato[10] = [_col(3, "Estudos")]
    at = entrar(novo_app())
    assert _linhas(at) == [r"📁 :blue-badge[Estudos]"]
    at.button(key="abrir_meus_10").click()
    at = at.run()
    assert not at.exception
    next(b for b in at.button if b.label == "Adicionar").click()
    at = at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert not any(str(k).startswith("colcard_") for k in at.session_state)  # descartado
    voltar = next(b for b in at.button if b.label == "Voltar")
    voltar.click()
    at = at.run()
    assert _linhas(at) == [r"📁 :blue-badge[Estudos] :blue-badge[Nova]"]


def test_falha_da_rota_nao_derruba_a_lista(api):
    api.colecoes_dos_relatos_falha = True
    api.colecoes_por_relato[10] = [_col(3, "Estudos")]
    at = entrar(novo_app())
    assert not at.exception
    assert _linhas(at) == [] and at.error == []
    assert any(b.key == "abrir_meus_10" for b in at.button)
    assert any(v.value.startswith("Trecho") for v in at.markdown)


def test_sessao_expirada_na_rota_volta_ao_login(api):
    at = entrar(novo_app())
    api.sessoes_expiradas = True
    at = _ir(at, "Explorar")
    assert at.session_state.token is None


def test_sair_descarta_as_colecoes_guardadas(api):
    api.colecoes_por_relato[10] = [_col(3, "Estudos")]
    at = entrar(novo_app())
    assert any(str(k).startswith("colcard_") for k in at.session_state)
    next(b for b in at.sidebar.button if b.label == "Sair").click()
    at = at.run()
    assert not any(str(k).startswith("colcard_") for k in at.session_state)
