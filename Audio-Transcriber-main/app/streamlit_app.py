import re
import time

import requests
import streamlit as st

from app.components.report_form import render as render_report
from app.state.session import (
    KH_VISIBILIDADE_KEY,
    clear_envio,
    clear_report,
    get_conta_kh,
    get_envio,
    get_relator,
    get_report,
    get_transcript,
    set_conta_kh,
    set_envio,
    set_relator,
    set_report,
    set_transcript,
)

API_URL = "http://localhost:8000"

# --- Knowledge Hub (fase 9): só ativo com token configurado ---
KH_CONTA_VALIDADE_S = 60
KH_VISIBILIDADES = {"Só eu": "privado", "Todos os usuários": "publico"}
KH_MSG_CONFIG = "Configuração do Knowledge Hub inválida. Confira o .env ou conecte de novo."

st.set_page_config(page_title="Relato de Problema TI", layout="centered")
st.title("Relato de Problema — TI")


def _kh_ativo() -> bool:
    from config.settings import settings

    return bool(settings.knowledge_hub_token.get_secret_value())


def _kh_cliente():
    """Cliente do Knowledge Hub; levanta ErroDeConfiguracao se URL ou token forem inválidos."""
    from services.knowledge_hub_client import KnowledgeHubClient

    return KnowledgeHubClient.de_configuracao()


def _kh_conta() -> dict:
    """Estado da conta, guardado por 60 s na sessão (sem o token)."""
    guardado = get_conta_kh()
    if guardado and time.monotonic() - guardado["em"] < KH_CONTA_VALIDADE_S:
        return guardado
    from services.knowledge_hub_client import ErroDeConfiguracao

    try:
        r = _kh_cliente().conta()
        conta = {"estado": r.estado, "nome": r.nome}
    except ErroDeConfiguracao:
        conta = {"estado": "configuracao", "nome": None}
    conta["em"] = time.monotonic()
    set_conta_kh(conta)
    return conta


def _escapar_markdown(texto: str) -> str:
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|<>~$&:@^=%\"'/])", r"\\\1", texto)


def _kh_barra_lateral():
    conta = _kh_conta()
    if conta["estado"] == "conectado":
        st.markdown(f"Knowledge Hub: conectado como **{_escapar_markdown(conta['nome'])}**")
    elif conta["estado"] == "recusado":
        st.warning("Knowledge Hub: token recusado. Conecte de novo.")
    elif conta["estado"] == "indisponivel":
        st.warning("Knowledge Hub: indisponível.")
    else:
        st.warning("Knowledge Hub: configuração inválida.")


def _kh_enviar(report: dict, updated: dict):
    from services.knowledge_hub_client import ErroDeConfiguracao

    visibilidade = KH_VISIBILIDADES.get(st.session_state.get(KH_VISIBILIDADE_KEY), "privado")
    arquivo = report.get("file")
    try:
        with st.spinner("Enviando ao Knowledge Hub..."):
            r = _kh_cliente().enviar(updated, visibilidade)
        set_envio(arquivo, r.sucesso, r.repetido, r.mensagem)
    except ErroDeConfiguracao:
        set_envio(arquivo, False, False, KH_MSG_CONFIG)
    st.rerun()


def _kh_secao_envio(report: dict, updated: dict):
    envio = get_envio()
    if envio is not None and envio["file"] != report.get("file"):
        envio = None  # resultado de outro relato
    enviado = bool(envio and envio["sucesso"])
    st.radio("Quem pode ver", list(KH_VISIBILIDADES), key=KH_VISIBILIDADE_KEY, disabled=enviado)
    if st.button("Enviar ao Knowledge Hub", key="btn_kh_enviar", disabled=enviado):
        _kh_enviar(report, updated)
    if envio:
        if not envio["sucesso"]:
            st.error(envio["mensagem"])
        elif envio["repetido"]:
            st.info(envio["mensagem"])
        else:
            st.success(envio["mensagem"])


def _transcribe(audio_bytes: bytes, filename: str, mime: str = "audio/wav") -> bool:
    if not get_relator().strip():
        st.warning("Informe seu nome na barra lateral antes de continuar.")
        return False
    with st.spinner("Transcrevendo..."):
        resp = requests.post(
            f"{API_URL}/process-audio",
            files={"file": (filename, audio_bytes, mime)},
        )
    if resp.status_code == 200:
        st.session_state.pop("report", None)
        set_transcript(resp.json().get("transcription", ""))
        st.rerun()
    else:
        st.error(f"Erro: {resp.json().get('detail', resp.status_code)}")
    return False


def _structure(text: str, relator: str):
    if not relator.strip():
        st.warning("Informe seu nome na barra lateral antes de continuar.")
        return
    if not text.strip():
        st.warning("Nenhum texto para estruturar.")
        return
    with st.spinner("Estruturando relato via IA..."):
        resp = requests.post(
            f"{API_URL}/structure-report",
            json={"text": text, "relator": relator},
        )
    if resp.status_code == 200:
        clear_envio()  # outro relato: sem resultado de envio e visibilidade volta a "Só eu"
        set_report(resp.json())
        st.rerun()
    else:
        st.error(f"Erro: {resp.json().get('detail', resp.status_code)}")


# --- Sidebar ---
with st.sidebar:
    st.header("Identificação")
    relator = st.text_input("Seu nome", value=get_relator())
    if relator != get_relator():
        set_relator(relator)

    st.divider()
    try:
        resp = requests.get(f"{API_URL}/health", timeout=2)
        info = resp.json()
        st.success("Backend online")
        st.caption(
            f"Transcrição: {'✓' if info.get('transcription_available') else '✗'}  |  "
            f"IA: {'✓' if info.get('ai_available') else '✗'}"
        )
    except Exception:
        st.error("Backend offline — execute scripts\\run_dev.ps1 no PowerShell.")

    if _kh_ativo():
        st.divider()
        _kh_barra_lateral()


# --- Resultado (se já tiver relato estruturado) ---
report = get_report()
if report:
    updated = render_report(report)
    st.divider()
    col1, col2 = st.columns([2, 1])
    with col1:
        if st.button("Confirmar e Salvar", type="primary"):
            updated["status"] = "Corrigido"
            set_report(updated)
            st.success(f"Salvo em: {report.get('file', 'data/reports/')}")
    with col2:
        if st.button("Novo relato"):
            clear_report()
            st.rerun()
    if _kh_ativo():
        _kh_secao_envio(report, updated)
    st.stop()


# --- Transcrição (se já tiver texto, mostra antes das abas) ---
transcript = get_transcript()
if transcript:
    st.subheader("Transcrição")
    edited = st.text_area("Revise o texto antes de estruturar", value=transcript, height=150)
    col1, col2 = st.columns([2, 1])
    with col1:
        if st.button("Estruturar Relato", type="primary", key="btn_structure"):
            _structure(edited, relator)
    with col2:
        if st.button("Regravar / Novo", key="btn_reset"):
            set_transcript("")
            st.rerun()
    st.stop()


# --- Entrada ---
tab_gravar, tab_upload, tab_texto = st.tabs(["Gravar", "Upload", "Texto"])

with tab_gravar:
    # Gravador nativo do Streamlit: já devolve WAV 16 kHz, que não precisa de FFmpeg
    gravacao = st.audio_input("Clique no microfone para gravar e clique de novo para parar.", key="recorder")
    if gravacao:
        if st.button("Transcrever", key="btn_transcribe_rec", type="primary"):
            _transcribe(gravacao.getvalue(), "gravacao.wav", "audio/wav")

with tab_upload:
    uploaded = st.file_uploader(
        "Envie um arquivo de áudio",
        type=["wav", "mp3", "ogg", "flac", "m4a", "mp4", "webm"],
    )
    if uploaded:
        if st.button("Transcrever", key="btn_transcribe_upload", type="primary"):
            _transcribe(uploaded.getvalue(), uploaded.name, uploaded.type)

with tab_texto:
    texto = st.text_area("Descreva o problema livremente", height=180, key="texto_livre")
    if st.button("Estruturar Relato", key="btn_structure_text", type="primary"):
        _structure(texto, relator)
