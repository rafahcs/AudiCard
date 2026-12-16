# Especificação da Fase 8: Sugestões e relacionamentos entre relatos

Status: **aprovada em 2026-12-11 com G1 a G5 conforme a recomendação (seção 11)** · Autor: Opus · Implementação: Sonnet
Base: CLAUDE.md (regras 4, 6 e 8; Segurança: "nas sugestões, o SQL seleciona só relatos autorizados e só então a similaridade é calculada; nenhum vetor não autorizado é carregado"), ADR 0002 (item 3), ADR 0003 (cosseno em Python), `docs/specs/fase-2-relatos.md` (política de acesso, exclusão definitiva com cascata, `RelatoResumoOut`), `docs/specs/fase-3-colecoes.md` (condição de compartilhamento), `docs/specs/fase-6-embeddings-worker.md` (fila, vetores normalizados), `docs/specs/fase-7-busca.md` (`mais_proximos`, `subconsulta_visiveis`), `docs/PLANO.md` (fase 8: "Similaridade não cria relacionamento; rejeitada não volta").

O texto segue as decisões da seção 11 (G1, G2...).

## 1. Objetivo e fora do escopo

### Entrega
- **Sugestões:** o worker compara o vetor de cada relato com os de relatos de **outros autores** e guarda os pares mais parecidos como sugestão pendente.
- **Decisão humana:** qualquer um dos dois autores, desde que veja os dois relatos, confirma ou rejeita (regra 8, ADR 0002).
- **Relacionamentos confirmados** em tabela própria, separada das sugestões (regra 6). A similaridade fica só na tabela de sugestões.
- **Rejeitada não volta:** o par rejeitado nunca é sugerido de novo.
- Relacionamentos independentes das coleções (regra 4).
- Tela "Sugestões" e lista de relacionados no relato (G5).

### Fora do escopo
- Sugestão entre relatos do **mesmo autor**.
- **Criação manual** de relacionamento sem sugestão (G4).
- **Tipos** de relacionamento ("duplica", "complementa", "contradiz"): um tipo só (G2).
- Notificação (e-mail, aviso na tela inicial) de sugestão nova.
- Explicação da sugestão gerada por LLM.
- Sugestão automática de conceitos da taxonomia.

## 2. Medição com os relatos atuais (2026-12-11)

Cosseno entre os 27 relatos indexados, só pares de autores diferentes (257 pares), com o `bge-m3`:
- pares do **mesmo tema** escritos por relatores diferentes: **0,58 a 0,77** (ex.: "Não consigo entrar no sistema" × "problema para acessar a minha conta" = 0,765);
- pares de **temas diferentes** do mesmo domínio: a maioria abaixo de 0,60, mas alguns chegam a 0,66–0,69 (ex.: "sistema devagar" × "e-mails de notificação" = 0,66);
- mediana de todos os pares: 0,50; 20 pares ≥ 0,60, 14 ≥ 0,65, 8 ≥ 0,70.

Conclusão: o corte da busca (0,45) não serve aqui, porque a comparação relato × relato dá valores mais altos que consulta × relato. **Rascunho: 0,62**, com no máximo 5 sugestões por relato, calibrado na aceitação. A decisão humana filtra os falsos positivos que sobrarem.

**Atenção:** os 24 relatos migrados são `privado` (regra 7). Entre relatos privados de autores diferentes **não há sugestão**, porque ninguém vê os dois. A aceitação torna alguns relatos públicos ou os põe numa coleção coletiva (seção 9).

## 3. Princípios

1. **Similaridade não é relacionamento.** O worker só escreve em `sugestoes_relacionamento`. Só a ação de um usuário (confirmar) cria linha em `relacionamentos`. Há teste para isso.
2. **Par elegível na geração.** Um par (X, Y) de autores diferentes só é gerado se **pelo menos um dos dois autores vê os dois relatos**, ou seja, se o autor de X vê Y ou o autor de Y vê X. É a leitura do ADR 0002 ("geradas entre relatos visíveis a quem as recebe"). A condição fica no SQL que escolhe os candidatos, e só os vetores desses candidatos saem do banco.
3. **Política de novo na leitura.** Visibilidade e coleções mudam depois da geração. Por isso toda leitura de sugestão ou relacionamento reaplica a política no `WHERE`: a pessoa só vê uma sugestão se é autora de um dos relatos e vê os dois **agora**. Uma sugestão que deixou de ser visível some da lista e responde 404.
4. **Par canônico.** Todo par é guardado como (menor id, maior id), com `CHECK`. Assim (X, Y) e (Y, X) são a mesma linha e o índice único impede duplicação.
5. **Rejeitada não volta.** A linha da sugestão rejeitada é mantida. O gerador nunca recria nem reabre um par que já existe em qualquer estado.
6. **Sem texto de relato fora do banco.** O worker usa só vetores já gravados (fase 6) e não chama o Ollama. Logs, jobs e erros guardam só ids e contagens.
7. **Módulos separados:** o módulo novo não lê tabelas de relatos, coleções ou embeddings; usa os serviços deles (seção 7).

## 4. Modelo de dados

Migração `0009_sugestoes_relacionamentos` se vier antes da 1b; senão, o número seguinte livre. Ciclo `downgrade base` / `upgrade head` testado.

### 4.1 `sugestoes_relacionamento`
| Coluna | Tipo | Regra |
|---|---|---|
| `id` | BIGINT PK | |
| `relato_menor_id`, `relato_maior_id` | INT, FK `relatos.id` `ON DELETE CASCADE` | `CHECK (relato_menor_id < relato_maior_id)`; `UNIQUE (relato_menor_id, relato_maior_id)` |
| `similaridade` | FLOAT | cosseno no momento da geração; nunca exposto pela API |
| `modelo` | VARCHAR(100) | modelo dos vetores comparados |
| `estado` | VARCHAR(20) | `CHECK IN ('pendente', 'confirmada', 'rejeitada')` |
| `gerada_em`, `atualizada_em` | DATETIME(6) UTC | |
| `decidida_por` | INT NULL, FK `usuarios.id` `ON DELETE SET NULL` | preenchido ao confirmar ou rejeitar |
| `decidida_em` | DATETIME(6) NULL | |

Índices: `(estado, relato_menor_id)` e `(estado, relato_maior_id)`.

### 4.2 `relacionamentos`
| Coluna | Tipo | Regra |
|---|---|---|
| `id` | BIGINT PK | |
| `relato_menor_id`, `relato_maior_id` | INT, FK `relatos.id` `ON DELETE CASCADE` | mesmo `CHECK` e `UNIQUE` da 4.1 |
| `origem` | VARCHAR(20) | `CHECK IN ('sugestao')`; manual fica para depois (G4) |
| `sugestao_id` | BIGINT NULL, FK `sugestoes_relacionamento.id` `ON DELETE SET NULL` | |
| `criado_por` | INT NULL, FK `usuarios.id` `ON DELETE SET NULL` | quem confirmou |
| `criado_em` | DATETIME(6) UTC | |

Sem coluna de similaridade nem de tipo (G2). Excluir um relato apaga suas sugestões e relacionamentos (exclusão definitiva da fase 2).

## 5. Geração (worker)

### 5.1 Quando (G1)
| Gatilho | Evento na fila | Quem enfileira |
|---|---|---|
| Vetor gravado ou trocado (resultado `indexado` da fase 6) | `relato_embedding_atualizado` | tratador de embeddings, na **mesma transação** que grava o vetor |
| Visibilidade do relato alterada | `relato_visibilidade_alterada` | `relatos.service.alterar`, na mesma transação |
| Comando `gerar --todos` | `relato_embedding_atualizado` para cada relato com vetor | comando de linha (seção 5.5) |

Os dois eventos levam ao mesmo tratador (`relacionamentos.service.tratar_gerar_sugestoes`), registrado em `bootstrap.registrar_tratadores()`. A fila da fase 6 já garante no máximo um job pendente por (tipo, relato). Mudanças em coleções (vínculos e membros) **não** disparam a geração: o comando cobre esse caso (G1).

### 5.2 Candidatos autorizados
`relatos.service.candidatos_para_sugestao(relato_id) -> Select` (função de sistema, como `texto_para_indexacao`; nunca usada em rota) devolve `SELECT relatos.id` de todo Y com:
- `Y.autor_id <> X.autor_id`;
- e **uma** destas condições:
  - Y é visível ao autor de X: a política com `usuario_id = X.autor_id`;
  - X é visível ao autor de Y: a política com `usuario_id = Y.autor_id` (coluna) aplicada sobre X.

Para a segunda condição, `core.acesso.condicao_relato_visivel` passa a aceitar `usuario_id: int | ColumnElement` (mudança aditiva; a assinatura continua a mesma para quem passa `int`). A condição de compartilhamento de coleções já funciona com coluna; um teste garante isso.

### 5.3 Algoritmo do tratador
1. Transação curta de leitura:
   - vetor de X por `embeddings.service.vetor_do_relato(db, relato_id, modelo)`. Sem vetor (pendente ou falho), conclui com `sem_vetor`; relato inexistente, com `alvo_inexistente`;
   - candidatos: `embeddings.service.mais_proximos(db, vetor, restrito_a=candidatos_para_sugestao(X), modelo=..., limite=SUGESTOES_POR_RELATO, similaridade_minima=SUGESTOES_SIMILARIDADE_MINIMA)`. Só os vetores dos candidatos saem do banco (princípio 2).
2. Transação de gravação, que conclui o job (padrão da fase 6):
   - **pendentes de X:** para cada sugestão pendente que envolve X, recalcula o cosseno com o outro relato **se ele ainda for candidato** (mesma subconsulta). Abaixo do corte ou fora dos candidatos, a sugestão é apagada; senão, a similaridade é atualizada. O limite por relato **não** apaga pendentes que vieram da geração do outro relato;
   - **novos pares:** os candidatos do passo 1 sem linha em `sugestoes_relacionamento` (qualquer estado) e sem linha em `relacionamentos` são inseridos como `pendente`;
   - **confirmadas e rejeitadas nunca mudam** (princípio 5);
   - resultado do job: `sugestoes: +N novas, M atualizadas, K removidas` (só números).
3. Corrida entre dois jobs do mesmo par: o `UNIQUE` resolve, e o insert usa `INSERT IGNORE` (ou `ON DUPLICATE KEY` sem efeito) para não falhar.

Sem chamada ao Ollama: o tratador não lança `ServicoIndisponivel`. Erro de banco segue as tentativas da fase 6.

### 5.4 Configuração
`RelacionamentosSettings` em `modules/relacionamentos/config.py`, lida pelo worker:
- `SUGESTOES_SIMILARIDADE_MINIMA` (0..1, padrão 0,62, calibrado na aceitação);
- `SUGESTOES_POR_RELATO` (1..20, padrão 5).

### 5.5 Comando de linha
`docker compose exec worker python -m knowledge_hub.modules.relacionamentos.cli`:
- `situacao`: contagem de sugestões por estado, de relacionamentos e de jobs de sugestão por estado (só números);
- `gerar --todos [--dry-run]`: enfileira `relato_embedding_atualizado` para todo relato com vetor. Serve para a primeira geração (os 27 relatos já indexados) e depois de mudanças em coleções.

## 6. Contrato da API

Prefixo `/api/v1`; erros `{"detail": ...}` sem detalhes internos. Todas as rotas exigem login.

### 6.1 Rotas
| Método e caminho | Resposta | Erros |
|---|---|---|
| `GET /sugestoes?limite=20` | 200 `list[SugestaoOut]` | 401; 422 (`limite` fora de 1..50) |
| `POST /sugestoes/{id}/confirmar` | 201 `RelacionadoOut` (do ponto de vista de quem confirmou) | 401; 404; 409 (já decidida) |
| `POST /sugestoes/{id}/rejeitar` | 204 | 401; 404; 409 (já decidida) |
| `GET /relatos/{id}/relacionados` | 200 `list[RelacionadoOut]` | 401; 404 (relato não visível) |
| `DELETE /relacionamentos/{id}` | 204 (G3) | 401; 403 (vê os dois relatos, mas não é autor de nenhum); 404 |

### 6.2 Quem vê o quê
- **`GET /sugestoes`:** pendentes em que quem pede **é autor de um dos dois relatos** e **vê os dois**, por `relatos.service.subconsulta_visiveis(u)` para os dois ids e `subconsulta_visiveis(u, escopo="meus")` para a autoria. Pares em que os dois relatos são dele (caso de transferência de autoria) ficam de fora. A ordem é a similaridade decrescente e depois o id decrescente; a similaridade não sai na resposta. **Sem paginação:** decidir libera as próximas. Nenhuma contagem total.
- **Confirmar e rejeitar:** a mesma condição de `GET /sugestoes`, com `SELECT ... FOR UPDATE` na sugestão. Fora dela, 404 (não revela que a sugestão existe). Estado diferente de `pendente`, 409. Confirmar grava a sugestão como `confirmada` e cria o relacionamento na mesma transação. Um relacionamento que já existe para o par também dá 409.
- **Relacionados de um relato:** o relato pedido precisa ser visível (senão, 404). A lista traz só os relacionamentos cujo **outro** relato também é visível a quem pede, que não precisa ser autor de nenhum dos dois. Ordem: `criado_em` decrescente.
- **Desfazer (G3):** quem pede vê os dois relatos e é autor de um deles. Apaga o relacionamento; a sugestão de origem continua `confirmada` e o par não volta como sugestão.

### 6.3 Esquemas
```
SugestaoOut    { id: int, meu_relato: RelatoResumoOut, outro_relato: RelatoResumoOut, gerada_em: datetime }
RelacionadoOut { relacionamento_id: int, relato: RelatoResumoOut, criado_em: datetime }
```
- `RelatoResumoOut` é o da fase 2: autor só com nome, sem e-mail.
- Nenhuma similaridade, modelo, `decidida_por` nem `criado_por` na resposta. A similaridade não vai à tela, como na busca (decisão do usuário em 2026-12-11).

## 7. Fronteiras entre módulos

- **Módulo novo `knowledge_hub/modules/relacionamentos/`** (`models`, `schemas`, `config`, `service`, `router`, `cli`). Dono das duas tabelas.
- **Relatos** (aditivo):
  - `candidatos_para_sugestao(relato_id)`, função de sistema; o teste que impede funções de sistema em rotas passa a cobri-la;
  - `alterar` enfileira `relato_visibilidade_alterada` quando a visibilidade muda;
  - a constante `EVENTO_VISIBILIDADE_ALTERADA`.
- **Embeddings** (aditivo):
  - `vetor_do_relato(db, relato_id, modelo) -> array | None`;
  - o tratador enfileira `EVENTO_EMBEDDING_ATUALIZADO` ao gravar vetor (resultado `indexado`), na mesma transação.
- **Core** (aditivo): `acesso.condicao_relato_visivel` aceita coluna em `usuario_id`.
- **Bootstrap:** registra o tratador de sugestões para os dois eventos.
- **Compose:** o serviço `worker` recebe `SUGESTOES_SIMILARIDADE_MINIMA` e `SUGESTOES_POR_RELATO`; `.env.example` documenta os dois.

## 8. Tela no Streamlit (G5)

A UI só consome a API. Depois de mudar: `docker compose up -d --build ui`.
- Página nova **"Sugestões"**: cada card mostra "Seu relato" e "Relato de <nome do autor>" (título e trecho de cada um) e os botões "Confirmar" e "Rejeitar". Sem similaridade. Se não houver sugestões: "Nenhuma sugestão no momento."
- No **detalhe do relato**: seção "Relacionados" com título, autor e trecho de cada relato relacionado; botão "Desfazer" só quando a pessoa é autora de um dos dois relatos. A permissão é decidida pela API: o botão só esconde a ação, e a API responde 403 de qualquer forma.
- Erros 404 e 409 mostram a mensagem da API e recarregam a lista.

## 9. Subtarefas

Cada uma com testes e a suíte inteira verde (hoje 722). Nenhuma dependência nova. Os testes usam vetores fixos escolhidos no teste, gravados direto em `relato_embeddings`, e não dependem do Ollama.

### 8.1 Dados, política e candidatos
- **Arquivos:** `modules/relacionamentos/{__init__,models}.py`, a migração, `migrations/env.py`, `core/acesso.py`, `modules/relatos/service.py`, testes.
- **Testes:**
  - `CHECK` e `UNIQUE` das duas tabelas; cascata ao excluir relato; ciclo de migração;
  - `condicao_relato_visivel` com `usuario_id` coluna dá o mesmo resultado que com `int`, para as três visibilidades e para coleção coletiva;
  - `candidatos_para_sugestao`: exclui o mesmo autor; inclui Y público; inclui Y privado de B quando X é público (B vê os dois); exclui privado × privado; `colecao` só quando um dos autores é membro com o vínculo válido;
  - `alterar` enfileira `relato_visibilidade_alterada` só quando a visibilidade muda.

### 8.2 Geração
- **Arquivos:** `modules/relacionamentos/{config,service,cli}.py`, `modules/embeddings/service.py`, `bootstrap.py`, `docker-compose.yml`, `.env.example`, testes.
- **Testes:**
  - gera pares acima do corte, até o limite por relato, em ordem canônica;
  - **não cria relacionamento** (contagem de `relacionamentos` não muda);
  - **rejeitada e confirmada não voltam nem mudam**, mesmo com o vetor alterado;
  - pendente cai abaixo do corte ou deixa de ser candidata e é apagada; pendente vinda do outro relato não é apagada pelo limite;
  - **não carrega vetor não autorizado:** com um relato privado de A muito parecido com o privado de B, a geração para B não lê o vetor de A (espião na leitura de vetores, como na fase 7);
  - sem vetor dá `sem_vetor`; relato apagado dá `alvo_inexistente`;
  - o tratador de embeddings enfileira `relato_embedding_atualizado` só no resultado `indexado`;
  - dois jobs do mesmo par em sequência não duplicam;
  - comando `situacao` e `gerar --todos [--dry-run]`;
  - nenhum texto de relato em logs, jobs ou resultado.

### 8.3 API
- **Arquivos:** `modules/relacionamentos/{schemas,service,router}.py`, `knowledge_hub/main.py`, testes.
- **Testes:**
  - matriz de `GET /sugestoes`: autor de X vê; autor de Y vê só se vê X; terceiro não vê; sugestão some quando um dos relatos fica privado (e reaparece se voltar a ser visível, enquanto pendente);
  - confirmar por qualquer um dos dois autores; o outro recebe 409 depois; confirmar cria uma linha em `relacionamentos` e marca a sugestão;
  - rejeitar; rejeitada não aparece mais para nenhum dos dois;
  - 404 para sugestão alheia, invisível ou inexistente, sem diferença na resposta;
  - `GET /relatos/{id}/relacionados`: terceiro que vê os dois vê o relacionamento; quem não vê o outro relato não o vê;
  - desfazer: autor que vê os dois → 204; terceiro que vê os dois → 403; quem não vê → 404; o par não volta como sugestão depois de desfeito;
  - corrida: duas confirmações simultâneas → uma 201 e uma 409;
  - respostas sem e-mail, similaridade, modelo nem ids de usuário; 422 sem eco.

### 8.4 Tela
- **Arquivos:** `knowledge_hub_ui/client.py`, `app.py`, testes do cliente.
- **Testes:** o cliente chama as rotas e trata 403, 404 e 409; a tela não exibe similaridade. A verificação visual fica com o usuário.

### Aceitação da fase (Opus)
- Suíte completa verde, sem skips; quatro serviços saudáveis; migração aplicada no banco principal sem perder dados.
- **Calibrar `SUGESTOES_SIMILARIDADE_MINIMA`** com os pares de mesmo tema e de temas diferentes da seção 2 e registrar o valor no PLANO.md.
- Roteiro com contas temporárias e relatos temporários (os 24 relatos migrados ficam como estão):
  - A e B com relatos públicos do mesmo tema escritos com palavras diferentes → sugestão aparece para os dois;
  - B confirma → relacionamento visível no relato para A, B e um terceiro C; A recebe 409 ao tentar confirmar de novo;
  - outro par rejeitado por A não volta depois de `gerar --todos`;
  - relato privado de A parecido com o privado de B → nenhuma sugestão para ninguém;
  - B torna seu relato privado → a sugestão some para A e confirmar dá 404.
- Log do worker sem texto de relato; relatos e contas temporárias apagados no fim.

## 10. Riscos

1. **Vazamento por sugestão** (risco 1 do PLANO): elegibilidade no SQL da geração, política de novo em toda leitura e testes de vazamento. O que se revela a quem recebe a sugestão é um relato que essa pessoa já pode ver.
2. **Sugestão velha depois de mudança em coleção:** visibilidade por coleção mudou e o par passou a ser elegível, mas ninguém gerou a sugestão (G1). O comando `gerar --todos` cobre. O contrário (par deixou de ser elegível) é seguro, porque a leitura filtra.
3. **Custo da geração:** cada relato lê os vetores dos seus candidatos. A primeira geração completa é quadrática: com 10.000 relatos, cerca de 10.000 × 0,3 s ≈ 50 min no worker, sem bloquear a API. Adequado até dezenas de milhares (ADR 0003).
4. **Corte e falsos positivos:** temas vizinhos chegam a 0,69 (seção 2). O corte é configurável e calibrado, e a rejeição é definitiva, então o ruído não volta.
5. **"Rejeitada não volta" é definitivo:** se o texto mudar muito, o par rejeitado continua bloqueado. É o critério do PLANO. Reabrir exigiria nova decisão.
6. **Confirmação por um só autor** (ADR 0002): o outro autor passa a ver o relacionamento sem ter decidido. Ele pode desfazer (G3).

## 11. Decisões

Adotada a opção em negrito em todas, decididas pelo usuário em 2026-12-11.

1. **G1, quando gerar:** **ao gravar o vetor e ao mudar a visibilidade; mudanças em coleções só pelo comando `gerar --todos`** vs só ao gravar o vetor (mais simples; mudar um relato para público não gera sugestões até alguém rodar o comando) vs também a cada mudança de vínculo ou de membro de coleção (cobre tudo, mas espalha eventos pelo módulo de coleções e gera muitos jobs).
2. **G2, tipos de relacionamento:** **um tipo só, "relacionado"** (a IA não sabe distinguir "duplica" de "contradiz"; quem confirma só diz "sim, tem a ver") vs tipos escolhidos ao confirmar ("duplica", "complementa", "contradiz").
3. **G3, desfazer relacionamento:** **qualquer um dos dois autores que veja os dois relatos pode desfazer; o par não volta como sugestão** vs relacionamento confirmado é permanente nesta fase.
4. **G4, criar relacionamento à mão:** **não nesta fase** (o PLANO pede sugestões; a tabela já tem `origem` para isso depois) vs sim, autor de um relato liga a outro relato que vê.
5. **G5, tela nesta fase:** **sim, página "Sugestões" e "Relacionados" no relato** (para ver funcionando, como nas fases 2, 3, 5 e 7) vs só API, com a tela na fase 10.
