import os
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

DEFAULT_API_BASE_URL = "http://api:8000"
# Acima dos ~4 s que o /health leva para responder 503 com o banco fora.
DEFAULT_API_TIMEOUT = "10"


@dataclass(frozen=True)
class UiSettings:
    api_base_url: str
    api_timeout: float


def load_ui_settings(env: Mapping[str, str] = os.environ) -> UiSettings:
    """Le a configuracao da interface. As mensagens de erro nunca incluem o valor."""
    url = env.get("API_BASE_URL", DEFAULT_API_BASE_URL).strip()
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("API_BASE_URL deve ser http(s) com host")
    if parts.username is not None or parts.password is not None:
        raise ValueError("API_BASE_URL nao pode conter usuario ou senha")

    try:
        timeout = float(env.get("API_TIMEOUT", DEFAULT_API_TIMEOUT))
    except ValueError:
        raise ValueError("API_TIMEOUT deve ser um numero") from None
    if not 0 < timeout <= 30:
        raise ValueError("API_TIMEOUT deve estar entre 0 e 30")

    return UiSettings(api_base_url=url.rstrip("/"), api_timeout=timeout)
