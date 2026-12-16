FROM python:3.13-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN useradd --create-home --uid 1000 app

COPY pyproject.toml alembic.ini constraints.txt ./
COPY knowledge_hub ./knowledge_hub
COPY migrations ./migrations

RUN pip install -c constraints.txt . && chown -R app:app /app

# Imagem de testes: leva tests/, as dependencias de desenvolvimento e o codigo da interface
# e o Streamlit (grupo dev, versoes de constraints.txt iguais as da imagem ui), para os testes das telas.
FROM base AS dev

COPY --chown=app:app tests ./tests
COPY --chown=app:app knowledge_hub_ui ./knowledge_hub_ui
RUN pip install -c constraints.txt ".[dev]"

USER app

EXPOSE 8000

CMD ["sh", "-c", "alembic upgrade head && uvicorn knowledge_hub.main:create_app --factory --host 0.0.0.0 --port 8000"]

# Imagem de producao (estagio final e padrao): so o necessario para rodar.
FROM base AS runtime

USER app

EXPOSE 8000

CMD ["sh", "-c", "alembic upgrade head && uvicorn knowledge_hub.main:create_app --factory --host 0.0.0.0 --port 8000"]
