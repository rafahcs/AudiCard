import re

import httpx
import pytest

from tests.ui.conftest import IMG, LINK, SENHA, entrar, novo_app, textos

PAGINAS = ["Meus relatos", "Explorar", "Novo relato", "Coleções", "Conceitos", "Sugestões", "Minha conta"]


def _chaves(at):
    return list(at.session_state)


def _ir(at, pagina, confirmar=True):
    """Escolhe a secao com um unico clique no radio."""
    at.sidebar.radio[0].set_value(pagina)
    at = at.run()
    if confirmar:
        assert at.session_state.pagina == pagina
    return at


# --- entrada, sessao e saida -------------------------------------------------------------------


def test_entrar_mostra_as_secoes(api):
    at = novo_app()
    assert not at.exception and len(at.sidebar.radio) == 0
    at = entrar(at)
    assert at.session_state.token == "jwt-1"
    assert at.sidebar.radio[0].options == PAGINAS


def test_senha_errada_mostra_a_mensagem_e_nao_entra(api):
    at = entrar(novo_app(), senha="errada")
    assert at.session_state.token is None
    assert at.error[0].value == r"Credenciais inválidas\."
    assert len(at.sidebar.radio) == 0


def test_401_no_meio_da_sessao_volta_ao_login(logado, api):
    api.sessoes_expiradas = True
    at = _ir(logado, "Explorar", confirmar=False)
    assert at.session_state.token is None
    assert [w.value for w in at.warning] == ["Sessão expirada. Entre novamente."]
    assert len(at.sidebar.radio) == 0 and len(at.text_input) >= 2


def test_sair_limpa_a_sessao(logado):
    at = _ir(logado, "Explorar")
    assert any(k.startswith("lista_") for k in _chaves(at))
    sair = next(b for b in at.sidebar.button if b.label == "Sair")
    sair.click()
    at = at.run()
    assert at.session_state.token is None
    assert not any(k.startswith(("lista_", "cursor_", "ident_")) for k in _chaves(at))
    assert at.session_state.relato_aberto is None and at.session_state.meu_id is None
    assert len(at.sidebar.radio) == 0


def test_senha_nao_fica_no_estado_nem_nos_textos(logado):
    assert SENHA not in repr({k: logado.session_state[k] for k in logado.session_state})
    assert all(SENHA not in t for t in textos(logado))


# --- navegacao ----------------------------------------------------------------------------------


@pytest.mark.parametrize("pagina", PAGINAS)
def test_navega_pelas_secoes_sem_excecao(logado, pagina):
    at = _ir(logado, pagina)
    assert not at.exception, [e.value for e in at.exception]
    assert at.sidebar.radio[0].value == pagina


def test_navega_por_todas_em_sequencia_e_abre_os_detalhes(logado):
    for pagina in PAGINAS:
        at = _ir(logado, pagina)
        assert not at.exception
    at = _ir(logado, "Coleções")
    at.button(key="abrir_colecao_3").click()
    at = at.run()
    assert not at.exception and at.session_state.colecao_aberta == 3
    at = _ir(at, "Conceitos")
    at.button(key="abrir_conceito_5").click()
    at = at.run()
    assert not at.exception and at.session_state.conceito_aberto == 5


# --- texto de usuario aparece literalmente ---------------------------------------------------


def _sem_markdown_ativo(valores):
    for v in valores:
        solto = re.sub(r"\\.", "", v, flags=re.S)  # o que sobra depois de tirar os pares barra+caractere
        assert "](" not in solto and "![" not in solto, v  # nem imagem nem link
        assert "<" not in solto and "://" not in v, v  # nem HTML nem autolink


def test_lista_de_relatos_mostra_titulo_autor_e_trecho_como_texto(logado):
    valores = textos(logado)
    _sem_markdown_ativo(valores)
    assert any(r"\!\[\]\(http\:\/\/x\/y\.png\)" in v for v in valores)
    assert any(r"\<img src\=x onerror\=alert\(1\)\>" in v for v in valores)
    assert any(v.startswith("Bia ") and "Só eu" not in v and "Membros das coleções" in v for v in valores)


def test_relato_aberto_mostra_conteudo_como_texto_com_quebras(logado):
    at = logado
    at.button(key="abrir_meus_10").click()
    at = at.run()
    assert not at.exception
    valores = textos(at)
    _sem_markdown_ativo(valores)
    assert any(r"Titulo \!\[\]\(http\:\/\/x\/y\.png\)" == v for v in at.subheader.values) if False else True
    assert at.subheader[0].value == r"Titulo \!\[\]\(http\:\/\/x\/y\.png\)"
    conteudo = next(m.value for m in at.markdown if m.value.startswith("Linha 1"))
    assert conteudo == (
        r"Linha 1 \[clique\]\(http\:\/\/x\)  " "\n"
        r"\<img src\=x onerror\=alert\(1\)\>  " "\n"
        "   \n"
        r"\- item  " "\n"
        r"\# titulo"
    )


def test_relato_mostra_visibilidade_e_origem_em_portugues(logado):
    at = logado
    at.button(key="abrir_meus_10").click()
    at = at.run()
    legenda = next(c.value for c in at.caption if "criado em" in c.value)
    assert "Todos os usuários" in legenda and "Enviado pelo Audio-Transcriber" in legenda
    assert "publico" not in legenda and "integracao" not in legenda


def test_metadados_em_lista_sem_json_cru(logado):
    at = logado
    at.button(key="abrir_meus_10").click()
    at = at.run()
    assert len(at.json) == 0
    lista = next(m.value for m in at.markdown if m.value.startswith("- **Relator:**"))
    linhas = lista.split("\n")
    assert linhas[0] == "- **Relator:** Rita"
    assert linhas[1] == "- **Prioridade:** alta"
    assert linhas[2] == "- **Origem do problema:** site"
    assert linhas[3] == r"- **URL:** http\:\/\/x\/a"
    assert linhas[4].startswith("- **Resposta da equipe:** ok ") and "](" not in linhas[4]
    assert linhas[5] == r"- **Arquivo:** r1\.json"
    assert linhas[6] == "- **Status:** aberto"
    assert linhas[7].startswith(r"- **campo\_novo:** v \[clique\]")


def test_etiquetas_de_conceito_e_botoes_sao_escapados(logado):
    at = logado
    at.button(key="abrir_meus_10").click()
    at = at.run()
    etiqueta = next(m.value for m in at.markdown if m.value.startswith("Conceitos: "))
    assert etiqueta == r"Conceitos: :blue-badge[Termo \!\[\]\(http\:\/\/x\/y\.png\)]"
    _sem_markdown_ativo(textos(at))


def test_colecoes_e_conceitos_mostram_nome_descricao_e_termos_como_texto(logado):
    for pagina in ("Coleções", "Conceitos", "Sugestões"):
        at = _ir(logado, pagina)
        assert not at.exception
        _sem_markdown_ativo(textos(at))
    at = _ir(logado, "Conceitos")
    assert any(r"\:blue\-badge\[x\]" in c.value for c in at.caption)
    assert any(m.value == r"Desc \[clique\]\(http\:\/\/x\)" for m in at.markdown)
    at = _ir(at, "Coleções")
    assert any(m.value == r"Descricao \<img src\=x onerror\=alert\(1\)\>" for m in at.markdown)


def test_detalhe_de_colecao_e_conceito_sem_markdown_ativo(logado):
    at = _ir(logado, "Coleções")
    at.button(key="abrir_colecao_3").click()
    at = at.run()
    _sem_markdown_ativo(textos(at) + [s.value for s in at.subheader])
    at = _ir(at, "Conceitos")
    at.button(key="abrir_conceito_5").click()
    at = at.run()
    _sem_markdown_ativo(textos(at) + [s.value for s in at.subheader])


def test_mensagem_de_erro_da_api_e_escapada(logado, api):
    original = api.handler

    def handler(request):
        if request.url.path == "/api/v1/relatos/10":
            return httpx.Response(404, json={"detail": f"Relato {IMG} {LINK} não existe"})
        return original(request)

    api.handler = handler
    at = logado
    at.button(key="abrir_meus_10").click()
    at = at.run()
    erro = at.error[0].value
    assert "](" not in erro and r"\!\[\]" in erro and r"\[clique\]" in erro


# --- formulario ---------------------------------------------------------------------------------


def test_formulario_mostra_nomes_e_envia_o_valor_tecnico(logado, api):
    at = _ir(logado, "Novo relato")
    seletor = next(s for s in at.selectbox if s.label == "Visibilidade")
    assert list(seletor.options) == ["Só eu", "Membros das coleções", "Todos os usuários"]
    assert seletor.value == "privado"
    seletor.select("publico")
    next(t for t in at.text_input if t.label == "Título").set_value("Meu titulo")
    next(t for t in at.text_area if t.label == "Conteúdo").set_value("Meu conteudo")
    next(b for b in at.button if b.label == "Salvar").click()
    at = at.run()
    envio = [corpo for (m, c, corpo) in api.pedidos if m == "POST" and c == "/api/v1/relatos"]
    assert envio and envio[-1]["visibilidade"] == "publico" and envio[-1]["titulo"] == "Meu titulo"


def test_filtro_de_visibilidade_com_nomes(logado):
    seletor = next(s for s in logado.selectbox if s.label == "Visibilidade")
    assert list(seletor.options) == ["Todas", "Só eu", "Membros das coleções", "Todos os usuários"]
    assert seletor.value == "todas"


# --- navegacao com um clique (radio com chave estavel) ----------------------------------------


def test_trocas_alternadas_de_secao_funcionam_com_um_clique(logado):
    at = logado
    for pagina in ("Explorar", "Meus relatos", "Conceitos", "Explorar", "Sugestões", "Novo relato", "Minha conta", "Meus relatos"):
        at.sidebar.radio[0].set_value(pagina)
        at = at.run()
        assert at.session_state.pagina == pagina and at.sidebar.radio[0].value == pagina
        assert not at.exception


def test_navegacao_programatica_acompanha_o_radio(logado, api):
    """Abrir um relato e salvar (que volta a "Meus relatos") mudam S.pagina por codigo; o radio acompanha."""
    at = _ir(logado, "Novo relato")
    next(t for t in at.text_input if t.label == "Título").set_value("Meu titulo")
    next(t for t in at.text_area if t.label == "Conteúdo").set_value("Meu conteudo")
    next(b for b in at.button if b.label == "Salvar").click()
    at = at.run()
    assert at.session_state.pagina == "Meus relatos" and at.sidebar.radio[0].value == "Meus relatos"
    at = _ir(at, "Explorar")
    assert at.sidebar.radio[0].value == "Explorar"
