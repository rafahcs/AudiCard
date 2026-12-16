# Especificação da Fase 5: Taxonomia

Status: **aprovada em 2026-12-09 com T1 a T5 conforme a recomendação (seção 10)** · Autor: Opus · Implementação: Sonnet
Base: CLAUDE.md (regra 5: "conceitos com termos, preferido e sinônimos, associados a vários relatos"; Segurança), ADR 0002, `docs/specs/fase-2-relatos.md` (política de acesso e paginação), `docs/specs/fase-3-colecoes.md` (padrão `listar(restrito_a=...)` e rotas sob `/relatos/{id}`), `docs/PLANO.md` (fase 5: "Termo único por conceito; busca por sinônimo").

O texto segue as decisões da seção 10 (T1, T2...).

## 1. Objetivo e fora do escopo

### Entrega
- **Conceitos**: uma ideia do domínio (ex.: "Lentidão"), com **um termo preferido** e **vários sinônimos** ("demora", "travando", "devagar").
- **Termo único**: uma mesma palavra não pode pertencer a dois conceitos. A comparação ignora maiúsculas, acentos e espaços repetidos.
- **Associação N:N** entre relatos e conceitos.
- **Busca por sinônimo**: procurar "demora" devolve os relatos ligados ao conceito "Lentidão", só entre os relatos que quem busca pode ver.
- Telas mínimas no Streamlit (T4).

### Fora do escopo
- **Hierarquia** entre conceitos (mais amplo e mais específico) e "conceitos relacionados": uma lista plana basta agora. Ver o risco 4.
- **Sugestão automática de conceitos por IA** (depende das fases 6 a 8).
- **Busca no texto dos relatos** (FULLTEXT, fase 7). Aqui a busca é por termo da taxonomia. A fase 7 poderá usar os sinônimos para ampliar a consulta.
- Mesclar dois conceitos e histórico de alterações.
- Taxonomias separadas por usuário ou por coleção: a taxonomia é **uma só, compartilhada** (seção 2).

## 2. Princípio: vocabulário compartilhado, relatos protegidos

- Conceitos e termos são **públicos para todo usuário autenticado**. São o vocabulário comum da plataforma e não pertencem a um relato.
- Por isso, **nome de conceito não pode carregar informação sensível**. A tela avisa ao criar, e o risco 1 registra isso.
- **Relatos continuam protegidos pela política central:** toda lista de relatos por conceito ou por termo passa por `relatos.service.listar(restrito_a=...)`, com a visibilidade dentro do `WHERE`.
- **Nenhuma rota devolve contagem de relatos por conceito.** Uma contagem total revelaria a existência de relatos privados alheios, e uma contagem por quem consulta não é necessária agora.

## 3. Modelo de dados (módulo novo `taxonomia`)

Convenções das fases anteriores: InnoDB, `utf8mb4_0900_ai_ci`, `UTCDateTime`, nomes pela `NAMING_CONVENTION`.

### 3.1 `conceitos`
| Coluna | Tipo | Nulo | Observação |
|---|---|---|---|
| `id` | `BIGINT UNSIGNED AUTO_INCREMENT` | não | PK |
| `descricao` | `VARCHAR(500)` | sim | nota de uso opcional ("use para lentidão de tela, não de rede") |
| `criado_por` | `BIGINT UNSIGNED` | não | FK → `usuarios.id`, `RESTRICT` |
| `criado_em`, `atualizado_em` | `DATETIME(6)` | não | |

O nome exibido do conceito é o seu termo preferido; não há coluna `nome` (evita duas fontes para a mesma coisa).

### 3.2 `termos`
| Coluna | Tipo | Nulo | Observação |
|---|---|---|---|
| `id` | `BIGINT UNSIGNED AUTO_INCREMENT` | não | PK |
| `conceito_id` | `BIGINT UNSIGNED` | não | FK → `conceitos.id`, `ON DELETE CASCADE`; índice |
| `termo` | `VARCHAR(100)` | não | **único na tabela inteira** (`uq_termos_termo`). A collation `_ai_ci` torna a unicidade insensível a caixa e acento ("Lentidão" = "lentidao") |
| `preferido` | `TINYINT(1)` | não | |
| `preferido_unico` | `TINYINT` gerada `STORED`: `IF(preferido = 1, 1, NULL)` | sim | com `UNIQUE (conceito_id, preferido_unico)` (`uq_termos_conceito_preferido`): **no máximo um preferido por conceito**, garantido pelo banco (vários `NULL` são permitidos) |
| `criado_em` | `DATETIME(6)` | não | |

- **Pelo menos um** preferido por conceito é garantido pelo serviço: o conceito nasce com ele, e o termo preferido não pode ser removido, só trocado.
- **Normalização na aplicação** antes de gravar e de buscar: `strip`, espaços internos reduzidos a um, NFKC. Entre 1 e 100 caracteres, sem caracteres de controle. A grafia original (com acento e maiúsculas) é a que se guarda e exibe.
- As collations `0900` são `NO PAD`, então espaços no fim contariam como diferença. A normalização elimina isso.

### 3.3 `relato_conceitos`
| Coluna | Tipo | Nulo | Observação |
|---|---|---|---|
| `relato_id` | `BIGINT UNSIGNED` | não | PK composta; FK → `relatos.id`, `ON DELETE CASCADE` (excluir o relato apaga as ligações) |
| `conceito_id` | `BIGINT UNSIGNED` | não | PK composta; FK → `conceitos.id`, **`RESTRICT`** (T3); índice `ix_relato_conceitos_conceito_id` |
| `adicionado_por` | `BIGINT UNSIGNED` | não | FK → `usuarios.id`, `RESTRICT` |
| `adicionado_em` | `DATETIME(6)` | não | |

Limites (configuráveis por constante no módulo): até **50 termos por conceito** e até **30 conceitos por relato**; acima disso, 409.

### 3.4 Migração
`0006_taxonomia` se esta fase for implementada antes da 1b; senão, o número seguinte livre. A especificação da 1b deixa de fixar `0006` e usa "a próxima livre". Ciclo `downgrade base` / `upgrade head` testado.

## 4. Permissões

| Ação | Quem pode | Recusa |
|---|---|---|
| Ver conceitos e termos, buscar termos | todo usuário autenticado | 401 |
| Criar conceito | todo usuário autenticado | 401 |
| Alterar descrição; adicionar, remover ou tornar preferido um termo; excluir conceito | **quem criou o conceito ou um admin** (T1) | 403 "Acesso negado." |
| Ver os conceitos de um relato | quem enxerga o relato | 404 se não enxerga (igual a inexistente) |
| Ligar ou desligar conceito de um relato | **só o autor do relato** (T2) | 404 se não enxerga; 403 se enxerga mas não é o autor |
| Listar relatos de um conceito ou de um termo | todo usuário autenticado, **só relatos visíveis para ele** | — |

- O papel admin **continua sem privilégio sobre relatos** (fase 2). Aqui ele só cuida do vocabulário compartilhado.
- Token de API (quando a 1b existir) vale como o dono, nas mesmas regras.

## 5. Contratos da API

Prefixo `/api/v1`; schemas de entrada com `extra="forbid"`; erros `{"detail": ...}` sem detalhes internos; paginação por `limite` (1..100, padrão 20) e `antes_de_id`, como nas fases 2 e 3.

### 5.1 Esquemas
```
ConceitoCriarIn   { termo_preferido: str, sinonimos: list[str] = [] (até 49), descricao: str | None }
ConceitoAlterarIn { descricao: str | None }
TermoCriarIn      { termo: str }
VincularIn        { conceito_id: int }
TermoOut          { id, termo, preferido: bool }
ConceitoOut       { id, termo_preferido: str, termos: list[TermoOut], descricao, criado_por: AutorOut (só o nome), criado_em, pode_editar: bool }
PaginaConceitosOut { itens: list[ConceitoOut], proximo_antes_de_id: int | None }
RelatosPorTermoOut { conceito: ConceitoOut | None, relatos: PaginaRelatosOut }
```
`AutorOut` e `PaginaRelatosOut` são os da fase 2 (sem e-mail). `pode_editar` é calculado no backend e serve só para a tela; a regra de verdade fica nas rotas.

### 5.2 Rotas
| # | Método e caminho | Resposta | Erros |
|---|---|---|---|
| 1 | `POST /conceitos` | 201 `ConceitoOut` | 409 "Termo já pertence a outro conceito." (o corpo traz o `conceito_id` dono do termo); 422 (termo vazio, longo ou repetido na própria lista) |
| 2 | `GET /conceitos?q=&limite=&antes_de_id=` | 200 `PaginaConceitosOut`. Com `q`, conceitos que têm **algum termo contendo** `q` (`LIKE` com `%`, `_` e `\` escapados; caixa e acento ignorados pela collation); sem `q`, todos | 422 |
| 3 | `GET /conceitos/{id}` | 200 `ConceitoOut` | 404 |
| 4 | `PATCH /conceitos/{id}` | 200 `ConceitoOut` | 403; 404; 422 |
| 5 | `DELETE /conceitos/{id}` | 204 | 403; 404; 409 "Conceito em uso por relatos." (T3) |
| 6 | `POST /conceitos/{id}/termos` | 201 `ConceitoOut` (sinônimo novo) | 403; 404; 409 (termo de outro conceito, já deste conceito, ou limite) |
| 7 | `DELETE /conceitos/{id}/termos/{termo_id}` | 204 | 403; 404; 409 "O termo preferido não pode ser removido; escolha outro antes." |
| 8 | `PUT /conceitos/{id}/termos/{termo_id}/preferido` | 200 `ConceitoOut` (o antigo vira sinônimo) | 403; 404 |
| 9 | `GET /conceitos/{id}/relatos?limite=&antes_de_id=` | 200 `PaginaRelatosOut`, só relatos visíveis | 404 (conceito inexistente) |
| 10 | `GET /termos/relatos?termo=&limite=&antes_de_id=` | 200 `RelatosPorTermoOut`. Busca o termo **exato** (normalizado; caixa e acento ignorados), acha o conceito e lista os relatos visíveis dele. Termo desconhecido → `conceito: null` e lista vazia (200, não 404) | 422 |
| 11 | `GET /relatos/{id}/conceitos` | 200 `list[ConceitoOut]`, ordenados pelo termo preferido | 404 se o relato não é visível |
| 12 | `POST /relatos/{id}/conceitos` | 204 (idempotente: já ligado → 204) | 404 (relato não visível ou conceito inexistente); 403 (não é o autor); 409 (limite) |
| 13 | `DELETE /relatos/{id}/conceitos/{conceito_id}` | 204 (idempotente) | 404; 403 |

- **Busca por sinônimo** (critério do PLANO.md): a rota 10 com "demora", "Demora" ou "demóra" devolve os mesmos relatos que a rota 9 com o conceito "Lentidão".
- **Ordem das rotas:** `/termos/relatos` fica num caminho próprio, sem conflito com `/conceitos/{id}`.
- **Conflito de termo:** o 409 da rota 1 e da rota 6 diz qual conceito já tem o termo, para a pessoa usar o existente ou adicionar ali. Não vaza nada, porque conceitos são públicos.

## 6. Fronteiras entre módulos

- Módulo novo `knowledge_hub/modules/taxonomia/` (`models`, `schemas`, `service`, `router`). Escreve só `conceitos`, `termos` e `relato_conceitos`.
- **Relatos:**
  - visibilidade e autoria vêm de `relatos.service.obter(db, usuario_id, relato_id)` (levanta o 404 padrão) e do `autor_id` do relato devolvido;
  - listas de relatos vêm de `relatos.service.listar(restrito_a=select(RelatoConceito.relato_id).where(...))`. A taxonomia nunca consulta a tabela `relatos`.
- **Identidade:** nomes por `identidade.service.nomes_por_ids`; papel admin vem de `UsuarioAutenticado.papel`.
- **Rotas sob `/relatos/{id}/conceitos`** ficam no router da taxonomia (como `/relatos/{id}/colecoes` ficou no de coleções).
- Transações como nas fases anteriores: o serviço faz `flush`, a rota faz `commit` (C1).
- **Trocar o preferido** (rota 8): na mesma transação, primeiro desmarca o atual (`flush`) e depois marca o novo, para o índice único não acusar dois preferidos no meio.
- **Corrida de termos:** dois usuários criando o mesmo termo ao mesmo tempo. O `uq_termos_termo` decide; o `IntegrityError` vira o mesmo 409, sem detalhes do banco.

## 7. Telas no Streamlit (T4)

A UI só consome a API. Depois de mudar: `docker compose up -d --build ui`.
- **Tela do relato:**
  - mostra os conceitos como etiquetas (termo preferido);
  - se o usuário é o autor, pode adicionar (caixa de busca que usa a rota 2) e remover.
- **Página "Conceitos":**
  - busca por termo (rota 2);
  - criar conceito (preferido, sinônimos separados por vírgula, descrição), com o aviso "Conceitos são vistos por todos os usuários";
  - no detalhe: termos, quem criou e, se `pode_editar`, adicionar e remover sinônimo, trocar o preferido, editar a descrição e excluir;
  - "Relatos com este conceito" (rota 9).
- **Busca por termo** na lista de relatos: um campo "Termo" que usa a rota 10 e mostra "Conceito encontrado: Lentidão (demora, travando...)".

## 8. Subtarefas

Cada uma com testes e a suíte inteira verde (hoje 375). Nenhuma dependência nova.

### 5.1 Modelo e migração
- **Arquivos:** `modules/taxonomia/__init__.py`, `models.py`, a migração, `migrations/env.py`, testes.
- **Testes:**
  - esquema igual a `Base.metadata`, inclusive a coluna gerada (se o comparador não lidar com ela, comparar à parte e justificar);
  - ciclo `downgrade base` / `upgrade head`;
  - `uq_termos_termo` recusa "Lentidão" depois de "lentidao" e "LENTIDÃO";
  - dois preferidos no mesmo conceito são recusados pelo banco;
  - excluir relato apaga as ligações;
  - excluir conceito em uso é recusado pela FK.

### 5.2 Serviço
- **Arquivos:** `modules/taxonomia/service.py`, `schemas.py`, testes.
- **Testes:**
  - normalização (espaços, NFKC; grafia original preservada);
  - criar com sinônimos;
  - termo de outro conceito → erro que identifica o conceito;
  - sinônimo repetido na mesma lista → erro;
  - trocar preferido (o antigo vira sinônimo; sempre exatamente um);
  - não remove o preferido;
  - limites de termos e de conceitos por relato;
  - permissões da seção 4 (criador, admin, outro usuário);
  - excluir conceito em uso → erro;
  - `LIKE` com `%` e `_` na busca trata os dois como texto literal.

### 5.3 Rotas
- **Arquivos:** `modules/taxonomia/router.py`, `knowledge_hub/main.py`, testes.
- **Testes:**
  - rotas 1 a 13 com os códigos da tabela;
  - **busca por sinônimo**: rota 10 com "demora", "Demora" e "demóra" devolve o mesmo que a rota 9;
  - **vazamento:** relato privado de A ligado a um conceito não aparece para B nas rotas 9 e 10, e a rota 11 do relato dá 404 para B;
  - relato `colecao` aparece para membro e não para não membro (a condição da fase 3 continua valendo);
  - B não liga conceito em relato público de A (403), e em privado de A recebe 404;
  - nenhuma resposta tem contagem de relatos nem e-mail;
  - campo extra (`criado_por`, `autor_id`) → 422;
  - 409 de corrida de termo sem detalhes do banco;
  - a suíte de relatos e coleções continua passando sem mudança.

### 5.4 Telas
- **Arquivos:** `knowledge_hub_ui/client.py`, `app.py`, testes do cliente.
- **Testes:** o cliente chama as rotas e trata 403, 404 e 409. A verificação visual fica com o usuário.

### Aceitação da fase (Opus)
- Suíte completa verde, sem skips; quatro serviços saudáveis; migração aplicada no banco principal sem perder dados.
- Roteiro `curl` com contas de teste:
  - criar "Lentidão" com "demora" e "travando";
  - ligar a um relato privado e a um público;
  - buscar "DEMORA" com outra conta: só o público aparece.
- Com os relatos fictícios, o usuário cria pela tela conceitos para alguns temas repetidos (ex.: "Lentidão", "Login", "Exportação"), liga relatos de Ana e Bruno e confere a busca por sinônimo.

## 9. Riscos

1. **Informação sensível em nome de conceito:** conceitos são públicos. Mitigação: aviso na tela, descrição curta e regra documentada. Moderação fica para depois.
2. **Vazamento pela taxonomia:**
   - toda lista de relatos passa pela política no SQL;
   - nenhuma contagem é exposta;
   - o único sinal indireto é o 409 "Conceito em uso" ao excluir, que diz que *algum* relato usa o conceito, sem dizer qual. Aceito (T3).
3. **Termo ambíguo** (a mesma palavra com dois sentidos, como "banco"): a unicidade obriga a escolher um conceito. É o critério do plano. Quem precisar distingue com termos compostos ("banco de dados").
4. **Taxonomia plana** pode ficar grande e repetitiva. A busca por termo e o 409, que aponta o conceito existente, reduzem duplicatas. Hierarquia e mesclagem podem vir depois sem quebrar o modelo.
5. **Collation:** `_ai_ci` iguala acentos e caixa para busca e unicidade. "Pão" e "pao" são o mesmo termo, o que é o comportamento desejado aqui.

## 10. Decisões

Adotada a opção em negrito em todas. T1, T2 e T4 foram decididas pelo usuário em 2026-12-09; T3 e T5 foram assumidas pelo Opus.

1. **T1, quem edita um conceito:** **quem o criou ou um admin** vs qualquer usuário autenticado (mais colaborativo, mais sujeito a bagunça) vs só admin (curadoria central; ninguém mais cria).
2. **T2, quem liga conceitos a um relato:** **só o autor do relato** (coerente com "só o autor altera o relato") vs qualquer pessoa que enxergue o relato (mais colaborativo; quem lê passa a mudar a classificação do relato alheio).
3. **T3, excluir conceito em uso:** **recusar com 409** (nada some do relato alheio sem o autor saber) vs apagar as ligações junto.
4. **T4, telas nesta fase:** **sim, telas mínimas** (a busca por sinônimo é algo para ver funcionando; as fases 2 e 3 tiveram telas) vs só API, com as telas na fase 10.
5. **T5, carga inicial de conceitos:** **nenhuma**; os conceitos são criados pelos usuários vs um arquivo de exemplo com conceitos para os temas dos relatos fictícios.
