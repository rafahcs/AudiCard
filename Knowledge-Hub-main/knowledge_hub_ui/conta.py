"""Tela "Minha conta" (fase 10, secao 4.2) e o bloco que mostra um codigo de recuperacao uma unica vez.

Regras: a API decide; a tela so apresenta. Senha, codigo de recuperacao e token de API nunca vao para
log, URL nem disco. O token e o codigo recem-criados ficam em `st.session_state` (chaves `segredo_*`)
so ate serem dispensados, ate a pessoa mudar de secao ou sair.
"""

from datetime import UTC, date, datetime, time, timedelta

import streamlit as st

from knowledge_hub_ui import client
from knowledge_hub_ui.texto import seguro

S = st.session_state

AVISO_CODIGO = (
    "Guarde este código num lugar seguro. Ele é a única forma de recuperar sua senha e não será mostrado "
    "de novo. Quem tem seu e-mail e este código entra na sua conta: trate-o como uma senha."
)
AVISO_TOKEN = "Copie agora: ele não será mostrado de novo."
AVISO_SENHA_ALTERADA = (
    "Senha alterada. Entre novamente com a senha nova. Os tokens de API continuam valendo: "
    "depois de entrar, revogue em Minha conta os que não deve mais usar."
)
EXPLICACAO_TOKENS = (
    "Um token de API serve para integrações, como o Audio-Transcriber, enviarem relatos em seu nome. "
    "O Audio-Transcriber pode ser conectado pelo script dele: crie o token aqui e informe-o lá."
)
SENHA_DIFERENTE = "A repetição da senha nova não confere."


def mostrar_codigo(codigo: str, chave: str) -> bool:
    """Mostra o codigo de recuperacao com o aviso. Devolve True quando a pessoa clica em "Guardei o código"."""
    st.warning(AVISO_CODIGO)
    st.code(codigo, language=None)
    return st.button("Guardei o código", key=chave)


def _momento(valor: object) -> str:
    if not valor:
        return "—"
    return seguro(str(valor)[:16].replace("T", " "))


def _parse(valor: object) -> datetime | None:
    if not isinstance(valor, str) or not valor:
        return None
    try:
        momento = datetime.fromisoformat(valor.replace("Z", "+00:00"))
    except ValueError:
        return None
    return momento if momento.tzinfo else momento.replace(tzinfo=UTC)


def _situacao(token: dict) -> str:
    if token.get("revogado_em"):
        return "revogado"
    expira = _parse(token.get("expira_em"))
    if expira is not None and expira <= datetime.now(UTC):
        return "expirado"
    return "ativo"


def tela(cfg: tuple[str, float], token: str, tratar_erro, _sair, perfil: dict | None, invalidar_perfil) -> None:
    """`tratar_erro(resultado)`: 401 volta ao login, o resto mostra a mensagem da API.
    `_sair(mensagem)`: encerra a sessao. `invalidar_perfil()`: obriga a reler `GET /usuarios/me`."""
    st.subheader("Minha conta")
    _dados(perfil)
    st.divider()
    _trocar_senha(cfg, token, tratar_erro, _sair)
    st.divider()
    _codigo_de_recuperacao(cfg, token, tratar_erro, perfil, invalidar_perfil)
    st.divider()
    _tokens(cfg, token, tratar_erro)


def _dados(perfil: dict | None) -> None:
    if not perfil:
        st.info("Não foi possível carregar os dados da conta.")
        return
    st.markdown(f"**Nome:** {seguro(perfil.get('nome'))}")
    st.markdown(f"**E-mail:** {seguro(perfil.get('email'))}")
    st.markdown(f"**Papel:** {'administrador' if perfil.get('papel') == 'admin' else 'usuário'}")


def _trocar_senha(cfg, token, tratar_erro, _sair) -> None:
    st.markdown("**Trocar senha**")
    with st.form("form_trocar_senha", clear_on_submit=True):
        atual = st.text_input("Senha atual", type="password")
        nova = st.text_input("Senha nova (mínimo 5 caracteres)", type="password")
        repeticao = st.text_input("Repita a senha nova", type="password")
        enviar = st.form_submit_button("Trocar senha")
    if not enviar:
        return
    if nova != repeticao:
        st.error(SENHA_DIFERENTE)  # conferencia de digitacao: nao chama a API
        return
    r = client.trocar_senha(*cfg, token, atual, nova)
    if r.ok:
        _sair(AVISO_SENHA_ALTERADA)
    tratar_erro(r)


def _codigo_de_recuperacao(cfg, token, tratar_erro, perfil, invalidar_perfil) -> None:
    st.markdown("**Código de recuperação**")
    novo = S.get("segredo_codigo_conta")
    if novo:
        if mostrar_codigo(novo, "guardei_codigo_conta"):
            S.segredo_codigo_conta = None
            st.rerun()
        return
    if perfil and perfil.get("tem_codigo_recuperacao"):
        st.caption("Sua conta tem um código de recuperação. Gerar outro invalida o anterior.")
    else:
        st.warning("Sua conta ainda não tem código de recuperação.")
    with st.form("form_gerar_codigo", clear_on_submit=True):
        senha = st.text_input("Senha atual", type="password")
        enviar = st.form_submit_button("Gerar novo código")
    if not enviar:
        return
    r = client.gerar_codigo_recuperacao(*cfg, token, senha)
    if r.ok and isinstance(r.dados, dict) and isinstance(r.dados.get("codigo_recuperacao"), str):
        S.segredo_codigo_conta = r.dados["codigo_recuperacao"]
        invalidar_perfil()
        st.rerun()
    tratar_erro(r)


def _tokens(cfg, token, tratar_erro) -> None:
    st.markdown("**Tokens de API**")
    st.caption(EXPLICACAO_TOKENS)
    criado = S.get("segredo_token")
    if criado:
        st.success(f"Token criado: {seguro(criado['nome'])}")
        st.warning(AVISO_TOKEN)
        st.code(criado["token"], language=None)
        if st.button("Já copiei", key="ja_copiei_token"):
            S.segredo_token = None
            st.rerun()
    r = client.listar_tokens_api(*cfg, token)
    if not r.ok:
        tratar_erro(r)
        return
    if not r.dados:
        st.caption("Nenhum token de API.")
    for t in r.dados:
        _linha_do_token(cfg, token, tratar_erro, t)
    _criar_token(cfg, token, tratar_erro)


def _linha_do_token(cfg, token, tratar_erro, t: dict) -> None:
    situacao = _situacao(t)
    with st.container(border=True):
        st.markdown(f"**{seguro(t['nome'])}** · {situacao}")
        st.caption(
            f"prefixo {seguro(t['prefixo'])} · criado em {_momento(t['criado_em'])}"
            f" · expira em {_momento(t.get('expira_em'))} · último uso {_momento(t.get('ultimo_uso_em'))}"
        )
        if situacao == "revogado":
            return
        if S.get("conta_revogando") == t["id"]:
            st.warning("Revogar o token é definitivo: quem o usa perde o acesso na hora.")
            c1, c2 = st.columns(2)
            if c1.button("Confirmar revogação", key=f"confirmar_revogar_{t['id']}"):
                S.conta_revogando = None
                res = client.revogar_token_api(*cfg, token, t["id"])
                if res.ok:
                    S.aviso = "Token revogado."
                    st.rerun()
                tratar_erro(res)
            if c2.button("Cancelar", key=f"cancelar_revogar_{t['id']}"):
                S.conta_revogando = None
                st.rerun()
        elif st.button("Revogar", key=f"revogar_token_{t['id']}"):
            S.conta_revogando = t["id"]
            st.rerun()


def _criar_token(cfg, token, tratar_erro) -> None:
    with st.form("form_criar_token", clear_on_submit=True):
        nome = st.text_input("Nome do token", max_chars=100)
        com_data = st.checkbox("Com data de expiração")
        amanha = date.today() + timedelta(days=1)
        data = st.date_input("Expira em", value=amanha + timedelta(days=29), min_value=amanha)
        enviar = st.form_submit_button("Criar token")
    if not enviar:
        return
    expira = datetime.combine(data, time(23, 59, 59), tzinfo=UTC).isoformat() if com_data else None
    r = client.criar_token_api(*cfg, token, nome, expira)
    if r.ok and isinstance(r.dados, dict) and isinstance(r.dados.get("token"), str):
        S.segredo_token = {"nome": r.dados.get("nome", ""), "token": r.dados["token"]}
        st.rerun()
    tratar_erro(r)
