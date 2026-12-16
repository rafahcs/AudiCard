"""Gravação pelo navegador: WAV nativo do Streamlit, sem FFmpeg instalado."""
import io
import os
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from streamlit.testing.v1 import AppTest

from core.audio.processor import to_vosk_wav
from core.speech_to_text.whisper_engine import WhisperEngine

RAIZ = Path(__file__).resolve().parents[2]


def _wav(segundos: float = 0.5, taxa: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(taxa)
        w.writeframes(b"\x01\x00" * int(taxa * segundos))
    return buf.getvalue()


class TestGravacao(unittest.TestCase):
    def _tela(self, gravacao, post):
        saude = mock.Mock(json=lambda: {"transcription_available": True, "ai_available": True})
        for alvo in (
            mock.patch("streamlit.audio_input", return_value=gravacao),
            mock.patch("requests.get", return_value=saude),
            mock.patch("requests.post", post),
            mock.patch("config.settings.settings.knowledge_hub_token", mock.Mock(get_secret_value=lambda: "")),
        ):
            alvo.start()
            self.addCleanup(alvo.stop)
        at = AppTest.from_file(str(RAIZ / "app" / "streamlit_app.py"), default_timeout=30)
        at.session_state["relator"] = "Ana"
        return at.run()

    def test_gravacao_vai_ao_backend_como_wav(self):
        wav = _wav()
        post = mock.Mock(return_value=mock.Mock(status_code=200, json=lambda: {"transcription": "Texto falado."}))
        at = self._tela(io.BytesIO(wav), post)
        self.assertFalse(at.exception)
        at.button(key="btn_transcribe_rec").click().run()
        self.assertEqual(post.call_args.kwargs["files"]["file"], ("gravacao.wav", wav, "audio/wav"))
        self.assertIn("Texto falado.", [t.value for t in at.text_area])

    def test_sem_gravacao_nao_mostra_transcrever(self):
        at = self._tela(None, mock.Mock())
        self.assertFalse(at.exception)
        self.assertNotIn("btn_transcribe_rec", [b.key for b in at.button])

    def test_wav_e_convertido_sem_chamar_programa_externo(self):
        with tempfile.TemporaryDirectory() as pasta:
            origem = Path(pasta) / "gravacao.wav"
            origem.write_bytes(_wav())
            with mock.patch("subprocess.Popen", side_effect=FileNotFoundError("sem ffmpeg")):
                destino = to_vosk_wav(str(origem))
            try:
                with wave.open(destino) as w:
                    self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate()), (1, 2, 16000))
            finally:
                os.unlink(destino)

    def test_whisper_recebe_amostras_e_nao_o_caminho(self):
        with tempfile.TemporaryDirectory() as pasta:
            caminho = Path(pasta) / "a.wav"
            caminho.write_bytes(_wav(segundos=1, taxa=8000))
            modelo = mock.Mock()
            modelo.transcribe.return_value = (iter([]), mock.Mock(language="pt"))
            motor = WhisperEngine()
            with mock.patch.object(motor, "_load_model", return_value=modelo):
                motor.transcribe(str(caminho))
        amostras = modelo.transcribe.call_args.args[0]
        self.assertEqual(str(amostras.dtype), "float32")
        self.assertAlmostEqual(len(amostras), 16000, delta=10)  # 1 s reamostrado para 16 kHz
        self.assertLessEqual(float(abs(amostras).max()), 1.0)


if __name__ == "__main__":
    unittest.main()
