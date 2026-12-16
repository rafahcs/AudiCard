import streamlit as st


def get_relator() -> str:
    return st.session_state.get("relator", "")

def set_relator(v: str):
    st.session_state["relator"] = v

def get_transcript() -> str:
    return st.session_state.get("transcript", "")

def set_transcript(v: str):
    st.session_state["transcript"] = v

def get_report() -> dict | None:
    return st.session_state.get("report")

def set_report(v: dict):
    st.session_state["report"] = v

def clear_report():
    st.session_state.pop("report", None)
    st.session_state.pop("transcript", None)
    clear_envio()


# --- Knowledge Hub (fase 9) ---
# Nada aqui guarda o token: só o resultado do envio, a conta (nome e estado) e a escolha de visibilidade.
KH_VISIBILIDADE_KEY = "kh_visibilidade"


def get_envio() -> dict | None:
    return st.session_state.get("kh_envio")


def set_envio(arquivo, sucesso: bool, repetido: bool, mensagem: str):
    st.session_state["kh_envio"] = {
        "file": arquivo,
        "sucesso": sucesso,
        "repetido": repetido,
        "mensagem": mensagem,
    }


def clear_envio():
    """Esquece o resultado do envio e volta o seletor de visibilidade para "Só eu"."""
    st.session_state.pop("kh_envio", None)
    st.session_state.pop(KH_VISIBILIDADE_KEY, None)


def get_conta_kh() -> dict | None:
    return st.session_state.get("kh_conta")


def set_conta_kh(v: dict):
    st.session_state["kh_conta"] = v
