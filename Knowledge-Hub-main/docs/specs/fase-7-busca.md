# Especificação da Fase 7: Busca semântica e híbrida

Status: **aprovada em 2026-12-11 com S1 a S5 conforme a recomendação (seção 11)** · Autor: Opus · Implementação: Sonnet
Base: CLAUDE.md (Segurança: "na busca vetorial [...] o SQL seleciona só relatos autorizados e só então a similaridade é calculada; nenhum vetor não autorizado é carregado"), ADR 0002, ADR 0003 (FULLTEXT do InnoDB; cosseno em Python; configuração do FULLTEXT para português decidida nesta fase), `docs/specs/fase-2-relatos.md` (política de acesso, `RelatoResumoOut`), `docs/specs/fase-6-embeddings-worker.md` (vetores normalizados, cliente do Ollama, hosts locais), `docs/PLANO.md` (fase 7: "Relato privado de outro autor nunca aparece").

O texto segue as decisões da seção 11 (S1, S2...).

## 1. Objetivo e fora do escopo

### Entrega
- **Busca por texto livre** sobre título e conteúdo dos relatos que quem busca pode ver.
- **Três modos** (S1): `textual` (FULLTEXT do InnoDB), `semantica` (cosseno entre o vetor da consulta e os vetores da fase 6) e `hibrida` (padrão: as duas listas combinadas por *Reciprocal Rank Fusion*).
- **Visibilidade antes da similaridade:** o SQL escolhe os relatos autorizados; só os vetores deles saem do banco.
- **Ollama fora do ar** não derruba a busca: o modo híbrido cai para textual e avisa (S2).
- Campo de busca na tela "Explorar" (S5).

### Fora do escopo
- **Sugestões de relacionamento entre relatos:** fase 8. Esta fase não compara relato com relato.
- **Expansão da consulta pelos sinônimos da taxonomia** (S3). A busca por termo da fase 5 continua disponível à parte, e a busca semântica já aproxima palavras de sentido parecido.
- **Índice vetorial** ou cache de vetores em memória (risco 2).
- Destaque do trecho encontrado, filtros por data, por autor, por coleção ou por conceito, e ordenação diferente da relevância.
- Histórico de buscas: **a consulta não é guardada** (seção 3).

## 2. Comportamento do MySQL verificado (2026-12-11)

Testado numa tabela descartável do banco `_test`, com `utf8mb4_0900_ai_ci` e a configuração atual do servidor (`innodb_ft_min_token_size = 3`, lista padrão de palavras de parada):
- **Acento e caixa são ignorados:** "lentidao" e "RELATORIO" encontram "Lentidão" e "relatório".
- **Palavras com menos de 3 letras não são indexadas:** "TI" e "de" não encontram nada.
- **Não há radical:** "travar" não encontra "travando". A parte semântica cobre isso.

Custo medido do cosseno em Python puro (`math.sumprod` sobre `array('f')`), dentro do container `api`: **10.000 vetores de 1024 dimensões em 0,27 s**. Não precisa de dependência nova.

## 3. Princípios

1. **Política primeiro, vetor depois.** A lista de relatos candidatos é uma subconsulta com a política central (`core.acesso`) no `WHERE`. Os vetores são lidos com `relato_id IN (<subconsulta>)`. Um vetor de relato não autorizado nunca é carregado na memória da API. É a regra do CLAUDE.md, e há teste para ela (seção 9).
2. **A consulta é dado do usuário.** O texto pesquisado não vai para log, para banco nem para resposta de erro, e só sai da API em direção ao Ollama local (lista fechada de hosts da fase 6). O vetor da consulta é descartado ao fim da requisição.
3. **Nenhum vazamento por contagem.** A resposta não informa quantos relatos casariam no total; só traz os itens visíveis, até o limite.
4. **Módulos separados:** a busca combina, mas não consulta tabelas de outros módulos (seção 7).

## 4. Modelo de dados

### 4.1 Índice FULLTEXT em `relatos`
- `FULLTEXT INDEX ft_relatos_titulo_conteudo (titulo, conteudo)`, declarado no modelo com `Index(..., mysql_prefix="FULLTEXT")`.
- Configuração do servidor **sem mudança** (S4): token mínimo 3 e a lista padrão de palavras de parada do InnoDB (inglesa, 36 palavras). Palavras muito comuns em português ("que", "para", "com") são indexadas, mas pesam pouco no ranking, porque o InnoDB pondera pela raridade da palavra.
- Migração: `0008_busca_fulltext` se esta fase vier antes da 1b; senão, o número seguinte livre. Em InnoDB, o primeiro FULLTEXT recria a tabela (coluna oculta `FTS_DOC_ID`): rápido com dezenas de relatos. Ciclo `downgrade base` / `upgrade head` testado.
- Nenhuma tabela nova: a fase não guarda nada.

### 4.2 Teste de esquema
Se o comparador de esquema do Alembic não lidar com `mysql_prefix="FULLTEXT"`, comparar o índice à parte (`SHOW INDEX ... Index_type = 'FULLTEXT'`) e justificar, como a coluna gerada da fase 5.

## 5. Algoritmo

Entrada: `q` (texto), `modo`, `escopo`, `visibilidade`, `limite`.

### 5.1 Normalização da consulta
`strip`, espaços internos reduzidos a um, NFKC. Entre 1 e 200 caracteres, sem caracteres de controle; fora disso, 422 (sem eco do valor).

### 5.2 Candidatos autorizados
`relatos.service.subconsulta_visiveis(usuario_id, escopo, visibilidade) -> Select` devolve `SELECT relatos.id` com a mesma condição de `listar` (política + `escopo` + `visibilidade`). As duas partes abaixo usam essa subconsulta.

### 5.3 Parte textual
`relatos.service.buscar_textual(db, usuario_id, q, escopo, visibilidade, limite) -> list[tuple[int, float]]`:
- `MATCH(titulo, conteudo) AGAINST (:q IN NATURAL LANGUAGE MODE)`, com `q` como parâmetro ligado. O modo natural não interpreta operadores (`+`, `-`, `*`, aspas), então a consulta não tem sintaxe a escapar.
- A política fica no mesmo `WHERE`; resultados com pontuação maior que 0, em ordem decrescente de pontuação e depois de `id` decrescente; até `CANDIDATOS` (padrão 100).

### 5.4 Parte semântica
1. Vetor da consulta: `embeddings.service.vetor_da_consulta(q)` chama o Ollama com o mesmo modelo da fase 6, sem guardar nada. O timeout é próprio da busca (`BUSCA_OLLAMA_TIMEOUT`, padrão 15 s), menor que o do worker.
2. `embeddings.service.mais_proximos(db, vetor, restrito_a=<subconsulta 5.2>, limite=CANDIDATOS) -> list[tuple[int, float]]`:
   - `SELECT relato_id, vetor FROM relato_embeddings WHERE modelo = :modelo_atual AND relato_id IN (<subconsulta>)`;
   - cosseno = `math.sumprod` (vetores com norma 1), sem `numpy`;
   - mantém os `CANDIDATOS` maiores com `heapq.nlargest`; descarta os de similaridade menor que `BUSCA_SIMILARIDADE_MINIMA` (padrão 0,45, calibrado na aceitação com os relatos fictícios; era 0,40 no rascunho).
3. Relatos sem vetor (job pendente ou falho) simplesmente não entram na parte semântica, mas podem aparecer pela textual. Vetor de texto antigo (job ainda pendente após edição) é aceito: é corrigido em segundos pelo worker.

### 5.5 Combinação (modo `hibrida`, S1)
*Reciprocal Rank Fusion*: para cada relato, `pontuacao = Σ 1 / (60 + posição)` sobre as listas em que aparece (posição começando em 1). Ordem: pontuação decrescente; empate por `id` decrescente. Não exige normalizar as escalas diferentes do FULLTEXT e do cosseno.

- Modo `textual`: só 5.3, ordem da pontuação do FULLTEXT.
- Modo `semantica`: só 5.4, ordem da similaridade.

### 5.6 Resultado
Os primeiros `limite` ids são lidos por `relatos.service.resumos_por_ids(db, usuario_id, ids)`, que **aplica a política de novo** (defesa em profundidade) e devolve as linhas de resumo como `listar`. A ordem é a da combinação. Um id que deixou de ser visível entre as consultas simplesmente some.

### 5.7 Ollama indisponível (S2)
`OllamaIndisponivel`, `ModeloAusente` ou `OllamaRespostaInvalida` ao gerar o vetor da consulta:
- `hibrida` → responde só com a parte textual e `semantica_disponivel: false`;
- `semantica` → 503 `{"detail": "Busca semântica indisponível no momento."}`;
- `textual` → não chama o Ollama.
Log de aviso só com a classe do erro, sem a consulta.

## 6. Contrato da API

Prefixo `/api/v1`; erros `{"detail": ...}` sem detalhes internos.

### 6.1 Rota
| Método e caminho | Resposta | Erros |
|---|---|---|
| `GET /busca?q=&modo=hibrida&escopo=todos&visibilidade=&limite=20` | 200 `ResultadoBuscaOut` | 401; 422 (`q` vazio, longo ou com controle; `modo`, `escopo` ou `visibilidade` inválidos; `limite` fora de 1..50); 503 só no modo `semantica` com o Ollama fora |

- `modo`: `hibrida` (padrão), `semantica` ou `textual`.
- `escopo` (`meus` ou `todos`) e `visibilidade` iguais aos de `GET /relatos`.
- **Sem paginação:** a busca devolve os mais relevantes, até 50. Para ver mais, a pessoa refina a consulta.
- `GET` com a consulta na URL, como as outras buscas. A consulta pode aparecer no log de acesso do Uvicorn; a seção 6.3 trata disso.

### 6.2 Esquemas
```
ItemBuscaOut      { relato: RelatoResumoOut, similaridade: float | None, textual: bool }
ResultadoBuscaOut { itens: list[ItemBuscaOut], modo: "hibrida" | "semantica" | "textual", semantica_disponivel: bool }
```
- `RelatoResumoOut` é o da fase 2 (autor só com nome; sem e-mail).
- `similaridade`: o cosseno arredondado a 3 casas, quando o relato veio da parte semântica; senão `null`.
- `textual`: se o relato casou pela parte textual.
- Nenhuma pontuação interna do FULLTEXT ou da fusão, nem total de resultados.

### 6.3 Log de acesso
O Uvicorn registra a linha da requisição com a query string. Para a consulta não ir ao log (princípio 2), o log de acesso passa a omitir a query string **da rota `/api/v1/busca`** (filtro no logger `uvicorn.access` que troca a query por `?…`). Teste com `caplog`.

## 7. Fronteiras entre módulos

- **Módulo novo `knowledge_hub/modules/busca/`** (`schemas.py`, `service.py`, `router.py`). Não tem tabelas: só combina.
- **Relatos** (aditivo): `subconsulta_visiveis`, `buscar_textual`, `resumos_por_ids`, com a política no `WHERE` de cada uma; e o índice FULLTEXT no modelo.
- **Embeddings** (aditivo): `vetor_da_consulta(q)` (usa `OllamaGerador` com o timeout da busca) e `mais_proximos(...)`. Lê só `relato_embeddings`.
- A API passa a falar com o Ollama: o serviço `api` no Compose recebe `OLLAMA_BASE_URL`, `EMBEDDING_MODEL`, `BUSCA_OLLAMA_TIMEOUT` e `extra_hosts: ["host.docker.internal:host-gateway"]`. A validação de hosts locais da fase 6 vale aqui também; com URL externa, a API não sobe.
- Configuração da busca (`BuscaSettings` em `modules/busca/config.py`): `BUSCA_OLLAMA_TIMEOUT` (1..60, padrão 15), `BUSCA_SIMILARIDADE_MINIMA` (0..1, padrão 0,40), `BUSCA_CANDIDATOS` (10..500, padrão 100).
- Nas rotas, o gerador de embeddings vem por dependência do FastAPI, para os testes trocarem por um falso.

## 8. Tela no Streamlit (S5)

A UI só consome a API. Depois de mudar: `docker compose up -d --build ui`.
- Na página "Explorar", um campo "Buscar" e os filtros já existentes. A tela usa sempre o modo híbrido, sem escolha de modo (decisão do usuário em 2026-12-11); os três modos continuam na API.
- Resultado: título, autor, trecho e selo "texto" quando casou pela parte textual. A tela não mostra a similaridade (decisão do usuário em 2026-12-11); o campo continua na resposta da API.
- Se `semantica_disponivel` for falso: aviso "Busca semântica indisponível; mostrando só resultados por texto."
- A busca por termo da fase 5 continua no mesmo lugar.

## 9. Subtarefas

Cada uma com testes e a suíte inteira verde (hoje 614). Nenhuma dependência nova. Os testes usam gerador de embeddings falso (vetores fixos escolhidos no teste) e não dependem do Ollama real.

### 7.1 Índice e funções de relatos
- **Arquivos:** `modules/relatos/models.py`, `modules/relatos/service.py`, a migração, testes.
- **Testes:**
  - índice FULLTEXT existe; ciclo `downgrade base` / `upgrade head`;
  - `buscar_textual` acha por palavra do título e do conteúdo, sem acento e em outra caixa; consulta com `+`, `-`, `*`, `"` e `%` não dá erro nem muda o sentido;
  - `subconsulta_visiveis`, `buscar_textual` e `resumos_por_ids` respeitam a matriz de visibilidade (privado, colecao para membro e não membro, publico) e os filtros `escopo` e `visibilidade`;
  - `resumos_por_ids` descarta id não visível e id inexistente.

### 7.2 Parte semântica
- **Arquivos:** `modules/embeddings/service.py`, testes.
- **Testes:**
  - `mais_proximos` ordena pelo cosseno, respeita o limite e o corte mínimo, ignora vetor de outro modelo;
  - **não carrega vetor não autorizado:** com um relato privado de A muito parecido com a consulta, a busca de B não lê esse vetor. Verificado instrumentando a leitura (evento `do_orm_execute` ou espião na função de desempacotar): os ids carregados são subconjunto dos visíveis para B;
  - `vetor_da_consulta` usa o timeout da busca e propaga as exceções da fase 6.

### 7.3 Rota e combinação
- **Arquivos:** `modules/busca/{__init__,config,schemas,service,router}.py`, `knowledge_hub/main.py`, ajuste do log de acesso, `docker-compose.yml`, `.env.example`, testes.
- **Testes:**
  - RRF com listas conhecidas (ordem, empate, relato só numa das listas);
  - os três modos e os códigos da tabela 6.1;
  - **vazamento:** relato privado de A com as palavras exatas da consulta e o vetor idêntico ao da consulta não aparece para B em nenhum modo; relato `colecao` aparece para membro e não para não membro; relato público de A aparece para B;
  - Ollama indisponível: `hibrida` → só textual e `semantica_disponivel: false`; `semantica` → 503 sem detalhes; `textual` não chama o gerador;
  - resposta sem e-mail, sem pontuação interna e sem total;
  - a consulta não aparece nos logs (aplicação e acesso) em sucesso e em falha;
  - 422 sem eco da consulta;
  - configuração com `OLLAMA_BASE_URL` externa impede a API de subir (teste da configuração).

### 7.4 Tela
- **Arquivos:** `knowledge_hub_ui/client.py`, `app.py`, testes do cliente.
- **Testes:** o cliente chama a rota com os parâmetros e trata 422 e 503. A verificação visual fica com o usuário.

### Aceitação da fase (Opus)
- Suíte completa verde, sem skips; quatro serviços saudáveis; migração aplicada no banco principal sem perder dados.
- Com os 24 relatos fictícios (9 temas com sinônimos):
  - **calibrar `BUSCA_SIMILARIDADE_MINIMA`**: para algumas consultas de cada tema, ver a similaridade dos relatos do tema e dos outros, e escolher o corte que separa os dois grupos. Registrar o valor no PLANO.md;
  - uma consulta com palavras que **não** estão no texto, mas com o mesmo sentido (ex.: "demora para abrir a tela"), traz os relatos do tema no modo semântico e no híbrido, e nada ou pouco no textual;
  - uma consulta com palavra exata rara traz o relato no textual e no híbrido.
- Roteiro com contas de teste: relato privado de uma conta com as palavras exatas da consulta não aparece para outra conta em nenhum modo.
- Ollama parado (ou modelo inexistente pela configuração num container temporário): híbrida responde só por texto com o aviso.
- Log da API sem a consulta.

## 10. Riscos

1. **Vazamento pela busca** (risco 1 do PLANO): política no SQL antes de qualquer vetor, `resumos_por_ids` com a política de novo, teste com relato privado idêntico à consulta.
2. **Força bruta:** cada busca semântica lê todos os vetores autorizados (4 KB cada). Com 10.000 relatos visíveis são cerca de 40 MB lidos e 0,3 s de cálculo por busca. Adequado até dezenas de milhares (ADR 0003); acima disso, novo ADR (índice vetorial). Sem cache nesta fase, porque um cache precisaria respeitar a visibilidade de cada usuário.
3. **Canal lateral de tempo:** o tempo da busca cresce com o número de relatos *visíveis*, não com o total, então não revela relatos alheios.
4. **Corte de similaridade:** um valor fixo pode esconder resultados bons ou mostrar ruído. É configurável e calibrado na aceitação; o modo híbrido reduz o problema, porque a parte textual não depende do corte.
5. **FULLTEXT em português** (S4): sem radical e sem palavras de 1 ou 2 letras ("TI", "BD"). A parte semântica compensa o radical; siglas curtas só são achadas pela semântica. Se isso incomodar, a S4 pode ser revista (exige mudar a configuração do servidor MySQL e recriar o índice).
6. **Consulta no log:** tratada na seção 6.3. Proxies ou outros componentes na frente da API não existem hoje (API só em `127.0.0.1`).
7. **Ollama lento:** a busca espera até 15 s pelo vetor da consulta; acima disso, o modo híbrido responde só por texto.

## 11. Decisões

Adotada a opção em negrito em todas, decididas pelo usuário em 2026-12-11.

1. **S1, modos de busca:** **três modos, com híbrida como padrão** (combina a precisão da palavra exata com a semântica; a pessoa escolhe outro modo se quiser) vs só semântica (mais simples; perde nomes próprios, códigos e palavras raras) vs só híbrida, sem escolha.
2. **S2, Ollama fora do ar durante a busca:** **híbrida cai para textual com aviso; semântica responde 503** vs qualquer modo responde 503 (mais explícito, mas a busca para por completo quando o Ollama para).
3. **S3, sinônimos da taxonomia na busca:** **não nesta fase** (a semântica já aproxima sentidos; a busca por termo da fase 5 continua) vs ampliar a consulta textual com os sinônimos do conceito quando uma palavra da consulta for termo cadastrado.
4. **S4, configuração do FULLTEXT:** **manter o padrão do MySQL** (token mínimo 3, palavras de parada padrão; nada muda no servidor) vs lista de palavras de parada em português e token mínimo 2 (acha siglas como "TI"; exige mudar o `command` do serviço `db`, reiniciar o MySQL e uma tabela de palavras de parada).
5. **S5, tela nesta fase:** **sim, campo de busca em "Explorar"** (a busca é para ver funcionando, como nas fases 2, 3 e 5) vs só API, com a tela na fase 10.
