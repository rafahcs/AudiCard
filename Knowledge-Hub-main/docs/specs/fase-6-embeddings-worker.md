# Especificação da Fase 6: Embeddings e worker

Status: **aprovada em 2026-12-10 com E1 a E5 conforme a recomendação (seção 11)** · Autor: Opus · Implementação: Sonnet
Base: CLAUDE.md (Stack; Segurança: "nenhum dado de relato vai a serviço externo: IA somente via Ollama local"), ADR 0001 (Ollama no host, `bge-m3`), ADR 0003 (vetor em `BLOB`, fila com `FOR UPDATE SKIP LOCKED`), fase 0.2 (worker, heartbeat, SIGTERM), `docs/specs/fase-2-relatos.md` e `fase-4-migracao-json.md` (pontos onde o texto do relato muda), `docs/PLANO.md` (fase 6: "Job idempotente, com nova tentativa; nada sai do ambiente local").

O texto segue as decisões da seção 11 (E1, E2...).

## 1. Objetivo e fora do escopo

### Entrega
- **Fila de jobs** em tabela MySQL, genérica (serve às fases seguintes), consumida pelo worker com `FOR UPDATE SKIP LOCKED`.
- **Embedding de cada relato** (título + conteúdo) com `bge-m3` pelo Ollama do host, guardado como `BLOB` float32 normalizado.
- **Enfileiramento automático** sempre que o texto de um relato nasce ou muda (manual, integração ou migração), na mesma transação da mudança (E1).
- **Idempotência:** reprocessar o mesmo texto com o mesmo modelo não chama o Ollama de novo.
- **Novas tentativas** com espera crescente; Ollama fora do ar não queima tentativas.
- **Reindexação e situação** por comando de linha (E4).
- **Nada sai do ambiente local:** o endereço do Ollama só aceita hosts locais, e o proxy do sistema é ignorado.

### Fora do escopo
- **Busca** (textual, semântica ou híbrida): fase 7. Nenhuma rota lê vetores nesta fase.
- **Sugestões de relacionamento:** fase 8.
- **Divisão de relatos longos em trechos** (chunking): ver E3 e o risco 3.
- Telas: nada muda no Streamlit.
- Vários workers em paralelo: o desenho tolera, mas o Compose sobe um (seção 6.5).

## 2. Pré-requisitos (ambiente do usuário)

- **Modelo:** hoje o Ollama do host só tem `llama3.2`. É preciso rodar no host `ollama pull bge-m3` (cerca de 1,2 GB).
  - Se o firewall corporativo bloquear o download, isso cabe ao usuário ou à TI; a implementação e os testes automáticos não dependem do modelo (seção 9).
- **Rede:** verificado em 2026-12-10 que um container do projeto alcança `http://host.docker.internal:11434/api/tags` (200) sem proxy.

## 3. Princípios

1. **O vetor é dado do relato.** Um embedding de relato privado é tão privado quanto o texto: nunca sai em resposta da API, nem em log; a fase 7 só o carrega depois do filtro de visibilidade no SQL.
2. **Texto de relato nunca vai para log nem para a fila.** A fila guarda só o tipo e o id; o worker lê o texto na hora de processar. Erros guardam só a classe do erro e um código curto.
3. **O worker é um processo do sistema, não um usuário.** Ele lê o texto de qualquer relato por uma função própria do serviço de relatos, que nenhuma rota usa (seção 7).
4. **A fila é infraestrutura (`core`)**, os tratadores são dos módulos. `core` não importa módulos: os tratadores são registrados na inicialização (`bootstrap`), como a condição de compartilhamento da fase 3.

## 4. Modelo de dados

Convenções das fases anteriores: InnoDB, `utf8mb4_0900_ai_ci`, `UTCDateTime`, nomes pela `NAMING_CONVENTION`.

### 4.1 `jobs` (dona: `knowledge_hub/core/fila.py`)
| Coluna | Tipo | Nulo | Observação |
|---|---|---|---|
| `id` | `BIGINT UNSIGNED AUTO_INCREMENT` | não | PK |
| `tipo` | `VARCHAR(40)` | não | ex.: `relato_texto_alterado` |
| `alvo_id` | `BIGINT UNSIGNED` | não | id do objeto (sem FK: a fila é genérica; o tratador lida com alvo inexistente) |
| `parametros` | `JSON` | sim | só opções técnicas (ex.: `{"forcar": true}`); nunca texto de relato |
| `estado` | `VARCHAR(12)` | não | `CHECK IN ('pendente','executando','concluido','falhou')` |
| `resultado` | `VARCHAR(20)` | sim | ao concluir: `indexado`, `sem_mudanca`, `alvo_inexistente`, `substituido` |
| `tentativas` | `SMALLINT UNSIGNED` | não | padrão 0 |
| `disponivel_em` | `DATETIME(6)` | não | o job só é pego a partir deste instante |
| `iniciado_em` | `DATETIME(6)` | sim | preenchido ao pegar; serve à recuperação (seção 6.4) |
| `ultimo_erro` | `VARCHAR(200)` | sim | só classe do erro e código (`OllamaRespostaInvalida: dimensao`); nunca mensagem livre |
| `criado_em`, `atualizado_em` | `DATETIME(6)` | não | |
| `pendente_unico` | `TINYINT` gerada `STORED`: `IF(estado = 'pendente', 1, NULL)` | sim | com `UNIQUE (tipo, alvo_id, pendente_unico)` (`uq_jobs_tipo`): **no máximo um job pendente por alvo**. Mesma técnica do `preferido_unico` da fase 5 |

- Índice `ix_jobs_estado_disponivel_em` em `(estado, disponivel_em, id)` para a busca do próximo job.
- **Enfileirar** (`fila.enfileirar(db, tipo, alvo_id, parametros=None)`): `INSERT ... ON DUPLICATE KEY UPDATE disponivel_em = LEAST(disponivel_em, <agora>)` e, se `parametros` vier com `forcar`, também o grava. Editar um relato dez vezes seguidas gera um job pendente, não dez. Só faz `flush`; quem chama faz o commit.
- **Limpeza:** o worker apaga, no máximo uma vez por hora e em lotes de 500, jobs `concluido` com mais de 7 dias. Jobs `falhou` ficam até `reprocessar-falhas` ou limpeza manual.

### 4.2 `relato_embeddings` (dona: módulo novo `embeddings`)
| Coluna | Tipo | Nulo | Observação |
|---|---|---|---|
| `relato_id` | `BIGINT UNSIGNED` | não | PK; FK → `relatos.id`, `ON DELETE CASCADE` (excluir o relato apaga o vetor) |
| `modelo` | `VARCHAR(100)` | não | ex.: `bge-m3`; índice `ix_relato_embeddings_modelo` |
| `dimensao` | `SMALLINT UNSIGNED` | não | 1024 |
| `vetor` | `BLOB` | não | float32 little-endian, **normalizado (norma 1)**; `CHECK (LENGTH(vetor) = dimensao * 4)` |
| `texto_hash` | `CHAR(64)` `ascii_bin` | não | SHA-256 de `modelo + "\0" + texto indexado` (seção 5.1) |
| `tokens` | `INT UNSIGNED` | sim | `prompt_eval_count` devolvido pelo Ollama, quando houver |
| `truncado` | `TINYINT(1)` | não | 1 se o texto passou do contexto do modelo (E3) |
| `gerado_em` | `DATETIME(6)` | não | |

- Uma linha por relato: o modelo é um só (risco 2 do PLANO). Trocar de modelo = reindexar tudo; a fase 7 usa só linhas cujo `modelo` é o configurado.
- Com a norma 1, a similaridade de cosseno da fase 7 é o produto escalar.

### 4.3 Migração
`0007_fila_embeddings` se esta fase vier antes da 1b; senão, o número seguinte livre (a 1b já não fixa número). Ciclo `downgrade base` / `upgrade head` testado. A migração **não** cria jobs para os relatos existentes: isso é feito com `reindexar` (seção 8), na aceitação.

## 5. Embedding de relato

### 5.1 Texto indexado (E2)
- `texto = titulo + "\n\n" + conteudo`, como estão no banco (sem metadados, sem conceitos, sem nome do autor).
- O hash é calculado sobre esse texto exato; mudar só a visibilidade, a autoria (`transferir_do_legado`) ou os metadados não muda o hash e não gera job.

### 5.2 Cliente Ollama (`modules/embeddings/ollama.py`)
- `POST {OLLAMA_BASE_URL}/api/embed` com `{"model": EMBEDDING_MODEL, "input": texto, "truncate": true}`.
- Só biblioteca padrão (`urllib.request`), com `ProxyHandler({})`: **variáveis `HTTP_PROXY`/`HTTPS_PROXY` são ignoradas**, para o texto nunca passar pelo proxy corporativo. Sem redirecionamentos (um 3xx é erro).
- Validação da resposta, em ordem:
  1. JSON com `embeddings` contendo exatamente 1 vetor;
  2. comprimento igual a `EMBEDDING_DIMENSAO`;
  3. todos os valores finitos e norma maior que zero.
  O vetor é normalizado na aplicação (norma 1) e convertido com `array('f')`/`struct` em little-endian. Nenhuma dependência nova.
- `truncado = 1` quando `prompt_eval_count` ≥ `EMBEDDING_CONTEXTO` (padrão 8192, o contexto do `bge-m3`).
- Interface `GeradorEmbeddings` (um método `gerar(texto) -> Resultado`), para os testes usarem um gerador falso.

### 5.3 Classificação de erros
| Situação | Classe | Efeito |
|---|---|---|
| Conexão recusada, DNS, tempo esgotado, HTTP 5xx | `OllamaIndisponivel` | **não conta tentativa**: o job volta a `pendente` com `disponivel_em = agora + pausa`; o worker entra em pausa global (seção 6.3) |
| HTTP 404 com modelo não encontrado | `ModeloAusente` | igual a indisponível; log de aviso uma vez: "modelo bge-m3 ausente no Ollama; rode `ollama pull bge-m3`" |
| Resposta inválida (JSON, quantidade, dimensão, NaN, norma zero), HTTP 4xx restante, 3xx | `OllamaRespostaInvalida: <código>` | **conta tentativa** (seção 6.3) |

### 5.4 Configuração (`modules/embeddings/config.py`, `EmbeddingSettings`)
| Variável | Padrão | Validação |
|---|---|---|
| `OLLAMA_BASE_URL` | `http://host.docker.internal:11434` | esquema `http` ou `https`; host em `{host.docker.internal, localhost, 127.0.0.1, ::1, ollama}`; sem usuário/senha, sem caminho, consulta ou fragmento. Qualquer outro → configuração inválida, worker sai com código 2 |
| `EMBEDDING_MODEL` | `bge-m3` | 1..100 caracteres `[A-Za-z0-9._:-]` |
| `EMBEDDING_DIMENSAO` | `1024` | 1..4096 |
| `EMBEDDING_CONTEXTO` | `8192` | ≥ 1 |
| `OLLAMA_TIMEOUT` | `60` (s) | 1..600 |

A lista fechada de hosts é a garantia de "nada sai do ambiente local": mesmo um `.env` errado não aponta o worker para fora. Mudar a lista exige mudar o código (e revisão).

## 6. Worker

### 6.1 Laço
A cada volta (`WORKER_POLL_INTERVAL`, padrão 5 s):
1. testa o banco (já existe);
2. se não estiver em pausa global, pega **um** job (seção 6.2) e o processa; enquanto houver jobs disponíveis, segue sem esperar o intervalo, tocando o heartbeat entre um job e outro;
3. recuperação de jobs presos (seção 6.4) e limpeza (seção 4.1), no máximo uma vez por minuto e por hora, respectivamente;
4. toca o heartbeat e espera o intervalo (interrompível pelo SIGTERM, como hoje).

O SIGTERM é verificado entre jobs. Um job em andamento termina (no máximo `OLLAMA_TIMEOUT`) antes de o worker sair; se o Docker matar antes, a recuperação devolve o job (seção 6.4).

### 6.2 Pegar e processar um job
1. **Transação curta:** `SELECT ... FROM jobs WHERE estado = 'pendente' AND disponivel_em <= agora ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED`; marca `executando`, `iniciado_em = agora`; commit.
2. **Fora de transação:** o tratador do tipo lê o texto (seção 7), calcula o hash e, se o embedding gravado já tem o mesmo `modelo` e `texto_hash` e o job não tem `forcar`, termina como `sem_mudanca` **sem chamar o Ollama** (idempotência). Senão, chama o Ollama. Nenhuma transação fica aberta durante a chamada.
3. **Transação de gravação:** relê o texto do relato e recalcula o hash. Se o relato sumiu → `alvo_inexistente`; se o hash mudou (o texto mudou durante a chamada) → descarta o vetor e conclui como `substituido` (o job novo, já enfileirado pela edição, cuidará do texto novo). Senão, `INSERT ... ON DUPLICATE KEY UPDATE` em `relato_embeddings` e job `concluido`/`indexado`, no mesmo commit.

Assim, um vetor gravado corresponde sempre ao texto atual no momento da gravação, mesmo com dois workers.

### 6.3 Falhas e novas tentativas
- **Erro que conta tentativa** (`OllamaRespostaInvalida`, exceção inesperada do tratador): `tentativas += 1`; se `tentativas < 5`, volta a `pendente` com `disponivel_em = agora + [1 min, 5 min, 30 min, 2 h][tentativas - 1]`; na 5ª, `falhou` (E5).
- **Ollama indisponível ou modelo ausente:** sem contar tentativa; o job volta a `pendente` e o worker para de pegar jobs por uma pausa global que dobra a cada falha seguida (5 s, 10 s... até 300 s) e zera no primeiro sucesso. Log de aviso na primeira falha e de informação na volta, como o aviso do banco hoje.
- **Devolver para `pendente` quando já existe outro pendente do mesmo alvo** (o relato foi editado nesse meio-tempo): o índice único recusaria. Nesse caso o job atual termina `concluido`/`substituido`.
- `ultimo_erro` recebe só a classe e o código.

### 6.4 Jobs presos
Job em `executando` com `iniciado_em` mais velho que `WORKER_JOB_LEASE` (padrão 600 s, maior que `OLLAMA_TIMEOUT`) volta a `pendente` contando uma tentativa (ou vira `substituido`, pela regra acima). Cobre worker morto no meio do job.

### 6.5 Configuração e Compose
- `WorkerSettings` ganha `job_lease` (padrão 600). O validador passa a exigir `heartbeat_max_age > 2 * poll_interval + OLLAMA_TIMEOUT`; por isso o padrão de `WORKER_HEARTBEAT_MAX_AGE` sobe de 40 para **90** (código, `docker-compose.yml` e `.env.example`).
- Serviço `worker` no Compose: recebe `OLLAMA_BASE_URL`, `EMBEDDING_MODEL`, `OLLAMA_TIMEOUT`, `WORKER_JOB_LEASE`; `extra_hosts: ["host.docker.internal:host-gateway"]` (o Docker Desktop já resolve; a linha deixa explícito e vale no Linux). Uma réplica.
- O worker registra os tratadores com `bootstrap.registrar_tratadores()` antes do laço. Job de tipo sem tratador → `falhou` com `TipoDesconhecido`, sem tentar de novo.
- Log de início: `worker iniciado (intervalo=5s, modelo=bge-m3)`; nunca a URL com credenciais (não há) nem texto.
- O healthcheck continua medindo só o laço: Ollama fora do ar **não** deixa o worker `unhealthy`.

## 7. Fronteiras entre módulos

- **`core/fila.py`**: modelo `Job`, `enfileirar`, `registrar_tratador(tipo, fn)`, `pegar_proximo`, `concluir`, `falhar`, `devolver`, recuperação e limpeza. Não importa módulos.
- **Módulo novo `knowledge_hub/modules/embeddings/`**: `models.py` (`RelatoEmbedding`), `config.py`, `ollama.py`, `service.py` (tratador e reindexação), `cli.py`. Escreve só `relato_embeddings`. Sem `router` nesta fase.
- **Relatos** (mudanças pequenas e aditivas):
  - `criar`, `criar_importado`, `atualizar_importado` e `alterar` chamam `fila.enfileirar(db, "relato_texto_alterado", relato.id)` depois do `flush`, na mesma transação (E1). `alterar` só enfileira se `titulo` ou `conteudo` mudaram de valor. `transferir_do_legado` não enfileira.
  - Nova função **de sistema** `texto_para_indexacao(db, relato_id) -> tuple[str, str] | None` (título e conteúdo, sem filtro de visibilidade) e `ids_para_indexacao(db, apos_id, limite) -> list[int]` (paginação por id). Docstring: "uso exclusivo do worker e de comandos; nunca em rota". Um teste garante que nenhum `router.py` as importa.
  - O módulo de relatos conhece só o **nome do evento** (`relato_texto_alterado`), não o módulo `embeddings`. A fase 8 poderá registrar outro tratador para outro evento sem mudar relatos.
- **Bootstrap:** `registrar_tratadores()` liga `relato_texto_alterado` → `embeddings.service.tratar_relato_texto_alterado`. Chamado só pelo worker; a API e o comando de migração apenas enfileiram.
- Transações: serviços fazem `flush`; rota, comando ou worker fazem `commit` (C1). A exceção controlada é o worker, que abre as três transações curtas da seção 6.2.

## 8. Comando de linha (E4)

`docker compose exec worker python -m knowledge_hub.modules.embeddings.cli <comando>` (a imagem `runtime` já tem o pacote). Códigos de saída: 0 sucesso, 1 erro de execução, 2 configuração inválida.

| Comando | Faz |
|---|---|
| `situacao` | Conta: relatos; com embedding do modelo atual; com embedding de outro modelo; sem embedding; truncados; jobs por estado; até 10 falhas recentes (id do job, id do relato, `ultimo_erro`). **Só números e ids**, nunca título ou texto |
| `reindexar [--todos] [--forcar] [--dry-run]` | Sem opção: enfileira relatos sem embedding ou com outro modelo. `--todos`: todos os relatos (os sem mudança terminam `sem_mudanca` sem chamar o Ollama). `--forcar`: com `--todos`, recalcula mesmo com hash igual (ex.: o modelo foi atualizado com `ollama pull`). `--dry-run`: só diz quantos enfileiraria. Lotes de 500 ids, um commit por lote |
| `reprocessar-falhas` | Jobs `falhou` voltam a `pendente` com `tentativas = 0` |

Sem rota de API nesta fase: contagens de relatos incluem os privados de todos os usuários e, pela fase 5, nenhuma contagem é exposta pela API.

## 9. Subtarefas

Cada uma com testes e a suíte inteira verde (hoje 460), **sem depender do Ollama real nem do modelo** (gerador falso e servidor HTTP falso local em thread). Nenhuma dependência nova.

### 6.1 Fila (`core/fila.py`, modelo, migração)
- **Arquivos:** `core/fila.py`, a migração (só `jobs`), `migrations/env.py`, testes.
- **Testes:**
  - esquema igual a `Base.metadata`, inclusive a coluna gerada (ou comparação à parte, justificada, como na fase 5);
  - ciclo `downgrade base` / `upgrade head`;
  - enfileirar duas vezes o mesmo alvo → um pendente; `disponivel_em` fica o menor;
  - com um job `executando` do alvo, enfileirar cria um novo pendente;
  - **`SKIP LOCKED`:** duas sessões pegam jobs diferentes, nunca o mesmo;
  - novas tentativas com os intervalos de 6.3 e `falhou` na 5ª;
  - devolver com outro pendente existente → `substituido`;
  - recuperação de job preso; limpeza de concluídos antigos (e não dos recentes nem dos `falhou`);
  - tipo sem tratador → `falhou`/`TipoDesconhecido`.

### 6.2 Embeddings (modelo, cliente, tratador)
- **Arquivos:** `modules/embeddings/{__init__,models,config,ollama,service}.py`, migração (`relato_embeddings`, a mesma de 6.1 ou a seguinte), testes.
- **Testes:**
  - `CHECK` do tamanho do `BLOB`; excluir relato apaga o embedding;
  - configuração: recusa `http://example.com`, `http://10.0.0.5`, `http://user:x@localhost`, `ftp://localhost`, caminho na URL; aceita os hosts da lista;
  - cliente contra servidor HTTP falso: corpo enviado (`model`, `input`, `truncate`); `HTTP_PROXY` apontando para um endereço inválido no ambiente **não** é usado; 3xx é erro; classificação da tabela 5.3 (conexão recusada, 500, 404 de modelo, dimensão errada, NaN, dois vetores);
  - vetor gravado tem norma 1 (tolerância 1e-5) e 4096 bytes; ida e volta `bytes → floats` igual;
  - tratador: indexa; segundo processamento com o mesmo texto → `sem_mudanca` **sem chamar o gerador**; `forcar` chama; relato excluído → `alvo_inexistente`; texto alterado durante a chamada → `substituido` e nada gravado; `truncado` pelo `prompt_eval_count`;
  - nenhum texto de relato em `jobs` nem nos logs capturados (`caplog`) durante sucesso e falha.

### 6.3 Gatilhos em relatos
- **Arquivos:** `modules/relatos/service.py`, testes.
- **Testes:**
  - criar (manual), `criar_importado` e `atualizar_importado` enfileiram;
  - `alterar` de título ou conteúdo enfileira; de visibilidade ou metadados, ou com o mesmo texto, não;
  - `transferir_do_legado` não enfileira;
  - rollback da rota desfaz o job (mesma transação);
  - nenhum `router.py` importa `texto_para_indexacao` nem `ids_para_indexacao`;
  - as suítes de relatos, coleções, migração e taxonomia continuam passando.

### 6.4 Worker e comando
- **Arquivos:** `worker/runner.py`, `worker/config.py`, `knowledge_hub/bootstrap.py`, `modules/embeddings/cli.py`, `docker-compose.yml`, `.env.example`, testes.
- **Testes:**
  - laço com gerador falso processa vários jobs seguidos e toca o heartbeat entre eles;
  - Ollama indisponível: job volta sem contar tentativa, pausa global dobra e zera no sucesso, avisos sem repetição;
  - SIGTERM entre jobs encerra com código 0 (o teste atual continua);
  - validador `heartbeat_max_age > 2 * poll_interval + OLLAMA_TIMEOUT`;
  - configuração inválida (URL externa) → código 2, sem a URL no log;
  - `situacao` sem título ou texto na saída; `reindexar` sem opção, `--todos`, `--forcar`, `--dry-run` (nada gravado); `reprocessar-falhas`.

### Aceitação da fase (Opus)
- Suíte completa verde, sem skips; quatro serviços saudáveis; migração aplicada no banco principal sem perder dados.
- Com o `bge-m3` instalado pelo usuário:
  1. `docker compose up -d --build worker`; `reindexar --dry-run` mostra todos os relatos existentes; `reindexar`; `situacao` chega a todos indexados com o modelo atual;
  2. no banco, `LENGTH(vetor) = 4096` e `dimensao = 1024` em todas as linhas;
  3. `reindexar --todos` → todos `sem_mudanca`, sem chamadas ao Ollama (log do worker);
  4. editar o conteúdo de um relato pela API → um job novo e `texto_hash` diferente; editar só a visibilidade → nenhum job;
  5. parar o Ollama no host, criar um relato: o job fica `pendente` com `tentativas = 0` e o worker continua `healthy`; religar o Ollama → o job é processado;
  6. `OLLAMA_BASE_URL=http://example.com` → o worker não sobe (código 2), e a mensagem não mostra a URL;
  7. nenhuma rota da API tem `vetor` ou `embedding` no OpenAPI.
- Sem o `bge-m3` (download bloqueado): a fase pode ser aceita pela suíte e pelos itens 5 e 6; os itens 1 a 4 ficam pendentes até o modelo estar disponível.

## 10. Riscos

1. **Vazamento pelo vetor:** um embedding permite inferir parte do conteúdo. Mitigação: o vetor nunca sai da API nem dos logs; a fase 7 carrega vetores só de relatos já autorizados pelo SQL (CLAUDE.md, Segurança).
2. **Troca silenciosa do modelo:** `ollama pull bge-m3` pode trazer pesos novos com o mesmo nome, e os vetores antigos ficam incomparáveis com os novos. Mitigação: `reindexar --todos --forcar` depois de atualizar o modelo (documentado no comando). Guardar o digest do modelo fica para depois.
3. **Relato longo (E3):** acima de ~8192 tokens o Ollama trunca e o fim do texto não entra no vetor. Os relatos atuais são curtos; `truncado` e `situacao` mostram quantos foram afetados. Dividir em trechos muda o modelo de dados e a busca, e fica para quando aparecer o caso.
4. **Ollama lento em CPU:** um relato por chamada, em série. Para centenas de relatos é suficiente; reindexar milhares leva tempo, mas não trava a API (o worker é assíncrono).
5. **Fila crescendo com o Ollama fora:** um pendente por relato, pelo índice único; o tamanho é limitado pelo número de relatos.
6. **Proxy corporativo:** o cliente ignora `HTTP_PROXY`; o texto vai direto ao Ollama do host. Testado (6.2).

## 11. Decisões

Adotada a opção em negrito em todas, decididas pelo usuário em 2026-12-10.

1. **E1, como o relato chega à fila:** **enfileirar na mesma transação que muda o texto** (nada se perde: se a mudança for gravada, o job também é; o relato só conhece o nome do evento) vs varredura periódica do worker comparando `atualizado_em` com `gerado_em` (relatos não muda nada, mas a varredura percorre todos os relatos a cada volta e atrasa a indexação).
2. **E2, o que entra no texto indexado:** **título + conteúdo** vs título + conteúdo + termos dos conceitos ligados (a busca acharia pelo vocabulário, mas cada mudança de conceito ou sinônimo reindexaria muitos relatos, e um sinônimo criado por outro usuário mudaria o vetor do seu relato).
3. **E3, relato maior que o contexto do modelo:** **truncar e marcar `truncado`** vs dividir em trechos com um vetor por trecho (mais fiel para textos longos; exige outra tabela e muda a fase 7).
4. **E4, reindexação e situação:** **só por comando de linha** vs também por rota de API para admin (precisaria de tela e expõe contagens pela API).
5. **E5, limite de tentativas:** **5 tentativas (1 min, 5 min, 30 min, 2 h) e depois `falhou`, com `reprocessar-falhas`** vs tentar para sempre com espera máxima de 2 h (nunca precisa de intervenção, mas um relato que sempre falha fica na fila indefinidamente).
