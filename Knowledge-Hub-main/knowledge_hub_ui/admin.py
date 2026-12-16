"""Tela "Administração" (fase 10, secao 4.3). Esconder a entrada e so apresentacao: quem decide e a API."""

import streamlit as st

from knowledge_hub_ui import client
from knowledge_hub_ui.texto import seguro

S = st.session_state

AVISO_DESATIVAR = "Desativar derruba as sessões e os tokens de API da pessoa. Ela só volta a entrar se for reativada."
AVISO_SENHA_TEMPORARIA = (
    "Entregue a senha temporária à pessoa por fora do sistema (pessoalmente ou por outro canal seguro) e "
    "recomende que ela troque a senha e gere um código de recuperação novo. As sessões abertas dela caem; "
    "os tokens de API continuam valendo."
)


def _dia(valor: object) -> str:
    return seguro(str(valor)[:10])


def tela(cfg: tuple[str, float], token: str, tratar_erro, meu_id: int | None) -> None:
    st.subheader("Administração")
    r = client.listar_usuarios(*cfg, token)
    if not r.ok:
        tratar_erro(r)  # 403 de quem nao e admin aparece como mensagem
        return
    st.markdown("**Usuários**")
    for u in r.dados:
        _linha(cfg, token, tratar_erro, u, meu_id)
    st.divider()
    _criar_admin(cfg, token, tratar_erro)


def _linha(cfg, token, tratar_erro, u: dict, meu_id: int | None) -> None:
    uid = u["id"]
    propria = uid == meu_id
    with st.container(border=True):
        st.markdown(f"**{seguro(u['nome'])}** · {seguro(u['email'])}")
        st.caption(
            f"{'administrador' if u['papel'] == 'admin' else 'usuário'}"
            f" · {'ativo' if u['ativo'] else 'inativo'} · criado em {_dia(u['criado_em'])}"
            + (" · você" if propria else "")
        )
        pendente = S.get("admin_pendente")
        if pendente and pendente["id"] == uid:
            _confirmacao(cfg, token, tratar_erro, u, pendente["acao"])
            return
        c1, c2 = st.columns(2)
        if u["ativo"]:
            if c1.button("Desativar", key=f"desativar_{uid}"):
                S.admin_pendente = {"id": uid, "acao": "desativar"}
                st.rerun()
        elif c1.button("Reativar", key=f"reativar_{uid}"):
            res = client.definir_ativo(*cfg, token, uid, True)
            if res.ok:
                S.aviso = "Conta reativada."
                st.rerun()
            tratar_erro(res)
        if not propria and c2.button("Definir senha temporária", key=f"senha_{uid}"):
            S.admin_pendente = {"id": uid, "acao": "senha"}
            st.rerun()


def _confirmacao(cfg, token, tratar_erro, u: dict, acao: str) -> None:
    uid = u["id"]
    if acao == "desativar":
        st.warning(AVISO_DESATIVAR)
        c1, c2 = st.columns(2)
        if c1.button("Confirmar desativação", key=f"confirmar_desativar_{uid}"):
            S.admin_pendente = None
            res = client.definir_ativo(*cfg, token, uid, False)
            if res.ok:
                S.aviso = "Conta desativada."
                st.rerun()
            tratar_erro(res)
        if c2.button("Cancelar", key=f"cancelar_desativar_{uid}"):
            S.admin_pendente = None
            st.rerun()
        return
    st.warning(AVISO_SENHA_TEMPORARIA)
    with st.form(f"form_senha_temporaria_{uid}", clear_on_submit=True):
        senha = st.text_input("Senha temporária (mínimo 5 caracteres)", type="password")
        confirmar = st.form_submit_button("Confirmar senha temporária")
    if st.button("Cancelar", key=f"cancelar_senha_{uid}"):
        S.admin_pendente = None
        st.rerun()
    if confirmar:
        res = client.definir_senha(*cfg, token, uid, senha)
        if res.ok:
            S.admin_pendente = None
            S.aviso = (
                "Senha temporária definida. Entregue-a à pessoa por fora do sistema e recomende que ela "
                "troque a senha e gere um código de recuperação novo."
            )
            st.rerun()
        tratar_erro(res)


def _criar_admin(cfg, token, tratar_erro) -> None:
    with st.form("form_criar_admin", clear_on_submit=True):
        st.markdown("**Criar conta de administrador**")
        st.caption("Usuários comuns se cadastram sozinhos na tela de entrada.")
        email = st.text_input("E-mail")
        nome = st.text_input("Nome", max_chars=120)
        senha = st.text_input("Senha inicial (mínimo 5 caracteres)", type="password")
        enviar = st.form_submit_button("Criar administrador")
    if not enviar:
        return
    res = client.criar_usuario(*cfg, token, email, nome, senha, papel="admin")
    if res.ok:
        S.aviso = "Conta de administrador criada."
        st.rerun()
    tratar_erro(res)
