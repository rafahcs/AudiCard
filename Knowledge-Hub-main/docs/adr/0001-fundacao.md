# ADR 0001: Fundação técnica

Data: 2026-12-02 · Status: aceita; o banco de dados foi substituído pelo ADR 0003 (MySQL 8.0)

## Decisão

- Monólito modular em Python 3.13 (containers), FastAPI, SQLAlchemy 2 síncrono com psycopg 3, Alembic, Pydantic v2.
- PostgreSQL 17 com pgvector (imagem `pgvector/pgvector:pg17`).
- Processamento assíncrono por worker Python com fila em tabela Postgres (`FOR UPDATE SKIP LOCKED`), sem Redis.
- Ollama do host (já instalado), acessado dos containers por `host.docker.internal`; embeddings com `bge-m3` (multilíngue, 1024 dimensões).
- Interface Streamlit consumindo apenas a API REST.
- Testes com Pytest contra Postgres real, em banco cujo nome termina em `_test`.
- Portas publicadas só em `127.0.0.1`: API 8010 (a 8000 é do Audio-Transcriber), Postgres 5433.

## Motivo

Stack definida pelo projeto; SQLAlchemy síncrono reduz complexidade numa primeira versão; fila no Postgres evita um serviço extra; Ollama local garante que nenhum relato saia da máquina.

## Consequências

- Trocar o modelo de embedding exige migração da coluna vetorial e reindexação.
- Testes exigem o Docker em execução.
