Estado em 2026-12-15. As fases 0 a 10 estão implementadas e aceitas pelo Opus: 1207 testes passando, nenhum pulado. A Fase 11 (revisão de segurança e documentação) não será desenvolvida, por decisão sua em 2026-12-15. O que falta é a sua conferência na tela. Os dois repositórios estão no GitHub, sem nada pendente de envio.

| Fase | Situação |
|---|---|
| 0. Fundação | Concluída |
| 1a. Cadastro, login e usuário atual | Concluída |
| 1b. Tokens de API, administração e troca de senha | Concluída |
| 2. Relatos | API aceita; tela aguarda sua conferência |
| 3. Coleções | API aceita; telas aguardam sua conferência |
| 4. Migração dos JSON | Concluída; a execução real foi feita no banco antigo (ver "Ambiente") |
| 5. Taxonomia | API aceita; telas aguardam sua conferência |
| 6. Embeddings e worker | Concluída |
| 7. Busca | API aceita; campo "Buscar" aguarda sua conferência |
| 8. Sugestões | API aceita; página "Sugestões" e seção "Relacionados" aguardam sua conferência |
| 9. Integração com o Audio-Transcriber | Aceita; sua conta já está conectada (falta enviar um relato) |
| 10. Interface completa no Streamlit | 10.1 a 10.4 aceitas; falta o roteiro da seção 9 da especificação |
| 11. Revisão de segurança e documentação | Fora do escopo, por decisão sua |

## Estrutura das pastas

```
Downloads\Knowledge-hub-prod\
├── Knowledge-Hub\            repositório rafahcs/Knowledge-Hub (Docker)
└── Audio-Transcriber-main\   repositório rafahcs/Audio-Transcriber (local, .venv)
```

- A cópia do Audio-Transcriber que estava dentro deste repositório saiu dele (commit `5ae4b58`).
- O Audio-Transcriber ganhou repositório próprio. Os `__pycache__` e o `data/app.log` foram tirados do versionamento (commit `342ef20`).
- Os JSON originais ficam em `Knowledge-hub-prod\Audio-Transcriber-main\data\reports`, configurados em `AUDIO_TRANSCRIBER_REPORTS` no `.env`. A regra 10 do `CLAUDE.md` já cita esse caminho.

## Ambiente (restaurado em 2026-12-15)

- **Novo `.env`**, com senhas do MySQL e segredo do JWT gerados aleatoriamente. Ele fica fora do git. **Não apague esse arquivo:** o banco foi criado com essas senhas.
- **O banco começou vazio.** Os relatos migrados (Ana, Bruno e Carla) e as contas dos roteiros ficaram na instalação antiga. Hoje há só o seu admin.
- **A pasta `data\reports` do Audio-Transcriber está vazia.** Os 24 JSON fictícios não estão aqui, então a migração da fase 4 não tem o que importar.
- **Ollama 0.40.22 no host**, com `bge-m3` (Knowledge-Hub) e `llama3.2` (Audio-Transcriber). A API alcança o Ollama de dentro do Docker.
- **O Audio-Transcriber está conectado:**
  - o token "Audio-Transcriber" pertence à conta Rafael e está gravado no `.env` dele;
  - testado com `GET /api/v1/usuarios/me`, que respondeu 200.

## Como subir

1. Abra o Docker Desktop e o Ollama.
2. Na pasta `Knowledge-Hub`, rode `docker compose up -d`. A interface fica em http://127.0.0.1:8511 e a API em http://127.0.0.1:8010/docs.
3. Na pasta `Audio-Transcriber-main`, rode `.\scripts\run_dev.ps1`. A interface fica em http://localhost:8501 e a API em http://localhost:8000/docs.
4. Para desligar o Knowledge-Hub, use `docker compose down`. **Nunca use o `-v`, que apaga o banco.** O Audio-Transcriber desliga fechando as duas janelas dele.

## Conferências na tela

O roteiro da seção 9 de `docs/specs/fase-10-streamlit.md` fecha também as conferências visuais das fases 2 a 9. Como o banco está vazio:

- crie uma segunda conta, para testar visibilidade, coleções coletivas e sugestões;
- sugestões só aparecem entre relatos de contas diferentes que sejam públicos ou estejam numa coleção compartilhada;
- para testar a fase 9, transcreva ou digite um relato no Audio-Transcriber, revise e envie. Ele deve aparecer no Knowledge-Hub com "Enviado pelo Audio-Transcriber".

## Pendências conhecidas

Nenhuma delas bloqueia o uso. Eram itens previstos para a Fase 11.

- A API não registra os eventos da aplicação em nível INFO; só aparecem os do Uvicorn.
- O worker registra um `ProgrammingError` na primeira subida, porque lê a fila antes de a API criar as tabelas. Depois disso funciona normalmente.
- O `docker compose run` recria o contêiner `db`.
- A imagem `runtime` leva `build/` e `egg-info`. Não há lint nem verificação de tipos configurados.
- Há avisos de depreciação nos testes: o `httpx` no `TestClient` e o `path_separator` no `alembic.ini`.
- O MySQL 8.0 está sem suporte desde abril de 2026. O código é compatível com o 8.4 LTS; para atualizar, basta trocar a imagem.
- A API não tem limitador de tentativas de login (risco aceito). Ela não deve ser exposta fora de `127.0.0.1`.
- O Audio-Transcriber precisa de FFmpeg para MP3, M4A e OGG. Gravar pelo navegador e enviar WAV funcionam sem ele.
