from datetime import UTC, date, datetime

import streamlit as st

from knowledge_hub_ui import admin, client, conta
from knowledge_hub_ui.client import MESSAGES, ApiStatus, check_api
from knowledge_hub_ui.config import load_ui_settings
from knowledge_hub_ui.rotulos import metadados_em_lista, rotulo_origem, rotulo_visibilidade
from knowledge_hub_ui.texto import seguro

VISIBILIDADES = ["privado", "colecao", "publico"]
NOTA_COLECAO = (
    "Coleção: você e os membros das coleções coletivas em que você colocar este relato."
)
TIPOS_COLECAO = ["pessoal", "coletiva"]
PAGINAS = ["Meus relatos", "Explorar", "Novo relato", "Coleções", "Conceitos", "Sugestões", "Minha conta"]
PAGINA_ADMIN = "Administração"
AVISO_SEM_CODIGO = (
    "Sua conta ainda não tem código de recuperação. Gere um em Minha conta: sem ele, só um administrador "
    "pode ajudar se você esquecer a senha."
)
PREFIXOS_SEGREDOS = ("segredo_", "conta_", "admin_")  # token e codigo recem-criados e confirmacoes pendentes
AVISO_CONCEITOS = "Conceitos são vistos por todos os usuários: não coloque informação sensível no nome nem na descrição."

st.set_page_config(page_title="Knowledge Hub")
st.title("Knowledge Hub")

try:
    settings = load_ui_settings()
except ValueError:
    st.error("Configuração da interface inválida.")
    st.stop()

status = check_api(settings.api_base_url, settings.api_timeout)
if status is not ApiStatus.OK:
    {ApiStatus.DEGRADED: st.warning, ApiStatus.UNAVAILABLE: st.error}[status](MESSAGES[status])
    st.stop()

# O JWT vive so em st.session_state: nunca em disco, URL ou log.
S = st.session_state
S.setdefault("token", None)
S.setdefault("pagina", PAGINAS[0])
S.setdefault("relato_aberto", None)
S.setdefault("editando", False)
S.setdefault("confirmando_exclusao", False)
S.setdefault("aviso", None)
S.setdefault("aviso_erro", None)
S.setdefault("colecao_aberta", None)
S.setdefault("confirmando_exclusao_colecao", False)
S.setdefault("meu_id", None)
S.setdefault("conceito_aberto", None)
S.setdefault("confirmando_exclusao_conceito", False)
S.setdefault("perfil", None)


def _cfg() -> tuple[str, float]:
    return settings.api_base_url, settings.api_timeout


def _sair(mensagem: str | None = None) -> None:
    for chave in list(S.keys()):
        if chave.startswith(("lista_", "cursor_", "ident_", "conceito_", "busca_conceito_", "semantica_", "consulta_", "colcard_")):
            del S[chave]
    S.token = None
    S.relato_aberto = None
    S.editando = False
    S.confirmando_exclusao = False
    S.colecao_aberta = None
    S.confirmando_exclusao_colecao = False
    S.conceito_aberto = None
    S.confirmando_exclusao_conceito = False
    S.meu_id = None
    S.perfil = None
    S.pagina = PAGINAS[0]
    for chave in list(S.keys()):
        if chave.startswith(PREFIXOS_SEGREDOS):
            del S[chave]
    S.aviso_erro = None
    S.aviso = mensagem
    st.rerun()


def _tratar_erro(resultado: client.Resultado) -> None:
    """401 volta ao login; qualquer outro erro mostra a mensagem da API como veio."""
    if resultado.nao_autenticado:
        _sair("Sessão expirada. Entre novamente.")
    st.error(seguro(resultado.mensagem))


def _tela_entrada() -> None:
    if S.aviso:
        st.warning(S.aviso)
        S.aviso = None
    novo = S.get("segredo_codigo_entrada")
    if novo:  # cadastro ou recuperacao concluidos: o codigo aparece so aqui, uma vez
        if conta.mostrar_codigo(novo["codigo"], "guardei_codigo_entrada"):
            S.aviso = (
                "Cadastro realizado. Agora entre com seu e-mail e senha."
                if novo["origem"] == "cadastro"
                else "Senha alterada. Entre com a senha nova."
            )
            del S["segredo_codigo_entrada"]
            st.rerun()
        return
    aba_entrar, aba_cadastrar, aba_esqueci = st.tabs(["Entrar", "Cadastrar", "Esqueci a senha"])
    with aba_entrar:
        with st.form("form_login", clear_on_submit=True):
            email = st.text_input("E-mail")
            senha = st.text_input("Senha", type="password")
            enviar = st.form_submit_button("Entrar")
        if enviar:
            r = client.login(*_cfg(), email, senha)
            if r.ok:
                S.token = r.dados["access_token"]
                st.rerun()
            st.error(seguro(r.mensagem))
    with aba_cadastrar:
        with st.form("form_cadastro", clear_on_submit=True):
            nome = st.text_input("Nome")
            email_c = st.text_input("E-mail", key="cad_email")
            senha_c = st.text_input("Senha (mínimo 5 caracteres)", type="password")
            enviar_c = st.form_submit_button("Cadastrar")
        if enviar_c:
            r = client.cadastrar(*_cfg(), email_c, nome, senha_c)
            if not r.ok:
                st.error(seguro(r.mensagem))
            elif isinstance(r.dados, dict) and isinstance(r.dados.get("codigo_recuperacao"), str):
                S.segredo_codigo_entrada = {
                    "codigo": r.dados["codigo_recuperacao"],
                    "origem": "cadastro",
                }
                st.rerun()
            else:
                st.success("Cadastro realizado. Agora entre com seu e-mail e senha.")
    with aba_esqueci:
        with st.form("form_esqueci_senha", clear_on_submit=True):
            email_r = st.text_input("E-mail", key="rec_email")
            codigo_r = st.text_input("Código de recuperação", type="password")
            senha_r = st.text_input("Senha nova (mínimo 5 caracteres)", type="password")
            repete_r = st.text_input("Repita a senha nova", type="password")
            enviar_r = st.form_submit_button("Recuperar senha")
        if enviar_r:
            if senha_r != repete_r:
                st.error(conta.SENHA_DIFERENTE)  # conferencia de digitacao: nao chama a API
            else:
                r = client.recuperar_senha(*_cfg(), email_r, codigo_r, senha_r)
                if not r.ok:
                    st.error(seguro(r.mensagem))
                elif isinstance(r.dados, dict) and isinstance(r.dados.get("codigo_recuperacao"), str):
                    S.segredo_codigo_entrada = {
                        "codigo": r.dados["codigo_recuperacao"],
                        "origem": "recuperacao",
                    }
                    st.rerun()
                else:
                    st.error("Resposta inesperada da API.")


MODO_BUSCA = "hibrida"  # a UI usa sempre a híbrida; os modos ficam só na API
AVISO_SEM_SEMANTICA = "Busca semântica indisponível; mostrando só resultados por texto."


def _buscar(chave: str, visibilidade: str | None, consulta: str) -> None:
    """Busca por texto livre: sem paginacao (a API devolve os mais relevantes)."""
    r = client.buscar(*_cfg(), S.token, consulta, modo=MODO_BUSCA, visibilidade=visibilidade)
    S.pop(f"colcard_{chave}", None)  # as coleções dos cards pertencem à lista anterior
    if not r.ok:
        S[f"lista_{chave}"] = []
        S[f"cursor_{chave}"] = None
        S[f"semantica_{chave}"] = True
        _tratar_erro(r)
        return
    S[f"lista_{chave}"] = [
        {**i["relato"], "_textual": i["textual"]} for i in r.dados["itens"]
    ]
    S[f"cursor_{chave}"] = None
    S[f"semantica_{chave}"] = r.dados["semantica_disponivel"]


def _carregar(chave: str, escopo: str, visibilidade: str | None, mais: bool, termo: str = "") -> None:
    if mais:
        cursor = S.get(f"cursor_{chave}")
        itens = S.get(f"lista_{chave}", [])
    else:
        cursor, itens = None, []
        S.pop(f"colcard_{chave}", None)  # as coleções dos cards pertencem à lista anterior
    if termo:
        r = client.relatos_por_termo(*_cfg(), S.token, termo, antes_de_id=cursor)
    else:
        r = client.listar_relatos(
            *_cfg(), S.token, escopo=escopo, visibilidade=visibilidade, antes_de_id=cursor
        )
    if not r.ok:
        _tratar_erro(r)
        return
    pagina = r.dados["relatos"] if termo else r.dados
    if termo:
        S[f"conceito_{chave}"] = r.dados["conceito"]
    S[f"lista_{chave}"] = itens + pagina["itens"]
    S[f"cursor_{chave}"] = pagina["proximo_antes_de_id"]


def _resumo_do_conceito_encontrado(conceito: dict | None) -> None:
    if conceito is None:
        st.info("Nenhum conceito com esse termo.")
        return
    sinonimos = [t["termo"] for t in conceito["termos"] if not t["preferido"]]
    texto = ", ".join(sinonimos[:5]) + ("..." if len(sinonimos) > 5 else "")
    st.info(f"Conceito encontrado: {seguro(conceito['termo_preferido'])}" + (f" ({seguro(texto)})" if texto else ""))


def _dia(valor: object) -> str:
    return seguro(str(valor)[:10])


def _legenda_do_item(item: dict) -> str:
    partes = [seguro(item["autor"]["nome"]), rotulo_visibilidade(item["visibilidade"]), _dia(item["criado_em"])]
    return " · ".join(partes)


COLECOES_POR_CARD = 3
IDS_POR_CHAMADA = 100


def _colecoes_dos_cards(chave: str, itens: list[dict], guardar: bool = True) -> dict[int, list[dict]]:
    """Coleções de cada relato da lista, buscadas só para os ids ainda desconhecidos (uma chamada por página).

    O resultado fica em `S["colcard_<chave>"]` junto com a lista. Falha da rota não derruba a lista:
    os cards ficam sem a linha.
    """
    conhecidas: dict[int, list[dict]] = S.get(f"colcard_{chave}", {}) if guardar else {}
    faltam = [item["id"] for item in itens if item["id"] not in conhecidas]
    for inicio in range(0, len(faltam), IDS_POR_CHAMADA):
        lote = faltam[inicio : inicio + IDS_POR_CHAMADA]
        r = client.colecoes_dos_relatos(*_cfg(), S.token, lote)
        if r.nao_autenticado:
            _sair("Sessão expirada. Entre novamente.")
        mapa: dict[int, list[dict]] = {}
        if r.ok and isinstance(r.dados, list):
            for entrada in r.dados:
                if isinstance(entrada, dict) and isinstance(entrada.get("colecoes"), list):
                    mapa[entrada.get("relato_id")] = entrada["colecoes"]
        for rid in lote:
            conhecidas[rid] = mapa.get(rid, [])
    if guardar:
        S[f"colcard_{chave}"] = conhecidas
    return conhecidas


def _linha_colecoes(colecoes: list[dict], excluir: int | None = None) -> str:
    """`📁` com uma etiqueta por coleção (até 3 e "+N"); vazio quando não há coleção a mostrar."""
    todas = [c for c in colecoes if c["id"] != excluir]
    if not todas:
        return ""
    resto = seguro(f"+{len(todas) - COLECOES_POR_CARD}") if len(todas) > COLECOES_POR_CARD else ""
    return "📁 " + " ".join(_etiqueta(c["nome"]) for c in todas[:COLECOES_POR_CARD]) + (" " + resto if resto else "")


def _tela_lista(chave: str, escopo: str) -> None:
    termo = consulta = ""
    if escopo == "todos":  # a busca por termo usa a rota de termos, que lista só relatos visíveis
        consulta = st.text_input("Buscar", key=f"consulta_{chave}", max_chars=200).strip()
        termo = st.text_input(
            "Termo (conceito ou sinônimo)", key=f"termo_{chave}", max_chars=100, disabled=bool(consulta)
        ).strip()
        if consulta:
            termo = ""
    filtro = st.selectbox(
        "Visibilidade",
        ["todas", *VISIBILIDADES],
        key=f"filtro_{chave}",
        disabled=bool(termo),
        format_func=lambda v: "Todas" if v == "todas" else rotulo_visibilidade(v),
    )
    visibilidade = None if (filtro == "todas" or termo) else filtro
    ident = (filtro, termo, consulta)
    if S.get(f"ident_{chave}") != ident or f"lista_{chave}" not in S:
        S[f"ident_{chave}"] = ident
        if consulta:
            _buscar(chave, visibilidade, consulta)
        else:
            _carregar(chave, escopo, visibilidade, mais=False, termo=termo)
    if termo:
        _resumo_do_conceito_encontrado(S.get(f"conceito_{chave}"))
    if consulta and not S.get(f"semantica_{chave}", True):
        st.warning(AVISO_SEM_SEMANTICA)
    itens = S.get(f"lista_{chave}", [])
    if not itens:
        st.info("Nenhum relato encontrado.")
    colecoes = _colecoes_dos_cards(chave, itens)
    for item in itens:
        with st.container(border=True):
            st.markdown(f"**{seguro(item['titulo'])}**" + (" :gray-badge[texto]" if item.get("_textual") else ""))
            st.caption(_legenda_do_item(item))
            linha = _linha_colecoes(colecoes.get(item["id"], []))
            if linha:
                st.caption(linha)
            st.markdown(seguro(item["trecho"]))
            if st.button("Abrir", key=f"abrir_{chave}_{item['id']}"):
                S.relato_aberto = item["id"]
                S.editando = False
                S.confirmando_exclusao = False
                st.rerun()
    if S.get(f"cursor_{chave}") is not None and st.button("Carregar mais", key=f"mais_{chave}"):
        _carregar(chave, escopo, visibilidade, mais=True, termo=termo)
        st.rerun()


def _data_do_relato(relato: dict) -> date | None:
    valor = relato.get("ocorrido_em")
    return datetime.fromisoformat(valor).date() if valor else None


def _formulario(relato: dict | None) -> None:
    """Criar (relato=None) ou editar. A API decide se a operacao e permitida."""
    original = _data_do_relato(relato) if relato else None
    with st.form("form_relato"):
        titulo = st.text_input("Título", value=relato["titulo"] if relato else "", max_chars=200)
        conteudo = st.text_area("Conteúdo", value=relato["conteudo"] if relato else "", height=240)
        visibilidade = st.selectbox(
            "Visibilidade",
            VISIBILIDADES,
            index=VISIBILIDADES.index(relato["visibilidade"]) if relato else 0,
            format_func=rotulo_visibilidade,
        )
        st.caption(NOTA_COLECAO)
        com_data = st.checkbox("Informar data do ocorrido", value=original is not None)
        data = st.date_input("Data do ocorrido", value=original or date.today())
        enviar = st.form_submit_button("Salvar")
    if not enviar:
        return
    nova_data = f"{data.isoformat()}T00:00:00Z" if com_data else None
    if relato is None:
        dados = {"titulo": titulo, "conteudo": conteudo, "visibilidade": visibilidade}
        if nova_data:
            dados["ocorrido_em"] = nova_data
        r = client.criar_relato(*_cfg(), S.token, dados)
    else:
        dados = {"titulo": titulo, "conteudo": conteudo, "visibilidade": visibilidade}
        if (data if com_data else None) != original:
            dados["ocorrido_em"] = nova_data
        r = client.alterar_relato(*_cfg(), S.token, relato["id"], dados)
    if not r.ok:
        _tratar_erro(r)
        return
    for chave in list(S.keys()):
        if chave.startswith(("lista_", "cursor_", "ident_")):
            del S[chave]
    S.relato_aberto = r.dados["id"]
    S.editando = False
    S.pagina = PAGINAS[0]
    S.aviso = "Relato salvo."
    st.rerun()


def _tela_relato() -> None:
    r = client.obter_relato(*_cfg(), S.token, S.relato_aberto)
    if not r.ok:
        _tratar_erro(r)
        if st.button("Voltar"):
            S.relato_aberto = None
            st.rerun()
        return
    relato = r.dados
    if st.button("Voltar"):
        S.relato_aberto = None
        S.editando = False
        st.rerun()
    if S.aviso_erro:
        st.warning(seguro(S.aviso_erro))
        S.aviso_erro = None
    if S.aviso:
        st.success(S.aviso)
        S.aviso = None
    if S.editando:
        st.subheader("Editar relato")
        _formulario(relato)
        if st.button("Cancelar edição"):
            S.editando = False
            st.rerun()
        return
    st.subheader(seguro(relato["titulo"]))
    st.caption(
        f"{seguro(relato['autor']['nome'])} · {rotulo_visibilidade(relato['visibilidade'])}"
        f" · {rotulo_origem(relato.get('fonte'))} · criado em {_dia(relato['criado_em'])}"
    )
    if relato.get("ocorrido_em"):
        st.caption(f"Ocorrido em {_dia(relato['ocorrido_em'])}")
    st.markdown(seguro(relato["conteudo"]))
    if relato.get("metadados"):
        st.markdown(metadados_em_lista(relato["metadados"]))
    _bloco_conceitos_do_relato(relato)
    _bloco_colecoes_do_relato(relato["id"])
    _bloco_relacionados_do_relato(relato)
    if relato["pode_alterar"]:  # so apresentacao: a API e quem decide
        col1, col2 = st.columns(2)
        if col1.button("Editar"):
            S.editando = True
            st.rerun()
        if col2.button("Excluir"):
            S.confirmando_exclusao = True
            st.rerun()
    if S.confirmando_exclusao:
        st.warning("A exclusão é definitiva e não pode ser desfeita.")
        c1, c2 = st.columns(2)
        if c1.button("Confirmar exclusão"):
            res = client.excluir_relato(*_cfg(), S.token, relato["id"])
            S.confirmando_exclusao = False
            if res.ok:
                for chave in list(S.keys()):
                    if chave.startswith(("lista_", "cursor_", "ident_")):
                        del S[chave]
                S.relato_aberto = None
                S.aviso = "Relato excluído."
                st.rerun()
            _tratar_erro(res)
        if c2.button("Cancelar"):
            S.confirmando_exclusao = False
            st.rerun()


def _etiqueta(texto: str) -> str:
    return f":blue-badge[{seguro(texto)}]"


def _bloco_conceitos_do_relato(relato: dict) -> None:
    """Conceitos como etiquetas. Só o autor liga e desliga; a API decide e a tela só apresenta."""
    rid = relato["id"]
    r = client.conceitos_do_relato(*_cfg(), S.token, rid)
    if not r.ok:
        _tratar_erro(r)
        return
    conceitos = r.dados
    if conceitos:
        st.markdown("Conceitos: " + " ".join(_etiqueta(c["termo_preferido"]) for c in conceitos))
    else:
        st.caption("Conceitos: nenhum")
    if not relato["pode_alterar"]:
        return
    for c in conceitos:
        if st.button(f"Remover conceito: {seguro(c['termo_preferido'])}", key=f"rm_conceito_{rid}_{c['id']}"):
            res = client.desligar_conceito(*_cfg(), S.token, rid, c["id"])
            if res.ok:
                S.aviso = "Conceito removido do relato."
                st.rerun()
            _tratar_erro(res)
    with st.form(f"form_busca_conceito_{rid}"):
        q = st.text_input("Buscar conceito para adicionar", max_chars=100)
        buscar = st.form_submit_button("Buscar")
    chave = f"busca_conceito_{rid}"
    if buscar:
        res = client.listar_conceitos(*_cfg(), S.token, q=q.strip() or None)
        if not res.ok:
            _tratar_erro(res)
            return
        S[chave] = res.dados["itens"]
    ja = {c["id"] for c in conceitos}
    opcoes = {c["id"]: _rotulo_conceito(c) for c in S.get(chave, []) if c["id"] not in ja}
    if chave in S and not opcoes:
        st.info("Nenhum conceito novo encontrado. Crie um na página Conceitos.")
    if opcoes:
        with st.form(f"form_add_conceito_{rid}"):
            escolhido = st.selectbox("Conceito", list(opcoes), format_func=lambda i: opcoes[i])
            adicionar = st.form_submit_button("Adicionar conceito")
        if adicionar:
            res = client.ligar_conceito(*_cfg(), S.token, rid, escolhido)
            if res.ok:
                S.pop(chave, None)
                S.aviso = "Conceito adicionado ao relato."
                st.rerun()
            _tratar_erro(res)


def _rotulo_conceito(conceito: dict) -> str:
    sinonimos = [t["termo"] for t in conceito["termos"] if not t["preferido"]]
    return conceito["termo_preferido"] + (f" ({', '.join(sinonimos[:3])})" if sinonimos else "")


def _limpar_listas_de_colecao() -> None:
    for chave in list(S.keys()):
        if chave.startswith(("lista_col", "cursor_col", "colcard_")):
            del S[chave]


def _bloco_colecoes_do_relato(relato_id: int) -> None:
    """"Está nas coleções" e "Adicionar à coleção". A API decide o que é permitido."""
    r = client.colecoes_do_relato(*_cfg(), S.token, relato_id)
    if not r.ok:
        _tratar_erro(r)
        return
    st.caption("Está nas coleções: " + (", ".join(seguro(c["nome"]) for c in r.dados) if r.dados else "nenhuma"))
    minhas = client.listar_colecoes(*_cfg(), S.token)
    if not minhas.ok:
        _tratar_erro(minhas)
        return
    ja = {c["id"] for c in r.dados}
    opcoes = {c["id"]: f"{c['nome']} ({c['tipo']})" for c in minhas.dados if c["id"] not in ja}
    if not opcoes:
        return
    with st.form(f"form_add_colecao_{relato_id}"):
        escolhida = st.selectbox("Adicionar à coleção", list(opcoes), format_func=lambda i: opcoes[i])
        enviar = st.form_submit_button("Adicionar")
    if enviar:
        res = client.adicionar_relato_a_colecao(*_cfg(), S.token, escolhida, relato_id)
        if res.ok:
            _limpar_listas_de_colecao()
            S.aviso = "Relato adicionado à coleção."
            st.rerun()
        _tratar_erro(res)


def _tela_colecoes() -> None:
    st.subheader("Minhas coleções")
    r = client.listar_colecoes(*_cfg(), S.token)
    if not r.ok:
        _tratar_erro(r)
        return
    if not r.dados:
        st.info("Você ainda não participa de nenhuma coleção.")
    for c in r.dados:
        with st.container(border=True):
            st.markdown(f"**{seguro(c['nome'])}**")
            st.caption(
                f"{seguro(c['tipo'])} · seu papel: {seguro(c['meu_papel'])} · dono: {seguro(c['dono']['nome'])}"
            )
            if c.get("descricao"):
                st.markdown(seguro(c["descricao"]))
            if st.button("Abrir", key=f"abrir_colecao_{c['id']}"):
                S.colecao_aberta = c["id"]
                S.confirmando_exclusao_colecao = False
                _limpar_listas_de_colecao()
                st.rerun()
    st.divider()
    with st.form("form_nova_colecao", clear_on_submit=True):
        st.markdown("**Nova coleção**")
        nome = st.text_input("Nome", max_chars=120)
        descricao = st.text_area("Descrição (opcional)", max_chars=2000)
        tipo = st.selectbox("Tipo (não pode ser alterado depois)", TIPOS_COLECAO)
        enviar = st.form_submit_button("Criar coleção")
    if enviar:
        dados = {"nome": nome, "tipo": tipo}
        if descricao:
            dados["descricao"] = descricao
        res = client.criar_colecao(*_cfg(), S.token, dados)
        if res.ok:
            S.aviso = "Coleção criada."
            st.rerun()
        _tratar_erro(res)


def _carregar_relatos_da_colecao(cid: int, mais: bool) -> None:
    chave_l, chave_c = f"lista_col{cid}", f"cursor_col{cid}"
    if not mais:
        S.pop(f"colcard_col{cid}", None)  # as coleções dos cards pertencem à lista anterior
    cursor = S.get(chave_c) if mais else None
    itens = S.get(chave_l, []) if mais else []
    r = client.listar_relatos_da_colecao(*_cfg(), S.token, cid, antes_de_id=cursor)
    if not r.ok:
        _tratar_erro(r)
        return
    S[chave_l] = itens + r.dados["itens"]
    S[chave_c] = r.dados["proximo_antes_de_id"]


def _fechar_colecao() -> None:
    S.colecao_aberta = None
    S.confirmando_exclusao_colecao = False
    _limpar_listas_de_colecao()
    st.rerun()


def _tela_colecao() -> None:
    cid = S.colecao_aberta
    r = client.obter_colecao(*_cfg(), S.token, cid)
    if not r.ok:
        _tratar_erro(r)
        if st.button("Voltar"):
            _fechar_colecao()
        return
    colecao = r.dados
    if st.button("Voltar"):
        _fechar_colecao()
    if S.aviso:
        st.success(S.aviso)
        S.aviso = None
    st.subheader(seguro(colecao["nome"]))
    st.caption(
        f"{seguro(colecao['tipo'])} · seu papel: {seguro(colecao['meu_papel'])}"
        f" · dono: {seguro(colecao['dono']['nome'])}"
    )
    if colecao.get("descricao"):
        st.markdown(seguro(colecao["descricao"]))
    _relatos_da_colecao(cid)
    st.divider()
    _membros_da_colecao(colecao)
    if colecao["meu_papel"] == "dono":  # so apresentacao: a API e quem decide
        _administrar_colecao(colecao)


def _relatos_da_colecao(cid: int) -> None:
    st.markdown("**Relatos**")
    if f"lista_col{cid}" not in S:
        _carregar_relatos_da_colecao(cid, mais=False)
    itens = S.get(f"lista_col{cid}", [])
    if not itens:
        st.info("Nenhum relato visível para você nesta coleção.")
    colecoes = _colecoes_dos_cards(f"col{cid}", itens)
    for item in itens:
        with st.container(border=True):
            st.markdown(f"**{seguro(item['titulo'])}**")
            st.caption(_legenda_do_item(item))
            linha = _linha_colecoes(colecoes.get(item["id"], []), excluir=cid)
            if linha:
                st.caption(linha)
            st.markdown(seguro(item["trecho"]))
            c1, c2 = st.columns(2)
            if c1.button("Abrir", key=f"abrir_col{cid}_{item['id']}"):
                S.relato_aberto = item["id"]
                S.editando = False
                S.confirmando_exclusao = False
                st.rerun()
            if c2.button("Remover da coleção", key=f"rm_col{cid}_{item['id']}"):
                res = client.remover_relato_da_colecao(*_cfg(), S.token, cid, item["id"])
                if res.ok:
                    _limpar_listas_de_colecao()
                    S.aviso = "Relato removido da coleção."
                    st.rerun()
                _tratar_erro(res)
    if S.get(f"cursor_col{cid}") is not None and st.button("Carregar mais", key=f"mais_col{cid}"):
        _carregar_relatos_da_colecao(cid, mais=True)
        st.rerun()


def _perfil() -> dict | None:
    """`GET /usuarios/me`, lido uma vez por sessao (e de novo depois de `_invalidar_perfil`)."""
    if S.perfil is None:
        r = client.meu_usuario(*_cfg(), S.token)
        if r.ok and isinstance(r.dados, dict):
            S.perfil = r.dados
            S.meu_id = r.dados.get("id")
        else:
            _tratar_erro(r)
    return S.perfil


def _invalidar_perfil() -> None:
    S.perfil = None


def _meu_id() -> int | None:
    if S.meu_id is None:
        _perfil()
    return S.meu_id


def _membros_da_colecao(colecao: dict) -> None:
    cid = colecao["id"]
    st.markdown("**Membros**")
    r = client.listar_membros(*_cfg(), S.token, cid)
    if not r.ok:
        _tratar_erro(r)
        return
    sou_dono = colecao["meu_papel"] == "dono"
    for m in r.dados:
        c1, c2 = st.columns([3, 1])
        c1.markdown(f"{seguro(m['usuario']['nome'])} ({seguro(m['papel'])})")
        if sou_dono and m["papel"] != "dono" and c2.button("Remover", key=f"rm_membro_{cid}_{m['usuario']['id']}"):
            res = client.remover_membro(*_cfg(), S.token, cid, m["usuario"]["id"])
            if res.ok:
                _limpar_listas_de_colecao()
                S.aviso = "Membro removido."
                st.rerun()
            _tratar_erro(res)
    if not sou_dono:
        if st.button("Sair da coleção"):
            res = client.remover_membro(*_cfg(), S.token, cid, _meu_id())
            if res.ok:
                S.aviso = "Você saiu da coleção."
                _fechar_colecao()
            _tratar_erro(res)


def _administrar_colecao(colecao: dict) -> None:
    cid = colecao["id"]
    if colecao["tipo"] == "coletiva":
        with st.form(f"form_add_membro_{cid}", clear_on_submit=True):
            email = st.text_input("Adicionar membro por e-mail")
            enviar = st.form_submit_button("Adicionar membro")
        if enviar:
            res = client.adicionar_membro(*_cfg(), S.token, cid, email)
            if res.ok:
                S.aviso = "Membro adicionado."
                st.rerun()
            _tratar_erro(res)
    st.divider()
    with st.form(f"form_renomear_{cid}"):
        nome = st.text_input("Nome", value=colecao["nome"], max_chars=120)
        descricao = st.text_area("Descrição", value=colecao.get("descricao") or "", max_chars=2000)
        enviar = st.form_submit_button("Salvar alterações")
    if enviar:
        res = client.alterar_colecao(*_cfg(), S.token, cid, {"nome": nome, "descricao": descricao or None})
        if res.ok:
            S.aviso = "Coleção atualizada."
            st.rerun()
        _tratar_erro(res)
    if st.button("Excluir coleção"):
        S.confirmando_exclusao_colecao = True
        st.rerun()
    if S.confirmando_exclusao_colecao:
        st.warning("Excluir a coleção remove os membros e os vínculos, mas não apaga os relatos.")
        c1, c2 = st.columns(2)
        if c1.button("Confirmar exclusão da coleção"):
            res = client.excluir_colecao(*_cfg(), S.token, cid)
            S.confirmando_exclusao_colecao = False
            if res.ok:
                S.aviso = "Coleção excluída."
                _fechar_colecao()
            _tratar_erro(res)
        if c2.button("Cancelar", key="cancelar_exclusao_colecao"):
            S.confirmando_exclusao_colecao = False
            st.rerun()


def _erro_de_termo(res: client.Resultado) -> None:
    """409 de termo repetido: diz qual conceito já tem o termo (a API informa o id)."""
    if res.conceito_id is not None:
        r = client.obter_conceito(*_cfg(), S.token, res.conceito_id)
        if r.ok:
            st.error(f"{seguro(res.mensagem)} Conceito existente: {seguro(r.dados['termo_preferido'])}.")
            return
    _tratar_erro(res)


def _tela_conceitos() -> None:
    st.subheader("Conceitos")
    st.caption(AVISO_CONCEITOS)
    with st.form("form_busca_conceitos"):
        q = st.text_input("Buscar por termo", max_chars=100)
        st.form_submit_button("Buscar")
    r = client.listar_conceitos(*_cfg(), S.token, q=q.strip() or None, limite=50)
    if not r.ok:
        _tratar_erro(r)
        return
    if not r.dados["itens"]:
        st.info("Nenhum conceito encontrado.")
    for c in r.dados["itens"]:
        with st.container(border=True):
            st.markdown(f"**{seguro(c['termo_preferido'])}**")
            sinonimos = [t["termo"] for t in c["termos"] if not t["preferido"]]
            if sinonimos:
                st.caption("Sinônimos: " + ", ".join(seguro(s) for s in sinonimos))
            if c.get("descricao"):
                st.markdown(seguro(c["descricao"]))
            if st.button("Abrir", key=f"abrir_conceito_{c['id']}"):
                S.conceito_aberto = c["id"]
                S.confirmando_exclusao_conceito = False
                st.rerun()
    if r.dados["proximo_antes_de_id"] is not None:
        st.caption("Há mais conceitos; refine a busca.")
    st.divider()
    with st.form("form_novo_conceito", clear_on_submit=True):
        st.markdown("**Novo conceito**")
        st.warning("Conceitos são vistos por todos os usuários.")
        preferido = st.text_input("Termo preferido", max_chars=100)
        sinonimos_txt = st.text_input("Sinônimos (separados por vírgula)")
        descricao = st.text_area("Descrição (opcional)", max_chars=500)
        enviar = st.form_submit_button("Criar conceito")
    if enviar:
        dados: dict = {
            "termo_preferido": preferido,
            "sinonimos": [t.strip() for t in sinonimos_txt.split(",") if t.strip()],
        }
        if descricao:
            dados["descricao"] = descricao
        res = client.criar_conceito(*_cfg(), S.token, dados)
        if res.ok:
            S.aviso = "Conceito criado."
            st.rerun()
        _erro_de_termo(res)


def _fechar_conceito() -> None:
    S.conceito_aberto = None
    S.confirmando_exclusao_conceito = False
    st.rerun()


def _tela_conceito() -> None:
    cid = S.conceito_aberto
    r = client.obter_conceito(*_cfg(), S.token, cid)
    if not r.ok:
        _tratar_erro(r)
        if st.button("Voltar"):
            _fechar_conceito()
        return
    conceito = r.dados
    if st.button("Voltar"):
        _fechar_conceito()
    if S.aviso:
        st.success(S.aviso)
        S.aviso = None
    st.subheader(seguro(conceito["termo_preferido"]))
    st.caption(f"Criado por {seguro(conceito['criado_por']['nome'])} · {_dia(conceito['criado_em'])}")
    if conceito.get("descricao"):
        st.markdown(seguro(conceito["descricao"]))
    _termos_do_conceito(conceito)
    if conceito["pode_editar"]:  # só apresentação: a API é quem decide
        _editar_conceito(conceito)
    st.divider()
    _relatos_do_conceito(cid)


def _termos_do_conceito(conceito: dict) -> None:
    cid = conceito["id"]
    st.markdown("**Termos**")
    for t in conceito["termos"]:
        c1, c2, c3 = st.columns([3, 2, 1])
        c1.markdown(f"{seguro(t['termo'])} ({'preferido' if t['preferido'] else 'sinônimo'})")
        if not conceito["pode_editar"] or t["preferido"]:
            continue
        if c2.button("Tornar preferido", key=f"pref_{cid}_{t['id']}"):
            res = client.tornar_termo_preferido(*_cfg(), S.token, cid, t["id"])
            if res.ok:
                S.aviso = "Termo preferido alterado."
                st.rerun()
            _tratar_erro(res)
        if c3.button("Remover", key=f"rm_termo_{cid}_{t['id']}"):
            res = client.remover_termo(*_cfg(), S.token, cid, t["id"])
            if res.ok:
                S.aviso = "Termo removido."
                st.rerun()
            _tratar_erro(res)


def _editar_conceito(conceito: dict) -> None:
    cid = conceito["id"]
    with st.form(f"form_add_termo_{cid}", clear_on_submit=True):
        termo = st.text_input("Novo sinônimo", max_chars=100)
        enviar = st.form_submit_button("Adicionar sinônimo")
    if enviar:
        res = client.adicionar_termo(*_cfg(), S.token, cid, termo)
        if res.ok:
            S.aviso = "Sinônimo adicionado."
            st.rerun()
        _erro_de_termo(res)
    with st.form(f"form_descricao_conceito_{cid}"):
        descricao = st.text_area("Descrição", value=conceito.get("descricao") or "", max_chars=500)
        salvar = st.form_submit_button("Salvar descrição")
    if salvar:
        res = client.alterar_conceito(*_cfg(), S.token, cid, {"descricao": descricao or None})
        if res.ok:
            S.aviso = "Descrição atualizada."
            st.rerun()
        _tratar_erro(res)
    if st.button("Excluir conceito"):
        S.confirmando_exclusao_conceito = True
        st.rerun()
    if S.confirmando_exclusao_conceito:
        st.warning("A exclusão é definitiva. Conceitos em uso por relatos não podem ser excluídos.")
        c1, c2 = st.columns(2)
        if c1.button("Confirmar exclusão do conceito"):
            res = client.excluir_conceito(*_cfg(), S.token, cid)
            S.confirmando_exclusao_conceito = False
            if res.ok:
                S.aviso = "Conceito excluído."
                _fechar_conceito()
            _tratar_erro(res)
        if c2.button("Cancelar", key="cancelar_exclusao_conceito"):
            S.confirmando_exclusao_conceito = False
            st.rerun()


def _relatos_do_conceito(cid: int) -> None:
    st.markdown("**Relatos com este conceito**")
    r = client.listar_relatos_do_conceito(*_cfg(), S.token, cid, limite=50)
    if not r.ok:
        _tratar_erro(r)
        return
    if not r.dados["itens"]:
        st.info("Nenhum relato visível para você com este conceito.")
    # A lista do conceito é lida de novo a cada tela; as coleções também (nada fica guardado).
    colecoes = _colecoes_dos_cards(f"conc{cid}", r.dados["itens"], guardar=False)
    for item in r.dados["itens"]:
        with st.container(border=True):
            st.markdown(f"**{seguro(item['titulo'])}**")
            st.caption(_legenda_do_item(item))
            linha = _linha_colecoes(colecoes.get(item["id"], []))
            if linha:
                st.caption(linha)
            st.markdown(seguro(item["trecho"]))
            if st.button("Abrir", key=f"abrir_conc{cid}_{item['id']}"):
                S.relato_aberto = item["id"]
                S.editando = False
                S.confirmando_exclusao = False
                st.rerun()
    if r.dados["proximo_antes_de_id"] is not None:
        st.caption("Há mais relatos; mostrando os 50 mais recentes.")


def _recarregar_apos_erro(res: client.Resultado) -> None:
    """404 e 409 mostram a mensagem da API e recarregam a lista; os demais erros seguem o tratamento comum."""
    if res.status in (404, 409):
        S.aviso_erro = res.mensagem
        st.rerun()
    _tratar_erro(res)


def _bloco_relacionados_do_relato(relato: dict) -> None:
    """Relatos relacionados (confirmados por pessoas). O botao Desfazer so esconde a acao: a API decide (403)."""
    r = client.relacionados_do_relato(*_cfg(), S.token, relato["id"])
    if not r.ok:
        _tratar_erro(r)
        return
    st.markdown("**Relacionados**")
    if not r.dados:
        st.caption("Nenhum relato relacionado.")
        return
    meu = _meu_id()
    for item in r.dados:
        outro = item["relato"]
        with st.container(border=True):
            st.markdown(f"**{seguro(outro['titulo'])}**")
            st.caption(_legenda_do_item(outro))
            st.markdown(seguro(outro["trecho"]))
            col1, col2 = st.columns(2)
            if col1.button("Abrir", key=f"abrir_rel_{relato['id']}_{outro['id']}"):
                S.relato_aberto = outro["id"]
                S.editando = False
                S.confirmando_exclusao = False
                st.rerun()
            if (relato["pode_alterar"] or outro["autor"]["id"] == meu) and col2.button(
                "Desfazer", key=f"desfazer_rel_{item['relacionamento_id']}"
            ):
                res = client.desfazer_relacionamento(*_cfg(), S.token, item["relacionamento_id"])
                if res.ok:
                    S.aviso = "Relacionamento desfeito."
                    st.rerun()
                _recarregar_apos_erro(res)


def _tela_sugestoes() -> None:
    st.subheader("Sugestões de relatos relacionados")
    st.caption("Relatos de outros autores parecidos com os seus. Confirme se há relação ou rejeite para não ver de novo.")
    r = client.listar_sugestoes(*_cfg(), S.token)
    if not r.ok:
        _tratar_erro(r)
        return
    if not r.dados:
        st.info("Nenhuma sugestão no momento.")
        return
    for sug in r.dados:
        meu, outro = sug["meu_relato"], sug["outro_relato"]
        with st.container(border=True):
            c1, c2 = st.columns(2)
            with c1:
                st.markdown("**Seu relato**")
                st.markdown(f"**{seguro(meu['titulo'])}**")
                st.markdown(seguro(meu["trecho"]))
            with c2:
                st.markdown(f"**Relato de {seguro(outro['autor']['nome'])}**")
                st.markdown(f"**{seguro(outro['titulo'])}**")
                st.markdown(seguro(outro["trecho"]))
            b1, b2 = st.columns(2)
            if b1.button("Confirmar", key=f"confirmar_sug_{sug['id']}"):
                res = client.confirmar_sugestao(*_cfg(), S.token, sug["id"])
                if res.ok:
                    S.aviso = "Relacionamento confirmado."
                    st.rerun()
                _recarregar_apos_erro(res)
            if b2.button("Rejeitar", key=f"rejeitar_sug_{sug['id']}"):
                res = client.rejeitar_sugestao(*_cfg(), S.token, sug["id"])
                if res.ok:
                    S.aviso = "Sugestão rejeitada."
                    st.rerun()
                _recarregar_apos_erro(res)


def _ao_trocar_secao() -> None:
    """Callback do radio: roda antes do script, entao um clique basta. Nada recem-criado sobrevive a troca."""
    S.pagina = S.secao
    S.relato_aberto = None
    S.editando = False
    S.confirmando_exclusao = False
    S.colecao_aberta = None
    S.confirmando_exclusao_colecao = False
    S.conceito_aberto = None
    S.confirmando_exclusao_conceito = False
    for chave in list(S.keys()):
        if chave.startswith(PREFIXOS_SEGREDOS):
            del S[chave]


def _tela_principal() -> None:
    perfil = _perfil()
    paginas = [*PAGINAS, PAGINA_ADMIN] if perfil and perfil.get("papel") == "admin" else PAGINAS
    if S.pagina not in paginas:
        S.pagina = PAGINAS[0]
    S.secao = S.pagina  # a navegacao programatica (abrir relato, salvar) muda S.pagina; o radio acompanha
    with st.sidebar:
        if st.button("Sair"):
            _sair()
        st.radio("Seção", paginas, key="secao", on_change=_ao_trocar_secao)
    if perfil and perfil.get("tem_codigo_recuperacao") is False:
        st.warning(AVISO_SEM_CODIGO)
    if S.relato_aberto is not None and S.pagina != "Novo relato":
        _tela_relato()
        return
    if S.aviso_erro:
        st.warning(seguro(S.aviso_erro))
        S.aviso_erro = None
    if S.aviso:
        st.success(S.aviso)
        S.aviso = None
    if S.pagina == "Meus relatos":
        _tela_lista("meus", "meus")
    elif S.pagina == "Explorar":
        _tela_lista("todos", "todos")
    elif S.pagina == "Coleções":
        if S.colecao_aberta is None:
            _tela_colecoes()
        else:
            _tela_colecao()
    elif S.pagina == "Conceitos":
        if S.conceito_aberto is None:
            _tela_conceitos()
        else:
            _tela_conceito()
    elif S.pagina == "Sugestões":
        _tela_sugestoes()
    elif S.pagina == "Minha conta":
        conta.tela(_cfg(), S.token, _tratar_erro, _sair, S.perfil, _invalidar_perfil)
    elif S.pagina == PAGINA_ADMIN:
        admin.tela(_cfg(), S.token, _tratar_erro, _meu_id())
    else:
        st.subheader("Novo relato")
        _formulario(None)


if S.token is None:
    _tela_entrada()
else:
    _tela_principal()
