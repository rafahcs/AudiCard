# Especificação da Fase 3: Coleções

Status: **aprovada em 2026-12-04; o usuário mandou executar sem objeção, e as decisões K1 a K3 seguem a recomendação (seção 11)** · Autor: Opus · Implementação: Sonnet
Base: CLAUDE.md (regras 2, 3, 4 e 7; Segurança), ADR 0002 (visibilidade `colecao`), `docs/specs/fase-2-relatos.md` (política de acesso, seção 3), `docs/PLANO.md` (fase 3: "Sem duplicação de relato; coleção não expõe relato privado").

As decisões da seção 11 estão fechadas conforme a recomendação: membros entram sem aceite, qualquer membro adiciona relatos que enxerga (só o autor amplia a visibilidade de um relato `colecao`) e o tipo da coleção é imutável.

## 1. Objetivo e fora do escopo

### Entrega
- Módulo `knowledge_hub/modules/colecoes/` (`models`, `schemas`, `service`, `router`).
- Coleções **pessoais** (só o dono) e **coletivas** (dono e membros), com vínculo N:N entre relato e coleção sem duplicar o relato (regras 2 e 3).
- Visibilidade `colecao` passa a valer: o relato é visto pelo autor e pelos membros das coleções coletivas que o contêm (regra 7), por meio do ponto de extensão da política central.
- Migração Alembic `0004`.
- Telas de coleções no Streamlit (mesma linha da 2.4).

### Fora do escopo
- Convites com aceite, papéis além de dono e membro, transferência de dono (K1).
- Conversão entre pessoal e coletiva (K3).
- Ordenação manual, subcoleções, coleções públicas ou "seguir" coleção.
- Relacionamentos entre relatos (fase 8). Coleções não criam relacionamento (regra 4).
- Tokens de API (fase 1b).

## 2. Regras de negócio

1. **Dono:** quem cria a coleção. É único, também consta como membro (`papel='dono'`) e não pode sair; para encerrar, exclui a coleção.
2. **Pessoal:** só o dono é membro; adicionar membro → 409.
3. **Coletiva:** o dono adiciona membros por e-mail, sem aceite (K1). Qualquer membro pode sair. O dono remove qualquer membro.
4. **Quem adiciona relatos:** qualquer membro pode adicionar um relato que **ele próprio enxerga** (K2). Relato não visível → 404, como na fase 2.
5. **Quem amplia a visibilidade:** só o **autor** pode colocar um relato seu de visibilidade `colecao` numa coleção coletiva. Se outro membro tentar → 403. Sem isso, um membro que enxerga o relato por uma coleção poderia expô-lo a outra coleção sem que o autor decidisse.
6. **Relato `privado` numa coleção** (inclusive coletiva) continua visível só ao autor (ADR 0002, consequência). **Relato `publico`** numa coleção é visto por todos, como já era.
7. **Remover um relato da coleção:** o dono da coleção ou quem o adicionou.
8. **Saída ou remoção de membro:** os vínculos que ele adicionou naquela coleção são apagados na mesma transação. Assim, os relatos `colecao` dele deixam de ser vistos pelos membros que ficaram.
9. **Sem duplicação:** um relato aparece no máximo uma vez por coleção (chave primária composta). Adicionar de novo é idempotente (204).
10. **Exclusões:** excluir a coleção apaga membros e vínculos, nunca os relatos. Excluir um relato apaga seus vínculos (cascata, R2 da fase 2).
11. **Nada revela o que o usuário não enxerga:** coleção da qual não é membro → 404, igual à inexistente. A lista de relatos de uma coleção traz só os visíveis ao usuário, sem contagem total, para não revelar quantos relatos ocultos existem.

## 3. Modelo de dados

Convenções das fases 1 e 2 (InnoDB, `utf8mb4_0900_ai_ci`, `NAMING_CONVENTION`, `UTCDateTime`).

### 3.1 `colecoes`
| Coluna | Tipo | Nulo | Observação |
|---|---|---|---|
| `id` | `BIGINT UNSIGNED AUTO_INCREMENT` | não | PK |
| `dono_id` | `BIGINT UNSIGNED` | não | FK → `usuarios.id`, `RESTRICT` |
| `nome` | `VARCHAR(120)` | não | 1 a 120, aparado; único por dono: `uq_colecoes_dono_id` em (`dono_id`, `nome`), sem distinção de caixa pela collation |
| `descricao` | `VARCHAR(2000)` | sim | |
| `tipo` | `VARCHAR(10)` | não | `'pessoal'` ou `'coletiva'`; `CHECK` `ck_colecoes_tipo`; imutável (K3) |
| `criado_em`, `atualizado_em` | `DATETIME(6)` | não | |

### 3.2 `colecao_membros`
| Coluna | Tipo | Nulo | Observação |
|---|---|---|---|
| `colecao_id` | `BIGINT UNSIGNED` | não | PK composta; FK → `colecoes.id`, `ON DELETE CASCADE` |
| `usuario_id` | `BIGINT UNSIGNED` | não | PK composta; FK → `usuarios.id`, `RESTRICT` |
| `papel` | `VARCHAR(10)` | não | `'dono'` ou `'membro'`; `CHECK` `ck_colecao_membros_papel` |
| `adicionado_em` | `DATETIME(6)` | não | |

Índice `ix_colecao_membros_usuario_id` em (`usuario_id`, `colecao_id`): "minhas coleções" e a subconsulta de visibilidade.

### 3.3 `colecao_relatos`
| Coluna | Tipo | Nulo | Observação |
|---|---|---|---|
| `colecao_id` | `BIGINT UNSIGNED` | não | PK composta; FK → `colecoes.id`, `ON DELETE CASCADE` |
| `relato_id` | `BIGINT UNSIGNED` | não | PK composta; FK → `relatos.id`, `ON DELETE CASCADE` |
| `adicionado_por` | `BIGINT UNSIGNED` | não | FK → `usuarios.id`, `RESTRICT` |
| `adicionado_em` | `DATETIME(6)` | não | |

Índice `ix_colecao_relatos_relato_id` em (`relato_id`, `colecao_id`): usado pela condição de visibilidade, que parte do relato.

A FK de `colecao_relatos` para `relatos` é uma referência de banco entre módulos, como a de `relatos` para `usuarios`; o código do módulo de coleções continua sem consultar a tabela `relatos` (seção 4.3).

## 4. Visibilidade `colecao` na política central

### 4.1 Condição
Um relato com `visibilidade = 'colecao'` é visível ao usuário U se existir um vínculo `cr` em `colecao_relatos` tal que:
1. a coleção de `cr` é **coletiva**;
2. U é membro dela;
3. `cr.adicionado_por` é o **autor do relato** (regra 5, defesa em profundidade além do 403 no serviço);
4. o autor do relato **ainda é membro** dela (defesa em profundidade além da regra 8).

A condição completa passa a ser: `autor = U OR visibilidade = 'publico' OR (visibilidade = 'colecao' AND EXISTS (...))`.

### 4.2 Ponto de extensão, sem dependência invertida
`core` não importa módulos. Por isso:
- `core/acesso.py` ganha `registrar_condicao_compartilhamento(fn)`, onde `fn(usuario_id, relato_id_col, autor_col) -> ColumnElement[bool]` devolve o `EXISTS`. Só um registro é aceito; registrar de novo levanta erro.
- `condicao_relato_visivel` acrescenta o termo da seção 4.1 **somente se** houver função registrada. Sem registro, o comportamento é o da fase 2 (só o autor vê `colecao`): a falha é **fechada**, nunca expõe a mais.
- O módulo de coleções expõe `condicao_compartilhado(...)` em `service.py`, e `create_app()` faz o registro. Toda entrada futura que consulte relatos (o worker na fase 6, scripts na fase 4) deve registrar também; um teste verifica que `create_app()` registra.
- A assinatura de `condicao_relato_visivel` não muda; o módulo de relatos não muda nas suas consultas.

### 4.3 Fronteiras entre módulos
- **Coleções → relatos:** para adicionar um vínculo, o serviço de coleções chama `relatos.service.obter(db, usuario_id, relato_id)` (que já aplica a visibilidade) e lê o autor e a visibilidade do resultado. Não consulta a tabela `relatos`.
- **Relatos de uma coleção:** `relatos.service.listar` ganha o parâmetro `restrito_a: Select | None`, uma subconsulta de ids de relato. O serviço de coleções fornece `select(colecao_relatos.relato_id).where(colecao_id = :id)`, e o de relatos aplica `Relato.id.in_(restrito_a)` junto com a condição de visibilidade. Cada módulo escreve SQL só sobre as próprias tabelas.
- **Membros por e-mail:** função nova `identidade.service.id_por_email(db, email) -> int | None` (normaliza o e-mail; usuário `sistema` ou inativo → `None`). Os nomes continuam vindo de `nomes_por_ids`.

## 5. Contratos da API

Prefixo `/api/v1`; todas exigem `usuario_atual`. Erros no formato das fases anteriores.

### 5.1 Schemas
```
ColecaoCriarIn   { nome: str(1..120), descricao: str(0..2000) | None = None, tipo: "pessoal"|"coletiva" }  # extra="forbid"
ColecaoAlterarIn { nome?, descricao? }                       # parcial; tipo e dono não são alteráveis; corpo vazio → 422
ColecaoOut       { id, nome, descricao, tipo, dono: AutorOut, meu_papel: "dono"|"membro", criado_em, atualizado_em }
MembroIn         { email: str }                              # extra="forbid"
MembroOut        { usuario: AutorOut, papel, adicionado_em }  # sem e-mail
VinculoIn        { relato_id: int }                          # extra="forbid"
```
A lista de relatos de uma coleção usa o `PaginaRelatosOut` da fase 2.

### 5.2 Rotas

| # | Método e caminho | Quem | Resposta | Erros |
|---|---|---|---|---|
| 1 | `POST /colecoes` | qualquer usuário | 201 `ColecaoOut` | 409 nome repetido do mesmo dono; 422 |
| 2 | `GET /colecoes` | — | 200 `list[ColecaoOut]` das coleções em que é membro, por `nome` | — |
| 3 | `GET /colecoes/{id}` | membro | 200 `ColecaoOut` | 404 (inexistente ou não membro, mesma resposta) |
| 4 | `PATCH /colecoes/{id}` | dono | 200 `ColecaoOut` | 403 membro; 404; 409; 422 |
| 5 | `DELETE /colecoes/{id}` | dono | 204 | 403; 404 |
| 6 | `GET /colecoes/{id}/membros` | membro | 200 `list[MembroOut]` | 404 |
| 7 | `POST /colecoes/{id}/membros` | dono | 201 `MembroOut` | 403; 404 coleção; 404 "Usuário não encontrado."; 409 pessoal ou já membro; 422 |
| 8 | `DELETE /colecoes/{id}/membros/{usuario_id}` | dono (qualquer membro) ou o próprio membro (sair) | 204 | 403; 404; 409 remover o dono |
| 9 | `GET /colecoes/{id}/relatos` | membro | 200 `PaginaRelatosOut` (`limite`, `antes_de_id`) | 404 |
| 10 | `POST /colecoes/{id}/relatos` | membro | 204 (idempotente) | 403 regra 5; 404 coleção ou relato não visível |
| 11 | `DELETE /colecoes/{id}/relatos/{relato_id}` | dono ou quem adicionou | 204 | 403; 404 vínculo inexistente ou relato não visível |

Rota extra no módulo de relatos, para a UI mostrar "está nas coleções": `GET /api/v1/relatos/{id}/colecoes` → 200 `list[{id, nome}]`, só das coleções em que o usuário é membro. Relato não visível → 404. Implementada no router de coleções (o caminho fica sob `/relatos`, mas a consulta é do módulo de coleções, depois de `relatos.service.obter`).

## 6. Matriz de acesso (testes obrigatórios)

Usuários: **A** (autor dos relatos), **B** (membro da coleção coletiva X), **C** (não membro), **D** (admin, não membro). X é coletiva de dono A, com B como membro; P é a coleção pessoal de A. Relatos de A: `priv`, `col` e `pub`, nas visibilidades correspondentes.

| Situação | A | B | C | D |
|---|---|---|---|---|
| `col` em X, adicionado por A | vê | **vê** | não | não |
| `priv` em X, adicionado por A | vê | não | não | não |
| `pub` em X | vê | vê | vê | vê |
| `col` só em P (pessoal) | vê | não | não | não |
| `col` em X, depois A muda para `privado` | vê | **deixa de ver** | não | não |
| `col` em X, depois B é removido de X | vê | **deixa de ver** | não | não |
| `col` em X, depois X é excluída | vê | deixa de ver | não | não |
| `col` em X, depois o relato é excluído | — | vínculo some | — | — |

Também testar:
- **regra 5:** B enxerga `col` por X, cria a coleção coletiva Y com C e tenta adicionar `col` em Y → 403; C continua sem ver;
- **defesa em profundidade:** vínculo inserido direto no banco com `adicionado_por = B` não expõe `col` a ninguém; autor removido de X por inserção direta (sem passar pelo serviço) também não;
- **regra 8:** A é membro (não dono) de uma coleção Z de outro dono, adiciona `col` e sai de Z: os membros de Z deixam de ver `col` e o vínculo some;
- **sem duplicação:** adicionar duas vezes → uma linha; o relato não é copiado;
- **lista de X para B:** não traz `priv`, e nenhum número revela que há itens ocultos;
- **C e D:** recebem 404 idêntico ao de coleção inexistente em todas as rotas de X;
- **detalhe de relato** (fase 2) e **lista geral** (`escopo=todos`) de B passam a incluir `col`, porque a política é central;
- **teste de consulta:** com o SQL capturado, a lista de X feita por B não traz do banco a linha de `priv`;
- **registro:** `create_app()` registra a condição; sem registro, `col` só é visto por A (falha fechada).

## 7. Telas no Streamlit

Mesmos cuidados da 2.4: só a API decide permissões; nenhuma credencial em log.

- **Coleções** (nova seção no menu): lista das minhas coleções com o tipo e o meu papel; criar coleção.
- **Coleção aberta:** relatos visíveis (com "carregar mais"); remover vínculo quando a API permitir; para o dono, renomear, excluir (com confirmação) e gerenciar membros (adicionar por e-mail, remover); para o membro, "Sair da coleção".
- **No relato aberto:** "Está nas coleções: ..." e "Adicionar à coleção" (escolhe entre as coleções do usuário). Mensagens de erro da API exibidas como vieram (por exemplo, o 403 da regra 5).
- O aviso da visibilidade `colecao` no formulário muda para: "Coleção: você e os membros das coleções coletivas em que você colocar este relato."

## 8. Migração Alembic `0004`

`migrations/versions/0004_colecoes.py`, `down_revision = "0003"`: cria `colecoes`, `colecao_membros` e `colecao_relatos`, nessa ordem, com os nomes da seção 3. `downgrade()` remove na ordem inversa. Teste: esquema igual a `Base.metadata`; ciclo `downgrade base` / `upgrade head`; excluir um relato apaga seus vínculos; excluir uma coleção apaga membros e vínculos e mantém os relatos.

## 9. Subtarefas

Cada uma entrega código e testes e só avança com a suíte inteira verde. Testes em `tests/colecoes/`. Nenhuma dependência nova.

### 3.1 Modelos e migração 0004
- **Arquivos:** `modules/colecoes/__init__.py`, `models.py`, `migrations/versions/0004_colecoes.py`, `migrations/env.py`, `tests/test_migrations.py`.
- **Testes:** seção 8; `CHECK` de tipo e papel; PK composta impede duplicação; nome repetido do mesmo dono rejeitado (também com caixa diferente); o mesmo nome em donos diferentes é aceito.

### 3.2 Extensão da política e serviço
- **Arquivos:** `core/acesso.py` (registro), `modules/colecoes/schemas.py`, `service.py`; `modules/relatos/service.py` (só `restrito_a`); `modules/identidade/service.py` (só `id_por_email`); `tests/test_acesso.py`, `tests/colecoes/test_service.py`.
- **Comportamento:** seções 2 e 4. O serviço só faz `flush`; o commit é da rota.
- **Testes:** regras 1 a 11; registro único e falha fechada; `restrito_a` combinado com a visibilidade.

### 3.3 Rotas e matriz
- **Arquivos:** `modules/colecoes/router.py`, `main.py` (router e registro), `tests/colecoes/test_api.py`, `tests/colecoes/test_matriz_colecoes.py`.
- **Testes:** seção 5 completa; matriz e testes extras da seção 6; campo extra (`dono_id`, `adicionado_por`, `tipo` no PATCH) → 422 sem eco; nenhuma resposta traz e-mail de outro usuário; a matriz da fase 2 continua verde.
- **Aceitação:** roteiro `curl`: A cria X coletiva e adiciona B; A cria `col` e o coloca em X; B vê `col` na lista geral e na lista de X; C recebe 404 em `col` e em X; A remove B; B deixa de ver `col`. Apagar os dados de teste ao final.

### 3.4 Telas no Streamlit
- **Arquivos:** `knowledge_hub_ui/app.py`, `client.py`, `tests/test_ui.py`.
- **Testes:** funções novas do `client.py` com `httpx.MockTransport` (sucesso, 403, 404, erro de rede sem exceção).
- **Aceitação:** `docker compose up -d --build ui` (a UI não usa volume) e verificação visual pelo usuário com o roteiro do relatório.

## 10. Riscos

1. **Vazamento por coleção** (risco nº 1 do plano, agora com mais caminhos): mitigado pela condição única na política central, pelas defesas em profundidade (regras 5 e 8 também no SQL) e pela matriz da seção 6.
2. **Entrada que esquece o registro** (worker, scripts): falha fechada, ou seja, menos resultados e nunca mais; o teste de `create_app()` cobre a API, e as fases 4 e 6 terão o próprio teste.
3. **Custo do `EXISTS`** em cada consulta de relatos: coberto pelos índices `ix_colecao_relatos_relato_id` e `ix_colecao_membros_usuario_id`; adequado à escala prevista (risco 2 do plano).
4. **Adicionar membro por e-mail revela se a conta existe** ao dono da coleção. Aceitável, já que o cadastro aberto revela o mesmo (ADR 0004).
5. **Membro adicionado sem aceite** pode receber coleções indesejadas; pode sair a qualquer momento (K1).
6. **Fase 2 ainda sem a verificação visual** da 2.4: as telas da 3.4 se apoiam nela, e convém fechá-la antes da 3.4.

## 11. Decisões pendentes

Recomendação em negrito. K1 a K3 mudam o que o usuário vê; peço a decisão do usuário. As demais escolhas desta especificação (membro por e-mail, dono único sem transferência, nome único por dono, adição idempotente, vínculos apagados quando o membro sai) o Opus assume, salvo objeção.

1. **K1, entrada de membros:** **o dono adiciona direto, sem aceite**; o membro pode sair quando quiser (simples para os testes) vs convite que o usuário precisa aceitar (mais uma tabela, rotas e tela).
2. **K2, quem adiciona relatos a uma coleção coletiva:** **qualquer membro, com relatos que ele enxerga; só o autor amplia a visibilidade de um relato `colecao`** vs só o dono da coleção adiciona.
3. **K3, mudar o tipo da coleção:** **imutável** (para compartilhar, cria-se uma coletiva) vs permitir pessoal → coletiva (os relatos `colecao` já vinculados passariam a ser vistos pelos membros que entrarem).
