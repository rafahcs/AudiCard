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

Desde 2026-12-16 os dois projetos ficam no monorepo AudiCard:

```
Downloads\AudiCard-prod\AudiCard\
├── Knowledge-Hub-main\       Knowledge Hub (Docker, projeto Compose "audicard-kh")
└── Audio-Transcriber-main\   Audio-Transcriber (local, .venv)
```

- Os JSON originais ficam em `Audio-Transcriber-main\data\reports`, configurados em `AUDIO_TRANSCRIBER_REPORTS` no `.env`. A regra 10 do `CLAUDE.md` cita esse caminho. São cópias, com hash e data preservados, dos 25 arquivos de `Downloads\Audio-Transcriber\data\reports`.
- O `docker-compose.yml` fixa o nome do projeto (`audicard-kh`). Sem isso, outra pasta chamada `Knowledge-Hub-main` reaproveitava imagens antigas (ver `docs/DIAGNOSTICO-2026-12-16.md`). O volume do banco continua sendo `knowledge-hub-main_mysqldata`.

## Ambiente (restaurado em 2026-12-15)

- **Novo `.env`**, com senhas do MySQL e segredo do JWT gerados aleatoriamente. Ele fica fora do git. **Não apague esse arquivo:** o banco foi criado com essas senhas.
- **O banco começou vazio.** Os relatos migrados (Ana, Bruno e Carla) e as contas dos roteiros ficaram na instalação antiga. Hoje há só o seu admin.
- **Migração dos JSON executada em 2026-12-16, sem mapa de relatores.** Os 25 relatos (Ana 10, Bruno 9, Carla 5 e `adminr5s` 1) foram para o usuário legado como `privado`. Ninguém os vê até serem reatribuídos. O relato enviado pelo Audio-Transcriber no mesmo dia deu `ja_integrado`, sem duplicar. A reexecução deu 25 `sem_mudanca`, com os checksums iguais. O worker indexou os 26 relatos.
  - Reatribuídos no mesmo dia pelo mapa: `adminr5s` → r5s (1), Ana Souza → Ana (10), Bruno Lima → Bruno (9), Carla Mendes → Carla (5). Nenhum relato ficou no legado. Todos continuam `privado`: cada autor só vê os próprios relatos até publicá-los ou compartilhá-los.
  - Para reatribuir outros relatores: crie as contas, preencha `dados_migracao/mapa_relatores.json` (formato em `docs/exemplos/`) e rode `docker compose --profile ferramentas run --rm migracao importar --mapa /dados/mapa/mapa_relatores.json`. Depois de reatribuído, o relato não troca mais de dono.
- **O volume do banco é externo** (`knowledge-hub-main_mysqldata`): nem o `down -v` o apaga. Numa instalação nova, crie-o antes com `docker volume create knowledge-hub-main_mysqldata`.
- **Ollama 0.40.22 no host**, com `bge-m3` (Knowledge-Hub) e `llama3.2` (Audio-Transcriber). A API alcança o Ollama de dentro do Docker.
- **O Audio-Transcriber foi conectado de novo em 2026-12-16** e já enviou um relato. Ele usa `.venv` com Python 3.12; o 3.15 do sistema não serve. Para reconectar: `.\.venv\Scripts\python.exe scripts\conectar_knowledge_hub.py`.

## Como subir

1. Abra o Docker Desktop e o Ollama.
2. Na pasta `Knowledge-Hub-main`, rode `docker compose up -d --build` (o `--build` garante que as imagens tenham o código atual). A interface fica em http://127.0.0.1:8511 e a API em http://127.0.0.1:8010/docs.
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
