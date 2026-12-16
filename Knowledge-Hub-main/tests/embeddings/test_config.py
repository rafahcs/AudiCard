import pytest
from pydantic import ValidationError

from knowledge_hub.modules.embeddings.config import HOSTS_PERMITIDOS, EmbeddingSettings


@pytest.fixture(autouse=True)
def _limpar_env(monkeypatch):
    for nome in ("OLLAMA_BASE_URL", "EMBEDDING_MODEL", "EMBEDDING_DIMENSAO", "EMBEDDING_CONTEXTO", "OLLAMA_TIMEOUT"):
        monkeypatch.delenv(nome, raising=False)


def test_padroes():
    c = EmbeddingSettings()
    assert c.ollama_base_url == "http://host.docker.internal:11434"
    assert (c.embedding_model, c.embedding_dimensao, c.embedding_contexto, c.ollama_timeout) == ("bge-m3", 1024, 8192, 60)


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com",
        "http://10.0.0.5",
        "http://10.0.0.5:11434",
        "http://user:x@localhost",
        "http://:x@localhost",
        "http://localhost@example.com",
        "ftp://localhost",
        "http://localhost/api",
        "http://localhost/?x=1",
        "http://localhost#frag",
        "http://localhost?x=1",
        "localhost:11434",
        "",
        "http://localhost:abc",
        "http://localhost.evil.com",
    ],
)
def test_recusa_urls_nao_locais(url, monkeypatch):
    monkeypatch.setenv("OLLAMA_BASE_URL", url)
    with pytest.raises(ValidationError) as exc:
        EmbeddingSettings()
    # A URL configurada nunca aparece na mensagem de erro.
    if url:
        assert url not in str(exc.value)


@pytest.mark.parametrize("host", sorted(h for h in HOSTS_PERMITIDOS if h != "::1") + ["[::1]"])
def test_aceita_hosts_da_lista(host, monkeypatch):
    monkeypatch.setenv("OLLAMA_BASE_URL", f"http://{host}:11434")
    assert EmbeddingSettings().ollama_base_url == f"http://{host}:11434"


def test_aceita_https_e_barra_final(monkeypatch):
    monkeypatch.setenv("OLLAMA_BASE_URL", "https://localhost:11434/")
    assert EmbeddingSettings().ollama_base_url == "https://localhost:11434"


@pytest.mark.parametrize(
    "env",
    [
        {"EMBEDDING_MODEL": ""},
        {"EMBEDDING_MODEL": "a b"},
        {"EMBEDDING_MODEL": "x" * 101},
        {"EMBEDDING_MODEL": "m/odel"},
        {"EMBEDDING_DIMENSAO": "0"},
        {"EMBEDDING_DIMENSAO": "4097"},
        {"EMBEDDING_CONTEXTO": "0"},
        {"OLLAMA_TIMEOUT": "0"},
        {"OLLAMA_TIMEOUT": "601"},
    ],
)
def test_recusa_valores_invalidos(env, monkeypatch):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    with pytest.raises(ValidationError):
        EmbeddingSettings()


def test_aceita_modelo_com_tag(monkeypatch):
    monkeypatch.setenv("EMBEDDING_MODEL", "bge-m3:latest")
    assert EmbeddingSettings().embedding_model == "bge-m3:latest"
