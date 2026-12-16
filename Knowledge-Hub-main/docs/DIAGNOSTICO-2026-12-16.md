# Diagnóstico de 2026-12-16: funcionalidades sumidas na interface

## Resumo

**Não houve perda de código.** As duas pastas do AudiCard são idênticas às versões mais recentes dos repositórios. A única diferença é o fim de linha (CRLF/LF).

| Pasta do AudiCard | Comparada com | Resultado |
|---|---|---|
| `Knowledge-Hub-main/` | `Downloads/Aplicacao-Teste` (commit `e50db05`, o último) | Idêntica |
| `Audio-Transcriber-main/` | `Downloads/Audio-Transcriber` (commit `705a9d9`) | Idêntica |

**O que você vê na tela é uma versão antiga, rodando no Docker.** Os contêineres `ui` e `worker` foram criados com imagens de **2026-12-09**, a partir de outra pasta (`Downloads/Knowledge-Hub-main(1)/Knowledge-Hub-main`). Nessa data, o projeto estava na Fase 3. As duas imagens trazem o código copiado para dentro delas, então não enxergam o código atual.

## Evidências

### Interface (`knowledge-hub-main-ui-1`)

| | No contêiner (09/12) | No código atual |
|---|---|---|
| Seções do menu | Meus relatos, Explorar, Novo relato, Coleções | + Conceitos, Sugestões, Minha conta e Administração (só admin) |
| Arquivos | `app.py` (500 linhas), `client.py` (264), `config.py` | `app.py` (1042), `client.py` (572), `admin.py`, `conta.py`, `rotulos.py`, `texto.py` |

A captura de tela mostra exatamente as 4 seções da imagem antiga.

### Worker (`knowledge-hub-main-worker-1`)

- No contêiner só existem os módulos `colecoes`, `identidade`, `migracao` e `relatos`, e as migrações vão até a `0005`.
- O log mostra `nenhuma fila configurada`, ou seja, **o worker não processa nenhum job**. Por isso, hoje:
  - os relatos novos não recebem embedding (a busca semântica não os encontra; a híbrida cai para a busca por texto);
  - nenhuma sugestão de relacionamento é gerada.

### API (`knowledge-hub-main-api-1`)

- Está **atualizada**, porque o `docker-compose.yml` monta o código como volume. Os módulos `busca`, `embeddings`, `relacionamentos` e `taxonomia` estão presentes.
- O banco está na migração `0012` (a última), com 1 usuário e 0 relatos.
- A imagem dela também é de 09/12 e não tem o Streamlit. Os testes de tela (`tests/ui/`) falham dentro desse contêiner até a imagem ser reconstruída.

### Por que os contêineres vieram da outra pasta

As duas pastas se chamam `Knowledge-Hub-main`, então o Docker Compose usa o mesmo nome de projeto (`knowledge-hub-main`) para as duas. Elas compartilham:

- as imagens: o `docker compose up` sem `--build` reaproveitou as de 09/12;
- o volume do banco: `knowledge-hub-main_mysqldata`.

## Funcionalidades afetadas em execução

Todas têm o código presente. Elas só não estão no ar.

| Fase | Funcionalidade | Situação no ar |
|---|---|---|
| 5 | Página "Conceitos" e conceitos no relato | Ausente da UI |
| 7 | Campo "Buscar" em Explorar | Ausente da UI; sem embeddings, a semântica não funcionaria |
| 8 | Página "Sugestões" e "Relacionados" | Ausente da UI; o worker não gera sugestões |
| 6 | Indexação (embeddings) | Worker antigo, sem fila |
| 10.1–10.3 | Esqueci a senha, código de recuperação, Minha conta (senha e tokens de API), Administração | Ausente da UI |
| 10.2 | Texto seguro (markdown de terceiros exibido como texto) | **Ausente: a UI antiga tem a falha de markdown corrigida na 10.2** |
| 10.4 | Coleções no card do relato | Ausente da UI |

## Coerência com o plano (`Knowledge-Hub-main/docs/PLANO.md`)

O código segue o plano: as fases 0 a 10 estão implementadas e a 11 ficou fora do escopo, por decisão sua. O `PLANO.md` desta pasta é igual ao do repositório. Há só estes pontos de documentação e configuração desatualizados:

1. **Caminhos antigos.** O `CLAUDE.md` (regra 10) e o `docs/PROGRESSO.md` ("Estrutura das pastas") citam `Downloads/Knowledge-hub-prod/...`, que não existe mais. A estrutura atual é o monorepo `AudiCard/` com as duas pastas.
2. **`AUDIO_TRANSCRIBER_REPORTS` no `.env`** aponta para a raiz de `Audio-Transcriber-main`, não para `data/reports`. Essa pasta também não existe no AudiCard: os 24 JSON fictícios estão em `Downloads/Audio-Transcriber/data/reports`. Do jeito que está, a migração da fase 4 não encontra nada.
3. **`JWT_SECRET_KEY` aparece duas vezes** no `.env` do Knowledge Hub. Vale a segunda. Convém deixar só uma.
4. **O Audio-Transcriber do AudiCard não tem `.env`.** Sem `KNOWLEDGE_HUB_TOKEN`, a integração da fase 9 fica desligada quando você roda a partir desta pasta. O `.env` com o token está em `Downloads/Audio-Transcriber/.env`.
5. **Outra pilha antiga ainda está ligada.** O `aplicacao-teste-worker-1` está rodando sem o banco dele. É ruído, não afeta o AudiCard.

## Correção

Na pasta `AudiCard/Knowledge-Hub-main`:

```
docker compose up -d --build
```

O comando reconstrói `api`, `worker` e `ui` com o código atual. **Não use `-v`**: ele apaga o banco. Depois disso, o menu deve mostrar as 7 seções (8 para admin).

Para não repetir o problema, fixe um nome de projeto exclusivo. Há duas formas:

- colocar `name: audicard-kh` no topo do `docker-compose.yml`;
- colocar `COMPOSE_PROJECT_NAME=audicard-kh` no `.env`.

Atenção: um nome novo cria um **volume de banco novo e vazio**. Hoje ele tem só o seu admin, então a perda é pequena, mas faça isso de propósito.

Itens 2 e 4: copie o `.env` do Audio-Transcriber (com o token) e a pasta `data/reports` para `AudiCard/Audio-Transcriber-main/`, e ajuste `AUDIO_TRANSCRIBER_REPORTS` para `...\Audio-Transcriber-main\data\reports`.

## Resolução (2026-12-16)

- `docker compose up -d --build` executado: `api`, `worker` e `ui` com o código atual. Menu com 7 seções (+ Administração); worker com `modelo=bge-m3`.
- `docker-compose.yml`: projeto `name: audicard-kh` e volume com nome fixo `knowledge-hub-main_mysqldata`. O banco foi mantido: migração `0012`, mesma conta e mesma `JWT_SECRET_KEY`.
- `.env` do Knowledge Hub: removida a `JWT_SECRET_KEY` duplicada (ficou a que estava em uso); `AUDIO_TRANSCRIBER_REPORTS` agora aponta para `...\Audio-Transcriber-main\data\reports`.
- Audio-Transcriber: `.env` e os 25 JSON copiados de `Downloads/Audio-Transcriber`, com hash SHA-256 e data idênticos. O `importar --dry-run` encontra os 25 arquivos.
- `CLAUDE.md` (regra 10) e `docs/PROGRESSO.md` com os caminhos do AudiCard.
- **Pendente:** o token do Audio-Transcriber dá 401 no banco atual. Rode `python scripts/conectar_knowledge_hub.py` em `Audio-Transcriber-main` para gerar um token novo.
