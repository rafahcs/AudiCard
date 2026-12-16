import logging
import signal
import threading
import time
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from types import FrameType
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from knowledge_hub import bootstrap
from knowledge_hub.core import fila
from knowledge_hub.core.config import get_settings
from knowledge_hub.core.db import SessionLocal, get_engine, ping_database
from knowledge_hub.modules.embeddings.config import EmbeddingSettings
from knowledge_hub.modules.relacionamentos.config import RelacionamentosSettings
from knowledge_hub.worker.config import WorkerSettings

logger = logging.getLogger("knowledge_hub.worker")


def install_signal_handlers(stop: threading.Event) -> dict[signal.Signals, Any]:
    """Faz SIGTERM/SIGINT pedirem a parada; devolve os handlers anteriores."""

    def _handle(signum: int, frame: FrameType | None) -> None:
        stop.set()

    return {sig: signal.signal(sig, _handle) for sig in (signal.SIGTERM, signal.SIGINT)}


PAUSA_INICIAL = 5.0
PAUSA_MAXIMA = 300.0
INTERVALO_RECUPERACAO = 60.0
INTERVALO_LIMPEZA = 3600.0
JOBS_POR_VOLTA = 100  # depois disso a volta termina (manutencao e heartbeat) e a proxima comeca sem espera


class Worker:
    def __init__(
        self,
        check_db: Callable[[], None],
        heartbeat_file: Path,
        poll_interval: float,
        stop: threading.Event,
        *,
        abrir_sessao: Callable[[], Session] | None = None,
        job_lease: float = 600,
        relogio: Callable[[], float] = time.monotonic,
    ) -> None:
        self._check_db = check_db
        self._heartbeat_file = heartbeat_file
        self._poll_interval = poll_interval
        self._stop = stop
        self._abrir_sessao = abrir_sessao  # sem sessao, o worker so mede o banco (fase 0.2)
        self._job_lease = job_lease
        self._relogio = relogio
        self._database_down = False
        # Pausa global quando a dependencia (Ollama) esta fora: dobra a cada falha seguida.
        self._pausa_ate = 0.0
        self._pausa_atual = 0.0
        self._motivo_indisponivel: str | None = None
        self._fila_com_erro = False
        self._proxima_recuperacao = 0.0
        self._proxima_limpeza = 0.0

    def run_once(self) -> bool:
        """Uma volta. Devolve True se pode haver mais jobs prontos (a proxima volta nao espera)."""
        banco_ok = True
        try:
            self._check_db()
        except Exception as exc:
            banco_ok = False
            # So o nome da classe: a mensagem pode conter host, usuario ou URL.
            if self._database_down:
                logger.debug("banco continua indisponível (%s)", type(exc).__name__)
            else:
                logger.warning("banco indisponível (%s)", type(exc).__name__)
            self._database_down = True
        else:
            if self._database_down:
                logger.info("banco disponível novamente")
            else:
                logger.debug("banco disponível")
            self._database_down = False
        mais = False
        if banco_ok and self._abrir_sessao is not None:
            mais = self._volta_da_fila()
        # O heartbeat mede se o laco esta vivo, nao o estado do banco nem do Ollama.
        self._heartbeat_file.touch()
        return mais

    def _transacao(self, operacao: Callable[[Session], Any]) -> Any:
        assert self._abrir_sessao is not None
        db = self._abrir_sessao()
        try:
            retorno = operacao(db)
            db.commit()
            return retorno
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def _volta_da_fila(self) -> bool:
        try:
            mais = self._processar_fila()
        except Exception as exc:  # noqa: BLE001 - so a classe vai ao log (a mensagem pode ter dados)
            if not self._fila_com_erro:
                logger.warning("falha ao processar a fila (%s)", type(exc).__name__)
            self._fila_com_erro = True
            return False
        self._fila_com_erro = False
        return mais

    def _manutencao(self, agora: float) -> None:
        if agora >= self._proxima_recuperacao:
            self._proxima_recuperacao = agora + INTERVALO_RECUPERACAO
            n = self._transacao(lambda db: fila.recuperar_presos(db, self._job_lease))
            if n:
                logger.warning("%d job(s) preso(s) devolvido(s) à fila", n)
        if agora >= self._proxima_limpeza:
            self._proxima_limpeza = agora + INTERVALO_LIMPEZA
            while not self._stop.is_set():
                if self._transacao(fila.limpar_concluidos) < fila.LOTE_LIMPEZA:
                    break

    def _proxima_pausa(self) -> float:
        return PAUSA_INICIAL if self._pausa_atual == 0 else min(self._pausa_atual * 2, PAUSA_MAXIMA)

    def _processar_fila(self) -> bool:
        agora = self._relogio()
        if agora < self._pausa_ate:
            return False
        self._manutencao(agora)
        for _ in range(JOBS_POR_VOLTA):
            if self._stop.is_set():
                return False
            job = self._transacao(fila.pegar_proximo)
            if job is None:
                return False
            pausa = self._proxima_pausa()
            desfecho = fila.processar(self._abrir_sessao, job, timedelta(seconds=pausa))
            self._heartbeat_file.touch()  # entre um job e outro
            logger.debug("job %d (%s): %s", job.id, job.tipo, desfecho.estado)
            if desfecho.indisponivel:
                self._iniciar_pausa(pausa, desfecho)
                return False
            self._fim_da_pausa()
        return True

    def _iniciar_pausa(self, pausa: float, desfecho: fila.Desfecho) -> None:
        # Aviso so na primeira falha da sequencia (ou se o motivo mudou).
        if self._motivo_indisponivel != desfecho.motivo:
            if desfecho.aviso:
                logger.warning("%s", desfecho.aviso)
            else:
                logger.warning("dependência indisponível (%s); jobs em pausa", desfecho.motivo)
        self._motivo_indisponivel = desfecho.motivo
        self._pausa_atual = pausa
        self._pausa_ate = self._relogio() + pausa

    def _fim_da_pausa(self) -> None:
        if self._motivo_indisponivel is not None:
            logger.info("dependência disponível novamente")
        self._motivo_indisponivel = None
        self._pausa_atual = 0.0
        self._pausa_ate = 0.0

    def run(self) -> int:
        while not self._stop.is_set():
            if not self.run_once():
                self._stop.wait(self._poll_interval)
        self._heartbeat_file.unlink(missing_ok=True)
        logger.info("worker encerrado")
        return 0


def main() -> int:
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        logging.getLogger().setLevel(get_settings().log_level)
        settings = WorkerSettings()
        embeddings = EmbeddingSettings()
        sugestoes = RelacionamentosSettings()
    except ValidationError as exc:
        # So os nomes dos campos: nunca os valores (a URL configurada nao pode ir ao log).
        fields = sorted({".".join(map(str, e["loc"])) or "geral" for e in exc.errors()})
        logger.error("configuração inválida (campos: %s)", ", ".join(fields))
        return 2

    logger.info(
        "worker iniciado (intervalo=%ss, modelo=%s)", settings.poll_interval, embeddings.embedding_model
    )
    stop = threading.Event()
    install_signal_handlers(stop)
    try:
        bootstrap.registrar_tratadores(config=embeddings, config_sugestoes=sugestoes)
        engine = get_engine()
        worker = Worker(
            lambda: ping_database(engine),
            settings.heartbeat_file,
            settings.poll_interval,
            stop,
            abrir_sessao=SessionLocal,
            job_lease=settings.job_lease,
        )
        return worker.run()
    finally:
        if get_engine.cache_info().currsize:
            get_engine().dispose()
