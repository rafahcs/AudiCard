FROM python:3.13-slim

# BROWSER_SERVER_ADDRESS evita que o Streamlit consulte o IP externo em checkip.amazonaws.com.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false \
    STREAMLIT_SERVER_HEADLESS=true \
    STREAMLIT_CLIENT_SHOW_ERROR_DETAILS=none \
    STREAMLIT_SERVER_FILE_WATCHER_TYPE=none \
    STREAMLIT_SERVER_RUN_ON_SAVE=false \
    STREAMLIT_GLOBAL_DEVELOPMENT_MODE=false \
    STREAMLIT_BROWSER_SERVER_ADDRESS=localhost

WORKDIR /app

RUN useradd --create-home --uid 1000 app

COPY knowledge_hub_ui/requirements.txt /tmp/requirements.txt
COPY docker/ui/constraints.txt /tmp/constraints.txt
RUN pip install --no-compile -c /tmp/constraints.txt -r /tmp/requirements.txt
COPY knowledge_hub_ui ./knowledge_hub_ui

USER app

EXPOSE 8501

CMD ["streamlit", "run", "knowledge_hub_ui/app.py", "--server.address=0.0.0.0", "--server.port=8501"]
