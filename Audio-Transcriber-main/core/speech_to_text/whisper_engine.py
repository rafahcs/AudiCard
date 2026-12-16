from importlib.util import find_spec
import logging
import os
import ssl

# Necessário em redes corporativas com proxy SSL que intercepta HTTPS
os.environ.setdefault("CURL_CA_BUNDLE", "")
os.environ.setdefault("REQUESTS_CA_BUNDLE", "")
ssl._create_default_https_context = ssl._create_unverified_context  # type: ignore[attr-defined]

import numpy as np
from pydub import AudioSegment

from config.settings import settings
from core.speech_to_text.base import Segment, SpeechToTextEngine, Transcript

logger = logging.getLogger(__name__)


def _amostras(wav_path: str) -> np.ndarray:
    """Lê o WAV como float32 mono a 16 kHz, o formato do Whisper.

    Entregar as amostras, e não o caminho, dispensa o PyAV, incompatível com o faster-whisper
    em algumas versões (TypeError em av.open), e o FFmpeg.
    """
    audio = AudioSegment.from_wav(wav_path).set_channels(1).set_frame_rate(16000).set_sample_width(2)
    return np.frombuffer(audio.raw_data, dtype=np.int16).astype(np.float32) / 32768.0


class WhisperEngine(SpeechToTextEngine):
    def __init__(self) -> None:
        self._model = None

    def is_ready(self) -> bool:
        return find_spec("faster_whisper") is not None

    def _load_model(self):
        if self._model is None:
            from faster_whisper import WhisperModel
            logger.info(
                "Carregando Whisper (%s) em %s ...",
                settings.whisper_model_size,
                settings.whisper_device,
            )
            self._model = WhisperModel(
                settings.whisper_model_size,
                device=settings.whisper_device,
                download_root=settings.whisper_model_dir,
                compute_type="int8",
            )
            logger.info("Whisper carregado.")
        return self._model

    def transcribe(self, wav_path: str) -> Transcript:
        model = self._load_model()
        logger.info("Transcrevendo '%s' com Whisper ...", wav_path)

        segments_iter, info = model.transcribe(
            _amostras(wav_path),
            language=settings.whisper_language,
            vad_filter=True,
        )

        segments = [
            Segment(
                start=s.start,
                end=s.end,
                text=s.text.strip(),
                confidence=s.avg_logprob,
            )
            for s in segments_iter
            if s.text.strip()
        ]

        logger.info(
            "Whisper concluído: %d segmentos, idioma detectado=%s.",
            len(segments),
            info.language,
        )
        return Transcript(segments=segments, language=info.language)
