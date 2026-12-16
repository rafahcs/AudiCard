# Knowledge Hub

Plataforma colaborativa de gestão e recuperação de conhecimento: relatos estruturados, coleções pessoais e coletivas, taxonomia de conceitos, busca semântica e sugestão de relacionamentos entre relatos de autores diferentes.

## Papéis

- **Opus**: arquiteto, orquestrador e revisor. Define tarefas, contratos e critérios de aceitação; revisa e executa os testes antes de aceitar.
- **Sonnet**: implementa uma tarefa por vez, exatamente no escopo recebido. Não altera contratos, stack, estrutura de pastas nem dependências sem aprovação do Opus. Relata cada arquivo criado ou modificado e a saída real dos testes.

## Stack (fixa)

Python 3.13 (nos containers) · FastAPI · SQLAlchemy 2 síncrono + PyMySQL · Alembic · Pydantic v2 / pydantic-settings · MySQL 8.0 (InnoDB, `utf8mb4`) · Ollama no host (`host.docker.internal`), embeddings `bge-m3` guardados como `BLOB` e similaridade calculada em Python (ADR 0003) · worker Python com fila em tabela MySQL (`FOR UPDATE SKIP LOCKED`) · Streamlit (só consome a API REST) · Pytest · Docker Compose.

Monólito modular: `knowledge_hub/core/` (config, db, segurança, política de acesso) e `knowledge_hub/modules/<modulo>/` com `models`, `schemas`, `service`, `router`. Um módulo não acessa tabelas de outro, só seus serviços.

## Regras de domínio

1. Cada relato tem um autor, definido pela autenticação no backend; nunca por campo enviado pelo cliente.
2. Um relato pode estar em várias coleções sem ser duplicado (N:N).
3. Coleções são pessoais ou coletivas (com membros).
4. Relacionamentos entre relatos são independentes das coleções.
5. Taxonomia: conceitos com termos (preferido e sinônimos), associados a vários relatos.
6. A IA sugere relacionamentos; usuários confirmam ou rejeitam. Similaridade vetorial nunca é relacionamento confirmado (tabelas separadas).
7. Visibilidade (ADR 0002): `privado` (só o autor), `colecao` (autor + membros das coleções coletivas que contêm o relato), `publico` (todo usuário autenticado). Relatos migrados entram como `privado`.
8. Uma sugestão pode ser confirmada por qualquer um dos dois autores, desde que enxergue os dois relatos.
9. O Audio-Transcriber integra-se via API REST com token de API; o autor vem do token.
10. Os JSON originais (`Downloads/AudiCard-prod/AudiCard/Audio-Transcriber-main/data/reports/*.json`, configurados em `AUDIO_TRANSCRIBER_REPORTS`) são só lidos; nunca alterados nem removidos.

## Segurança

- Permissões ficam no backend, numa política de acesso central; a filtragem de visibilidade acontece dentro da consulta SQL, não depois. Na busca vetorial e nas sugestões, o SQL seleciona só relatos autorizados e só então a similaridade é calculada; nenhum vetor não autorizado é carregado.
- Senhas com Argon2; tokens de API armazenados como hash. Nada em texto puro.
- Nenhuma credencial no código: tudo por variável de ambiente; `.env` fora do git.
- Nenhum dado de relato vai a serviço externo: IA somente via Ollama local.
- Respostas de erro não expõem exceções, URLs de conexão ou credenciais.

## Portas

API `127.0.0.1:8010` (a 8000 é do Audio-Transcriber) · MySQL `127.0.0.1:3307` · UI `127.0.0.1:8511` (a 8501 é do Audio-Transcriber).

## Comandos

```
docker compose up -d --build
docker compose run --rm api pytest -q
```

## Documentação

- `docs/PLANO.md`: fases, dependências e critérios de aceitação.
- `docs/adr/`: decisões técnicas.
