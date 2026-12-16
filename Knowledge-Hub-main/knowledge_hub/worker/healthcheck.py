import time
from pathlib import Path

from pydantic import ValidationError

from knowledge_hub.worker.config import WorkerSettings


def is_healthy(path: Path, max_age: float, now: float | None = None) -> bool:
    try:
        modified = path.stat().st_mtime
    except OSError:
        return False
    return (time.time() if now is None else now) - modified < max_age


def main() -> int:
    try:
        settings = WorkerSettings()
    except ValidationError:
        return 1
    return 0 if is_healthy(settings.heartbeat_file, settings.heartbeat_max_age) else 1


if __name__ == "__main__":
    raise SystemExit(main())
