# Especificação da Fase 2: Relatos

Status: **aprovada em 2026-12-04; o usuário mandou executar sem objeção, e as decisões R1 a R5 seguem a recomendação (seção 10)** · Autor: Opus · Implementação: Sonnet
Base: CLAUDE.md (regras 1, 2, 6, 7 e Segurança), ADR 0002 (visibilidade), ADR 0004 e `docs/specs/fase-1-identidade.md` (seções 4, 12 e 12.4), `docs/PLANO.md` (fase 2: "Campo de autor do cliente ignorado/rejeitado; matriz de acesso testada").

As decisões da seção 10 estão fechadas conforme a recomendação: privado por padrão, exclusão definitiva, `metadados` JSON, tela mínima no Streamlit e `colecao` tratada como `privado` até a fase 3.

## 1. Objetivo e fora do escopo

### Entrega
- Módulo `knowledge_hub/modules/relatos/` (`models`, `schemas`, `service`, `router`).
- **Política de acesso central** em `knowledge_hub/core/acesso.py`: a única fonte da regra "quem vê qual relato" e "quem altera qual relato", aplicada **dentro do SQL**.
- CRUD de relatos com autor vindo sempre de `usuario_atual` (regra 1).
- Visibilidade `privado`, `colecao` e `publico` (regra 7), com matriz de acesso testada.
- Migração Alembic `0003`.
- Tela mínima no Streamlit (cadastro, login, meus relatos, relatos públicos, criar, editar, excluir), adiantando parte da fase 10 para os testes com usuários (R4).

### Fora do escopo (fica para depois)
- Coleções e a visibilidade efetiva de `colecao` para membros (fase 3). Nesta fase, `colecao` se comporta como `privado` (R5).
- Migração dos JSON (fase 4), taxonomia (fase 5), embeddings e busca (fases 6 e 7), sugestões e relacionamentos (fase 8).
- Busca textual (`FULLTEXT` entra na fase 7). Aqui só há filtros simples.
- Criação de relatos por token de API (fase 1b; o código já distingue a `fonte` para quando ela chegar).
- Histórico de versões, anexos, comentários, edição colaborativa.

## 2. Modelo de dados

Convenções da fase 1: InnoDB, `utf8mb4`, `utf8mb4_0900_ai_ci`, nomes de `NAMING_CONVENTION`, datas com `UTCDateTime`, tabelas e colunas em português.

### 2.1 `relatos`

| Coluna | Tipo MySQL | Nulo | Observação |
|---|---|---|---|
| `id` | `BIGINT UNSIGNED AUTO_INCREMENT` | não | PK |
| `autor_id` | `BIGINT UNSIGNED` | não | FK `fk_relatos_autor_id_usuarios` → `usuarios.id`, `ON DELETE RESTRICT` (usuários são desativados, não apagados). Definido pelo backend |
| `titulo` | `VARCHAR(200)` | não | 1 a 200 caracteres, sem espaços nas pontas |
| `conteudo` | `MEDIUMTEXT` | não | 1 a 50.000 caracteres (os JSON atuais têm até ~900; `TEXT` não comporta 50.000 caracteres de 4 bytes) |
| `visibilidade` | `VARCHAR(10)` | não | `'privado'` (padrão, R1), `'colecao'` ou `'publico'`; `CHECK` `ck_relatos_visibilidade` |
| `fonte` | `VARCHAR(12)` | não | `'manual'` (JWT), `'integracao'` (token de API, fase 1b) ou `'migracao'` (fase 4); `CHECK` `ck_relatos_fonte`. Definida pelo backend, nunca pelo cliente |
| `ocorrido_em` | `DATETIME(6)` | sim | quando o fato relatado aconteceu (campo `data` dos JSON); distinto de `criado_em` |
| `metadados` | `JSON` | sim | pares chave-valor livres da origem (R3). Validados pelo schema; não pesquisáveis nesta fase |
| `criado_em` | `DATETIME(6)` | não | |
| `atualizado_em` | `DATETIME(6)` | não | |

Índices:
- `ix_relatos_autor_id_id` em (`autor_id`, `id`): "meus relatos" em ordem decrescente de `id` e exigido pela FK.
- `ix_relatos_visibilidade_id` em (`visibilidade`, `id`): listagem de públicos.

Exclusão definitiva (R2): `DELETE` remove a linha. As tabelas das fases 3, 6 e 8 que apontarem para `relatos.id` usarão `ON DELETE CASCADE`, para que nada de um relato excluído sobreviva (vínculos com coleções, vetores, sugestões).

### 2.2 Sem coluna de autor vinda do cliente
Nenhum schema de entrada tem `autor_id`, `fonte`, `criado_em` ou `atualizado_em`; todos usam `extra="forbid"`, então enviá-los gera 422 (critério do PLANO.md).

## 3. Política de acesso central (`core/acesso.py`)

É o ponto mais importante da fase: todas as consultas de relatos, desta e das próximas fases (coleções, busca, sugestões), passam por aqui.

### 3.1 Contrato
```python
def condicao_relato_visivel(usuario_id: int, *, relato_id_col, autor_col, visibilidade_col) -> ColumnElement[bool]
def pode_alterar_relato(usuario_id: int, autor_id: int) -> bool
```
- `condicao_relato_visivel` devolve uma expressão SQL para entrar no `WHERE`. Recebe as colunas como parâmetros para que `core` não importe modelos de módulos.
- Regra nesta fase: `autor = :usuario_id OR visibilidade = 'publico'`. `colecao` só é vista pelo autor até a fase 3 (R5).
- **Ponto de extensão da fase 3:** a fase 3 acrescenta à condição o termo `OR (visibilidade = 'colecao' AND EXISTS (<relato em coleção coletiva da qual o usuário é membro>))`, com a subconsulta fornecida pelo serviço de coleções. A assinatura acima não muda.
- `pode_alterar_relato`: só o autor edita e exclui. O papel `admin` **não** dá acesso a relato privado alheio, nem para ler nem para alterar (ADR 0004).
- Usuário de `sistema` (legado) nunca autentica, então nunca chega aqui como `usuario_id`.

### 3.2 Regras de uso (vinculantes para todas as fases)
1. Toda leitura de relato (lista, detalhe e, nas próximas fases, coleções, busca e sugestões) aplica `condicao_relato_visivel` **na própria consulta**. É proibido carregar relatos e filtrar em Python.
2. Detalhe de relato não visível → **404**, a mesma resposta de relato inexistente (não revela existência).
3. Alteração ou exclusão: o relato é buscado já com a condição de visibilidade. Não visível → 404; visível mas de outro autor → 403 "Acesso negado.".
4. Nenhuma rota recebe do cliente quem é o usuário; o `usuario_id` vem sempre de `UsuarioAutenticado.id`.

## 4. Contratos da API

Prefixo `/api/v1`. Todas as rotas exigem `usuario_atual` (JWT nesta fase). Erros no formato da fase 1 (`{"detail": ...}`; 422 sem eco da entrada).

### 4.1 Schemas (Pydantic v2)
```
RelatoCriarIn    { titulo: str(1..200), conteudo: str(1..50000),
                   visibilidade: "privado"|"colecao"|"publico" = "privado",
                   ocorrido_em: AwareDatetime | None = None,
                   metadados: dict[str, str|int|float|bool|None] | None = None }   # extra="forbid"
RelatoAlterarIn  { titulo?, conteudo?, visibilidade?, ocorrido_em?, metadados? }   # parcial; extra="forbid"; corpo vazio → 422
AutorOut         { id: int, nome: str }                                             # sem e-mail
RelatoOut        { id, autor: AutorOut, titulo, conteudo, visibilidade, fonte,
                   ocorrido_em, metadados, criado_em, atualizado_em, pode_alterar: bool }
RelatoResumoOut  { id, autor: AutorOut, titulo, trecho: str (até 280 caracteres do conteúdo),
                   visibilidade, criado_em, atualizado_em }
PaginaRelatosOut { itens: list[RelatoResumoOut], proximo_antes_de_id: int | None }
```
Limites de `metadados`: até 30 chaves; chave de 1 a 50 caracteres (`[A-Za-z0-9_]`); texto até 1.000 caracteres; JSON serializado até 16 KB. Fora disso → 422.

Em `RelatoAlterarIn`, enviar `ocorrido_em` ou `metadados` como `null` limpa o campo; omitir mantém.

### 4.2 Rotas

| # | Método e caminho | Corpo e resposta | Erros |
|---|---|---|---|
| 1 | `POST /api/v1/relatos` | `RelatoCriarIn` → 201 `RelatoOut` | 401; 422 (inclusive `autor_id` ou `fonte` no corpo) |
| 2 | `GET /api/v1/relatos` | → 200 `PaginaRelatosOut` | 401; 422 |
| 3 | `GET /api/v1/relatos/{id}` | → 200 `RelatoOut` | 401; 404 (inexistente ou não visível, mesma resposta) |
| 4 | `PATCH /api/v1/relatos/{id}` | `RelatoAlterarIn` → 200 `RelatoOut` | 401; 403 (visível, de outro autor); 404; 422 |
| 5 | `DELETE /api/v1/relatos/{id}` | → 204 | 401; 403; 404 |

Parâmetros da rota 2 (todos opcionais):
- `escopo`: `meus` (só os do usuário) ou `todos` (padrão: todos os visíveis).
- `visibilidade`: filtra por um dos três valores, sempre **dentro** do conjunto visível.
- `limite`: 1 a 100, padrão 20.
- `antes_de_id`: paginação por chave; devolve relatos com `id` menor, em ordem decrescente de `id`. `proximo_antes_de_id` é o menor `id` da página, ou `null` quando não há mais.

A lista e o detalhe trazem o nome do autor. O módulo de relatos não lê a tabela `usuarios`: chama uma função nova do serviço de identidade, `nomes_por_ids(db, ids) -> dict[int, str]`, numa única consulta por página.

## 5. Matriz de acesso (testes obrigatórios)

Usuários: **A** (autor), **B** (outro usuário comum), **D** (administrador, criado por fixture). Para cada visibilidade de um relato de A:

| Visibilidade | Quem | Lista (`todos`) | Detalhe | Alterar | Excluir |
|---|---|---|---|---|---|
| `privado` | A | aparece | 200 | 200 | 204 |
| `privado` | B | não aparece | 404 | 404 | 404 |
| `privado` | D (admin) | não aparece | 404 | 404 | 404 |
| `colecao` | A | aparece | 200 | 200 | 204 |
| `colecao` | B | não aparece | 404 | 404 | 404 |
| `colecao` | D (admin) | não aparece | 404 | 404 | 404 |
| `publico` | A | aparece | 200 | 200 | 204 |
| `publico` | B | aparece | 200 | 403 | 403 |
| `publico` | D (admin) | aparece | 200 | 403 | 403 |
| qualquer | sem token | 401 | 401 | 401 | 401 |

Além da matriz:
- os corpos de 404 para "inexistente" e "privado de outro" são idênticos;
- o filtro `visibilidade=privado` feito por B não devolve relatos de A;
- `escopo=meus` nunca traz relatos de outro autor;
- mudar a visibilidade de `publico` para `privado` tira o relato da lista de B imediatamente;
- **teste de consulta**: com o log de SQL do SQLAlchemy capturado, a listagem de B sobre uma base com relatos privados de A não traz nenhuma linha de A do banco (prova de que o filtro está no SQL, e não em Python).

## 6. Tela mínima no Streamlit (R4)

Arquivos em `knowledge_hub_ui/`; a UI só consome a API REST (CLAUDE.md) e **nenhuma permissão é decidida na UI**: botões de editar e excluir aparecem conforme `pode_alterar`, mas quem decide é a API.

- **Entrar / Cadastrar:** formulários que chamam `POST /api/v1/auth/login` e `/auth/cadastro`. O JWT fica só em `st.session_state` (nunca em disco, URL ou log). 401 em qualquer chamada volta à tela de login; mensagens da API exibidas como vieram.
- **Meus relatos** (`escopo=meus`) e **Explorar** (`escopo=todos`), com paginação "carregar mais" e filtro de visibilidade.
- **Novo relato / Editar:** título, conteúdo, visibilidade (com a nota: "Coleção: por enquanto só você vê; membros de coleções passam a ver quando as coleções existirem"), data do ocorrido opcional. Metadados não são editáveis na UI nesta fase (só exibidos).
- **Excluir** com confirmação.
- `client.py` ganha funções finas por rota, com o mesmo cuidado atual: nenhuma exceção propagada, nenhuma credencial em log, `API_TIMEOUT` respeitado.

## 7. Migração Alembic `0003`

`migrations/versions/0003_relatos.py`, `down_revision = "0002"`. Só a tabela `relatos`, escrita à mão, com os nomes da seção 2. `downgrade()` remove a tabela (perde os relatos; aceito em dev e dito no docstring). Teste: esquema real igual a `Base.metadata`; ciclo `downgrade base` / `upgrade head`.

## 8. Subtarefas

Cada uma entrega código e testes e só avança com a suíte inteira verde. Testes em `tests/relatos/` (com `__init__.py`). Nenhuma dependência nova.

### 2.0 Ajuste do ambiente de testes
- **Problema:** a imagem `dev` copia `tests/` no build, então é preciso reconstruir a imagem antes de cada `pytest` (pendência da 1a).
- **Entrega:** no serviço `api`, montar `./knowledge_hub`, `./tests` e `./migrations` como volumes **somente leitura** (o alvo `runtime` do worker não muda). Atualizar o comando da seção Comandos do CLAUDE.md só se mudar.
- **Aceitação:** alterar um teste e rodar `docker compose run --rm api pytest -q` sem rebuild reflete a mudança; suíte verde.

### 2.1 Política de acesso, modelo e migração 0003
- **Arquivos:** `core/acesso.py`, `modules/relatos/__init__.py`, `models.py`, `migrations/versions/0003_relatos.py`, `migrations/env.py`, `tests/test_acesso.py`, `tests/test_migrations.py`.
- **Testes:** `condicao_relato_visivel` aplicada a um `select` devolve só o permitido nos três casos de visibilidade; `pode_alterar_relato`; migração conforme seção 7; `CHECK` de visibilidade e fonte rejeitam valores fora da lista; FK rejeita autor inexistente.

### 2.2 Serviço e schemas
- **Arquivos:** `modules/relatos/schemas.py`, `service.py`; `modules/identidade/service.py` (só `nomes_por_ids`); `tests/relatos/test_service.py`.
- **Comportamento:** `criar`, `listar`, `obter`, `alterar`, `excluir`, todos recebendo `usuario_id` e aplicando a política. O serviço faz `flush`; o commit é da rota (regra C1 da fase 1). Erros de domínio: `RelatoNaoEncontrado` (404) e `AlteracaoNegada` (403).
- **Testes:** `fonte='manual'` e `autor_id` do chamador na criação; limites de título, conteúdo e metadados; datas sem fuso → erro; paginação por `antes_de_id` sem repetir nem pular itens; `atualizado_em` muda na alteração.

### 2.3 Rotas e matriz de acesso
- **Arquivos:** `modules/relatos/router.py`, `main.py`, `tests/relatos/test_api.py`, `tests/relatos/test_matriz_acesso.py`.
- **Testes:** seção 4 completa; matriz da seção 5 inteira (parametrizada); `autor_id`, `fonte` ou campo desconhecido no corpo → 422 sem eco; resposta de relato não traz e-mail de ninguém; erros sem `Traceback`, `sqlalchemy` ou `pymysql`.
- **Aceitação:** roteiro manual com `curl`: A cria um relato privado e um público; B lista e vê só o público; B pede o privado por id e recebe 404; B tenta editar o público e recebe 403.

### 2.4 Tela mínima no Streamlit
- **Arquivos:** `knowledge_hub_ui/app.py`, `client.py` (e páginas, se o Sonnet propuser e o Opus aprovar a divisão), `tests/test_ui.py`.
- **Testes:** funções do `client.py` com `httpx.MockTransport`: login ok e falho, 401 tratado, erro de rede não propaga exceção, nenhuma senha ou token nos logs capturados.
- **Aceitação:** verificação manual pelo usuário em `127.0.0.1:8511`, com o roteiro: cadastrar duas contas, criar relatos com as três visibilidades e conferir o que a outra conta enxerga.

## 9. Riscos

1. **Vazamento de relato privado** (risco nº 1 do plano): mitigado pela política central no SQL, pela matriz completa e pelo teste de consulta da seção 5.
2. **`colecao` parece funcionar e não funciona:** até a fase 3, quem escolhe `colecao` é o único a ver o relato. A UI avisa (seção 6).
3. **Exclusão definitiva** é irreversível: a UI pede confirmação. Não há lixeira (R2).
4. **`metadados` livre** pode virar depósito de dados sem regra: limites de tamanho e de tipo, e uso restrito a dados da origem (fases 4 e 9).
5. **Cadastro aberto + `publico`:** qualquer pessoa que crie conta vê os relatos públicos (ADR 0004). Aceitável enquanto a API só escuta em `127.0.0.1`.
6. **Login sem limitador** até a fase 1b: os testes com usuários devem continuar locais.

## 10. Decisões pendentes

Recomendação em negrito. R1, R2 e R4 mudam o que o usuário vê; peço a decisão do usuário. R3 e R5 o Opus já assume, salvo objeção.

1. **R1, visibilidade padrão de um relato novo:** **`privado`** (nada é exposto sem escolha explícita; coerente com os relatos migrados) vs `publico` (mais conteúdo visível para os testes).
2. **R2, exclusão:** **definitiva** (o dado some de fato, inclusive vetores e sugestões, por cascata) vs lógica com lixeira (`excluido_em`; permite desfazer, mas toda consulta das próximas fases precisa filtrar os excluídos e o dado continua guardado).
3. **R3, campos específicos dos JSON** (`status`, `prioridade`, `origem`, `url`, `resposta_dev`): **coluna `metadados` (JSON) genérica** (o Knowledge Hub não fica preso ao formato do Audio-Transcriber; nada se perde na migração) vs colunas próprias para cada campo (filtráveis, mas acoplam o modelo a uma origem).
4. **R4, tela no Streamlit agora:** **sim, mínima (seção 6)**, para os testes com usuários vs só API nesta fase e toda a UI na fase 10.
5. **R5, `colecao` antes da fase 3:** **aceitar o valor e tratá-lo como `privado` até a fase 3** (sem migração de dados depois) vs recusar `colecao` com 422 até a fase 3.
