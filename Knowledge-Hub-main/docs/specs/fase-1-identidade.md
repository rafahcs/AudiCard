# Especificação da Fase 1: Identidade

Status: **aprovada pelo Opus em 2026-12-03, com as decisões e correções da seção 12, que prevalecem sobre o restante do texto** · Autor: Sonnet · Revisão: Opus
Base: ADR 0002 (identidade e visibilidade), ADR 0003 (MySQL 8.0), `docs/PLANO.md` (fase 1: "Senha nunca em texto puro; token inválido/expirado → 401").

Nada aqui está implementado. Onde há escolha não decidida, o texto assume a **recomendação** e remete à seção 11 (D1, D2...). Se o Opus decidir diferente, só os pontos marcados mudam.

## 1. Objetivo e fora do escopo

### Entrega
- Módulo `knowledge_hub/modules/identidade/` (`models`, `schemas`, `service`, `router`, mais `deps` e `cli`).
- Usuários locais com senha Argon2; login que emite JWT de acesso.
- Tokens de API pessoais: guardados só como hash, mostrados uma única vez, revogáveis.
- Dependência FastAPI `usuario_atual` (JWT ou token de API) e `exigir_admin`.
- Tratamento de erros sem vazamento (inclusive o 422 do FastAPI, que por padrão devolve a senha enviada).
- Migração Alembic `0002`.
- Criação do primeiro administrador por CLI.
- Função de serviço para obter/criar o usuário "legado" (usada na fase 4).

### Fora do escopo (fica para depois)
- SSO/OIDC (ADR 0002).
- Refresh token (D4), "esqueci a senha"/e-mail transacional, verificação de e-mail, MFA.
- Escopos por token de API (todo token tem os poderes do dono; ver riscos).
- Listagem/edição de usuários além de criar e ativar/desativar; revogação de tokens de outros usuários pelo admin.
- Política de acesso a relatos (fase 2). Aqui só se define **quem é o usuário**, não o que ele vê.
- Tela de login no Streamlit (fase 10).

## 2. Modelo de dados

Convenções: `ENGINE=InnoDB`, `CHARSET utf8mb4`, `COLLATE utf8mb4_0900_ai_ci` (igual ao banco, definido na 0001), declarados em `__table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_0900_ai_ci"}`. Nomes de índices e restrições seguem `NAMING_CONVENTION` de `knowledge_hub/core/db.py` (`pk_<tabela>`, `uq_<tabela>_<coluna>`, `fk_<tabela>_<coluna>_<tabela_ref>`, `ix_<tabela>_<coluna>`, `ck_<tabela>_<nome>`). Datas em UTC, `DATETIME(6)`, geradas pela aplicação (`datetime.now(UTC)`). Tabelas e colunas em português.

### 2.1 `usuarios`

| Coluna | Tipo MySQL | Nulo | Observação |
|---|---|---|---|
| `id` | `BIGINT UNSIGNED AUTO_INCREMENT` | não | PK `pk_usuarios` |
| `email` | `VARCHAR(254)` | não | normalizado (minúsculas, sem espaços) pela aplicação; único (`uq_usuarios_email`). A collation `_ai_ci` já torna a unicidade insensível a caixa. Serve de login (D6) |
| `nome` | `VARCHAR(120)` | não | nome de exibição |
| `senha_hash` | `VARCHAR(255)` | **sim** | string PHC do Argon2id (`$argon2id$...`). `NULL` = sem login por senha (usuário "legado", usuários só-token). Nunca a senha |
| `papel` | `VARCHAR(10)` | não | `'usuario'` (padrão) ou `'admin'`; `CHECK` `ck_usuarios_papel` (D7) |
| `ativo` | `TINYINT(1)` | não | padrão `1`. Desativado não autentica por JWT nem por token de API |
| `versao_token` | `INT UNSIGNED` | não | padrão `0`. Incrementada ao trocar senha ou desativar; todo JWT carrega o valor e é recusado se divergir (D5) |
| `ultimo_login_em` | `DATETIME(6)` | sim | atualizado no login com sucesso |
| `senha_alterada_em` | `DATETIME(6)` | sim | |
| `criado_em` | `DATETIME(6)` | não | |
| `atualizado_em` | `DATETIME(6)` | não | |

Índices: a PK e `uq_usuarios_email` bastam.

### 2.2 `tokens_api`

| Coluna | Tipo MySQL | Nulo | Observação |
|---|---|---|---|
| `id` | `BIGINT UNSIGNED AUTO_INCREMENT` | não | PK `pk_tokens_api` |
| `usuario_id` | `BIGINT UNSIGNED` | não | FK `fk_tokens_api_usuario_id_usuarios` → `usuarios.id`, `ON DELETE RESTRICT` (usuários não são apagados, são desativados) |
| `nome` | `VARCHAR(100)` | não | rótulo dado pelo dono (ex.: "Audio-Transcriber") |
| `prefixo` | `VARCHAR(16)` | não | parte não secreta (`khub_` + 8 caracteres), só para o dono reconhecer o token na listagem |
| `token_hash` | `BINARY(32)` | não | SHA-256 do token completo (D8). Único: `uq_tokens_api_token_hash` |
| `criado_em` | `DATETIME(6)` | não | |
| `expira_em` | `DATETIME(6)` | sim | `NULL` = não expira (D9) |
| `revogado_em` | `DATETIME(6)` | sim | `NULL` = ativo. Revogação lógica; a linha fica para auditoria |
| `ultimo_uso_em` | `DATETIME(6)` | sim | gravado no máximo a cada 5 minutos por token, para não escrever a cada requisição |

Índices: `ix_tokens_api_usuario_id` (listagem por dono; o InnoDB já exige índice para a FK, declará-lo com este nome).

### 2.3 O que nunca é guardado em texto puro
Senhas (só o hash Argon2id, com sal embutido), tokens de API (só SHA-256; o token completo existe apenas na resposta da criação), `JWT_SECRET_KEY` (só ambiente). JWT emitidos não são armazenados. Nada disso aparece em logs, erros nem `repr` de modelos (`senha_hash` e `token_hash` com `repr=False` e fora dos schemas de resposta).

## 3. Contratos da API

Sem prefixo de versão, como `/health` (D10). JSON em corpo e resposta. Erros sempre `{"detail": "<mensagem curta em português>"}`, sem exceção, SQL, caminho de arquivo ou URL. Respostas 401 levam `WWW-Authenticate: Bearer`.

Mensagens fixas (constantes únicas no módulo):
- `CREDENCIAIS_INVALIDAS` = "Credenciais inválidas." (login: usuário inexistente, senha errada, desativado, sem senha: **mesma mensagem, mesmo código, tempo similar**).
- `NAO_AUTENTICADO` = "Não autenticado." (qualquer falha de credencial em rota protegida).
- `PROIBIDO` = "Acesso negado."
- `MUITAS_TENTATIVAS` = "Muitas tentativas. Tente novamente mais tarde."

### 3.1 Esquemas Pydantic (v2)

```
LoginIn         { email: str, senha: SecretStr }                       # extra="forbid"
TokenOut        { access_token: str, token_type: "bearer", expires_in: int }   # segundos
UsuarioOut      { id: int, email: str, nome: str, papel: "usuario"|"admin", ativo: bool, criado_em: datetime }
UsuarioCriarIn  { email: str, nome: str(1..120), senha: SecretStr, papel: "usuario"|"admin" = "usuario" }
UsuarioAtivoIn  { ativo: bool }
SenhaTrocarIn   { senha_atual: SecretStr, senha_nova: SecretStr }
TokenApiCriarIn { nome: str(1..100), expira_em: datetime | None = None }
TokenApiOut     { id: int, nome: str, prefixo: str, criado_em, expira_em, revogado_em, ultimo_uso_em }
TokenApiCriadoOut(TokenApiOut) { token: str }                          # único lugar em que o token completo aparece
```
Todos os `In` usam `extra="forbid"`: campo desconhecido (ex.: `autor_id`) gera 422. `SecretStr` evita senha em `repr`/log. `email` validado por regex ASCII simples e tamanho ≤ 254 (D11).

Regras de senha (D12): 5 a 128 caracteres (mínimo reduzido de 12 para 5 por decisão do usuário em 2026-12-04; ver seção 12.5), qualquer caractere Unicode, sem regra de composição, diferente do e-mail; normalização NFKC antes do hash.

### 3.2 Rotas

| # | Método e caminho | Autenticação | Corpo → resposta | Erros |
|---|---|---|---|---|
| 1 | `POST /auth/login` | nenhuma | `LoginIn` → 200 `TokenOut` | 401 `CREDENCIAIS_INVALIDAS`; 422 (sem eco da entrada); 429 + `Retry-After` |
| 2 | `GET /usuarios/me` | JWT **ou** token de API | — → 200 `UsuarioOut` | 401 |
| 3 | `POST /usuarios` | JWT de admin | `UsuarioCriarIn` → 201 `UsuarioOut` | 401; 403 (não admin, ou credencial é token de API); 409 "E-mail já cadastrado." (só o admin vê); 422 |
| 4 | `PATCH /usuarios/{id}` | JWT de admin | `UsuarioAtivoIn` → 200 `UsuarioOut` | 401; 403; 404; 409 (desativaria o último admin ativo ou o próprio admin); 422 |
| 5 | `POST /usuarios/me/senha` | **só JWT** | `SenhaTrocarIn` → 204 | 401; 403 (token de API); 400 "Senha atual incorreta."; 422 (senha inválida); 429 |
| 6 | `POST /tokens-api` | **só JWT** | `TokenApiCriarIn` → 201 `TokenApiCriadoOut` | 401; 403 (token de API); 409 (limite de tokens ativos, padrão 20); 422 (`expira_em` no passado) |
| 7 | `GET /tokens-api` | JWT ou token de API | — → 200 `list[TokenApiOut]` (só do usuário autenticado, `id` desc) | 401 |
| 8 | `DELETE /tokens-api/{id}` | **só JWT** | — → 204 | 401; 403 (token de API); 404 "Não encontrado." se não existe **ou não é do usuário** (mesma resposta); token já revogado → 204 (idempotente) |

Notas:
- Token de API **não** troca senha, cria ou revoga tokens, nem administra usuários (rotas 3 a 6 e 8 exigem JWT): um token vazado não se perpetua (D16).
- Rota 5: troca de senha faz `versao_token += 1` (invalida todos os JWT, inclusive o usado; o cliente refaz o login). Tokens de API **não** são revogados pela troca de senha (credenciais separadas, revogáveis individualmente).
- Rota 4, ao desativar: `versao_token += 1`; os tokens de API do usuário deixam de valer porque `usuario_atual` checa `ativo` (reativar os reabilita; não se revoga um a um).
- Não há cadastro público (D3) nem listagem de usuários nesta fase.
- Nenhuma rota aceita do cliente quem é o autor/ator; o `{id}` da rota 4 é só o alvo da administração.

### 3.3 Proteção contra enumeração
- Login: resposta idêntica (401, mesma mensagem e corpo) para inexistente, desativado, sem senha e senha errada. Para inexistente/sem senha o serviço executa uma verificação Argon2 contra um hash fictício (gerado uma vez com os mesmos parâmetros) para igualar o tempo.
- O limitador (5.6) conta tentativas por (e-mail normalizado, IP) também para e-mails inexistentes, para o 429 não revelar existência.
- Único ponto que revela existência de e-mail: o 409 da rota 3, restrito a administrador.
- Rota 8: 404 igual para "inexistente" e "de outro usuário".

## 4. A dependência `usuario_atual`

Arquivo `knowledge_hub/modules/identidade/deps.py`. API pública, consumida pelas fases 2, 3...:

```python
class UsuarioAutenticado(BaseModel, frozen=True):
    id: int; email: str; nome: str; papel: Literal["usuario", "admin"]
    via: Literal["jwt", "token_api"]; token_api_id: int | None

def usuario_atual(...) -> UsuarioAutenticado       # JWT ou token de API
def usuario_atual_jwt(...) -> UsuarioAutenticado   # só JWT (rotas 5, 6, 8)
def exigir_admin(...) -> UsuarioAutenticado        # só JWT + papel admin (rotas 3, 4)
```
Outros módulos importam só `UsuarioAutenticado` e `usuario_atual` de `knowledge_hub.modules.identidade` (e `identidade.service` para o usuário legado); nunca as tabelas.

Ordem de verificação (`usuario_atual`), cabeçalho `Authorization: Bearer <credencial>` (nada em query string nem cookie):
1. Cabeçalho ausente, esquema diferente de Bearer ou credencial vazia → 401.
2. Credencial com mais de 512 caracteres → 401, sem processar.
3. Começa com `khub_` → caminho **token de API**; senão → caminho **JWT**. O formato decide o caminho; não se tenta um e depois o outro.
4. Caminho JWT: `jwt.decode(..., algorithms=["HS256"], issuer=..., options={"require": ["exp","iat","sub","iss","tv"]})`; qualquer exceção da biblioteca → 401. Carrega o usuário por `id=int(sub)`; inexistente → 401; `ativo = 0` → 401; `tv != versao_token` → 401.
5. Caminho token de API: SHA-256 do token; busca em `tokens_api` por `token_hash` (índice único) junto com o usuário; confere com `hmac.compare_digest`; não encontrado → 401; `revogado_em` não nulo → 401; `expira_em` ≤ agora → 401; usuário `ativo = 0` → 401. Se válido, atualiza `ultimo_uso_em` pela regra dos 5 minutos.
6. Todas as falhas dão **a mesma resposta**: 401 `NAO_AUTENTICADO` + `WWW-Authenticate: Bearer`. O motivo real vai ao log só como código (`jwt_expirado`, `token_revogado`, `usuario_inativo`...), nunca com a credencial.
7. Sucesso → `UsuarioAutenticado`.

Usuário desativado, token revogado e token expirado sempre dão 401, nunca 403. O 403 é só para autenticado sem permissão (não admin; token de API em rota só-JWT).

Custo: uma consulta por requisição (necessária de qualquer forma para checar `ativo`/`versao_token`). A sessão vem de `get_db`, então os testes reaproveitam a fixture `db_session` com rollback.

## 5. Segurança

### 5.1 Senhas (Argon2)
- Argon2id; parâmetros por ambiente. Padrão recomendado: `time_cost=3`, `memory_cost=65536` KiB (64 MiB), `parallelism=4`, `hash_len=32`, `salt_len=16` (perfil de baixa memória da RFC 9106, padrão da `argon2-cffi`). Em produção, ajustar para ~100 a 300 ms por hash; testes usam parâmetros mínimos por env.
- Formato PHC completo (parâmetros e sal na string). Em verificação bem-sucedida, se `needs_rehash`, regravar com os parâmetros atuais.
- Senha ≤ 128 caracteres, validada antes do hash, para limitar CPU/memória por requisição.

### 5.2 Comparação em tempo constante
- Senha: a verificação do Argon2 é a comparação.
- Token de API: SHA-256 do recebido, busca por índice e `hmac.compare_digest(hash_recebido, hash_guardado)`. Com 256 bits de entropia, a busca por índice não é canal de tempo explorável.
- Nenhum `==` em segredos.

### 5.3 JWT
- HS256 com `JWT_SECRET_KEY`; algoritmo fixo no código (`algorithms=["HS256"]`); `none` e outros algoritmos recusados.
- Claims: `sub` (id, string), `iat`, `exp`, `iss`, `tv` (`versao_token`), `jti` (uuid4, rastreio). Sem e-mail, papel ou dado pessoal: o papel vem do banco a cada requisição.
- Validade padrão 30 minutos, sem refresh token (D4).
- Revogação por `versao_token` (D5).

### 5.4 Token de API
- Formato (D8): `khub_<8 caracteres>_<43 caracteres>`: prefixo fixo, identificador público de 8 caracteres e segredo de 32 bytes de `secrets.token_bytes` em base64url sem preenchimento. `prefixo` guardado = `khub_<8 caracteres>`.
- Mostrado **uma única vez**, na resposta 201 da rota 6, com `Cache-Control: no-store`; irrecuperável depois (nem pelo admin).
- Guardado só como SHA-256 (32 bytes); o vazamento do banco não revela tokens utilizáveis (segredo de alta entropia dispensa sal e KDF lento).
- Revogação imediata: a verificação consulta o banco a cada requisição.

### 5.5 Logs e respostas
- Nunca registrar: senha (atual/nova), JWT, token de API, `senha_hash`, `token_hash`, corpo de requisição, cabeçalho `Authorization`.
- Eventos em `logging.getLogger("knowledge_hub.identidade")`: `login_ok`, `login_falha` (motivo em código; `usuario_id` só se existir; e-mail apenas como 8 hex do SHA-256, nunca em claro), `token_api_criado`, `token_api_revogado`, `senha_trocada`, `acesso_negado`. IP só nos eventos de login.
- Handler global de `RequestValidationError` em `knowledge_hub/core/errors.py`, registrado em `create_app`: 422 `{"detail": "Requisição inválida.", "campos": [{"campo": "senha", "erro": "<tipo>"}]}` **sem** `input`, `ctx` nem `msg` (o padrão do FastAPI devolve o valor enviado, o que vazaria senhas). Handler de `Exception` → 500 `{"detail": "Erro interno."}`; o log traz só o nome da classe (padrão de `health.py`).
- `/docs` e `/openapi.json` desligados em `environment=prod` (D13).

### 5.6 Limitação de tentativas
Em `POST /auth/login` e `POST /usuarios/me/senha`: limitador em memória do processo, janela deslizante por (`email_normalizado`, `ip`): 5 falhas em 15 minutos → 429 com `Retry-After`; sucesso zera a chave. Limite extra só por IP: 30 em 15 minutos. Configurável (seção 6). Limitação conhecida: contadores por processo e perdidos ao reiniciar (D14). O IP vem de `request.client.host`; `X-Forwarded-For` é ignorado enquanto não houver proxy confiável.

### 5.7 Outros
- Nenhuma credencial no código; testes geram senhas nos fixtures.
- O autor de qualquer escrita futura vem de `UsuarioAutenticado.id`; `extra="forbid"` nos schemas de entrada das próximas fases rejeita campo de autor enviado pelo cliente.

## 6. Configuração

Nova classe `AuthSettings` em `knowledge_hub/core/config.py` (`BaseSettings`, como a atual), com `get_auth_settings()` (`lru_cache`), carregada em `create_app()`. Fica **separada** de `Settings` para worker e Alembic (que não precisam do segredo) não passarem a exigi-lo.

| Variável | Padrão | Validação |
|---|---|---|
| `JWT_SECRET_KEY` | **obrigatória**, sem padrão | `SecretStr`, ≥ 32 caracteres (gerar com `python -c "import secrets; print(secrets.token_hex(32))"`); recusa valor que contenha `CHANGE_ME`. Ausente ou curta → `ValidationError` ao iniciar; `create_app()` falha e o contêiner não fica saudável |
| `JWT_EXPIRE_MINUTES` | `30` | inteiro 1..1440 |
| `JWT_ISSUER` | `knowledge-hub` | 1..64 caracteres |
| `ARGON2_TIME_COST` | `3` | 1..10 |
| `ARGON2_MEMORY_COST_KIB` | `65536` | 8192..1048576 |
| `ARGON2_PARALLELISM` | `4` | 1..16 |
| `LOGIN_MAX_FALHAS` | `5` | 1..100 |
| `LOGIN_JANELA_MINUTOS` | `15` | 1..1440 |
| `TOKENS_API_MAX_ATIVOS` | `20` | 1..1000 |

Arquivos:
- `.env.example`: `JWT_SECRET_KEY=CHANGE_ME_GERE_COM_secrets.token_hex(32)` com comentário de como gerar (o `CHANGE_ME` é recusado de propósito, então o exemplo copiado não sobe) e as demais variáveis comentadas com os padrões, no estilo atual.
- `docker-compose.yml`: repassar só ao serviço `api` (não a `worker` nem `ui`); `JWT_SECRET_KEY: ${JWT_SECRET_KEY}` sem padrão; as demais com `${VAR:-padrão}`.
- Testes: segredo e `ARGON2_*` mínimos (`time_cost=1`, `memory=8192`, `parallelism=1`) definidos nas fixtures (monkeypatch + `get_auth_settings.cache_clear()`), nunca em arquivo versionado com segredo real.

## 7. Migração Alembic `0002`

`migrations/versions/0002_identidade.py`, `down_revision = "0001"`. Pequena e só de identidade (DDL do MySQL não é transacional).

`upgrade()`: `op.create_table("usuarios", ...)` e `op.create_table("tokens_api", ...)` com colunas, tipos (`mysql.BIGINT(unsigned=True)`, `mysql.DATETIME(fsp=6)`, `mysql.BINARY(32)`, `mysql.TINYINT(1)`), `ck_usuarios_papel`, `uq_usuarios_email`, `uq_tokens_api_token_hash`, FK e `ix_tokens_api_usuario_id` com os nomes da seção 2 e `mysql_engine`, `mysql_charset`, `mysql_collate`. Sem dados semente (o admin vem do CLI; nenhum segredo em migração).

`downgrade()`: `op.drop_table("tokens_api")` e depois `op.drop_table("usuarios")` (ordem inversa da FK). Perde os dados de identidade; aceito em dev e dito no docstring.

Os modelos precisam ser importados em `migrations/env.py` para o `target_metadata`; a migração é escrita à mão, sem autogenerate cego. Teste: esquema criado pela 0002 coincide com `Base.metadata`.

## 8. Subtarefas

Cada uma entrega código e testes, e só avança com a suíte inteira verde (`docker compose run --rm api pytest -q`). Dependências novas só na 1.1, com aprovação (D1). Testes em `tests/identidade/` (com `__init__.py`) salvo indicação.

### 1.1 Dependências e configuração
- **Arquivos:** `pyproject.toml` (+ `argon2-cffi`, `PyJWT`, conforme D1), `constraints.txt` (versões fixadas e **verificadas** no contêiner, não de memória), `knowledge_hub/core/config.py` (`AuthSettings`), `.env.example`, `docker-compose.yml`, `tests/test_config.py` (novos casos).
- **Comportamento:** seção 6. Sem rotas.
- **Restrições:** `Settings` atual não muda; worker e Alembic não exigem `JWT_SECRET_KEY`.
- **Testes:** segredo ausente → `ValidationError`; 31 caracteres → erro; com `CHANGE_ME` → erro; 32 caracteres → ok; `JWT_EXPIRE_MINUTES` 0 e 1441 → erro; `repr`/`str` das settings não contém o segredo.
- **Aceitação:** `docker compose build api && docker compose run --rm api pytest -q tests/test_config.py` verde; `docker compose run --rm -e JWT_SECRET_KEY= api python -c "from knowledge_hub.main import create_app; create_app()"` termina com erro sem mostrar o valor; `.env.example` contém só o placeholder `CHANGE_ME`.

### 1.2 Primitivos de segurança (sem banco)
- **Arquivos:** `knowledge_hub/core/security.py` (D15), `tests/test_security.py`.
- **Comportamento:** `hash_senha`, `verificar_senha` (bool; hash inválido → `False`, nunca levanta), `precisa_rehash`, `hash_ficticio`; `criar_jwt` e `decodificar_jwt` (levanta o erro de domínio único `TokenInvalido`); `gerar_token_api() -> (token, prefixo, hash_bytes)` e `hash_token_api(token)`.
- **Restrições:** sem banco nem FastAPI; `decodificar_jwt` fixa `algorithms=["HS256"]`; parâmetros e segredo vêm de `AuthSettings` injetada, não lidos na importação.
- **Testes:** hash começa com `$argon2id$` e difere da senha; dois hashes da mesma senha diferem; senha certa/errada; hash malformado → `False`; `needs_rehash` com parâmetros mais fortes; JWT válido ok; **adulterado** (um caractere no payload e outro na assinatura) → `TokenInvalido`; **expirado** (relógio injetado) → `TokenInvalido`; outro segredo → `TokenInvalido`; `alg=none` forjado → `TokenInvalido`; HS512 → `TokenInvalido`; sem `exp` → `TokenInvalido`; token de API no formato esperado, 1000 gerações sem repetição, hash de 32 bytes que não contém o token.
- **Aceitação:** `docker compose run --rm api pytest -q tests/test_security.py` verde.

### 1.3 Modelos e migração 0002
- **Arquivos:** `modules/identidade/__init__.py`, `models.py`; `migrations/versions/0002_identidade.py`; `migrations/env.py` (importar modelos, se necessário); `tests/test_migrations.py` (novos casos).
- **Comportamento:** seções 2 e 7.
- **Restrições:** só estas duas tabelas; sem dados semente; modelos sem lógica; `senha_hash` e `token_hash` fora do `__repr__`.
- **Testes:** `upgrade head` cria as tabelas com collation `utf8mb4_0900_ai_ci`, InnoDB, tipos e nulabilidade da seção 2; e-mail duplicado rejeitado inclusive com caixa diferente (`A@x.com` vs `a@x.com`); `ck_usuarios_papel` rejeita `'root'`; FK rejeita token de usuário inexistente; `token_hash` duplicado rejeitado; `downgrade 0001` remove as duas tabelas; ciclo `downgrade base` e `upgrade head` repete sem erro; esquema real = `Base.metadata`.
- **Aceitação:** `docker compose run --rm api alembic upgrade head`, `alembic downgrade 0001`, `alembic upgrade head` sem erro no banco principal; `SHOW CREATE TABLE usuarios` e `tokens_api` mostram os nomes da seção 2; pytest verde.

### 1.4 Serviço de identidade
- **Arquivos:** `modules/identidade/service.py`, `schemas.py` (seção 3.1), `tests/identidade/test_service.py`.
- **Comportamento:** funções que recebem `Session` e settings: `criar_usuario`, `autenticar` (levanta `CredenciaisInvalidas`, única para todos os motivos), `definir_ativo` (regra do último admin), `trocar_senha`, `criar_token_api`, `listar_tokens_api`, `revogar_token_api`, `resolver_jwt(db, credencial)`, `resolver_token_api(db, credencial)` (usadas pela dependência) e `obter_ou_criar_usuario_legado(db)` (e-mail reservado `legado@knowledge-hub.invalid`, `senha_hash=NULL`, idempotente).
- **Restrições:** senha e token nunca em estruturas logadas; o limitador não entra aqui (1.5); o serviço faz `flush`, o `commit` é do chamador da requisição (compatível com a fixture de rollback).
- **Testes:** usuário criado guarda hash e não a senha (consulta direta à coluna); e-mail normalizado; duplicado → erro de domínio; autenticar ok atualiza `ultimo_login_em`; **senha errada**, **inexistente**, **desativado** e **sem senha** levantam a mesma exceção e a verificação Argon2 é chamada nos quatro casos (espionando a função); troca de senha exige a atual, incrementa `versao_token` e invalida o JWT anterior; desativar incrementa `versao_token`; não desativa o último admin; token de API: o retornado passa em `resolver_token_api`, a linha só tem hash, a listagem não traz o token, **revogado** falha, **expirado** falha, de usuário **desativado** falha, de outro usuário não é revogável (404 de domínio), limite de tokens ativos; legado é idempotente e não autentica.
- **Aceitação:** `docker compose run --rm api pytest -q tests/identidade/test_service.py` verde.

### 1.5 `usuario_atual`, erros e limitador
- **Arquivos:** `modules/identidade/deps.py`, `knowledge_hub/core/errors.py`, `knowledge_hub/core/ratelimit.py` (limitador em memória, com relógio injetável), `knowledge_hub/main.py` (registrar handlers), `tests/identidade/test_deps.py`, `tests/test_errors.py`.
- **Comportamento:** seções 4, 5.5 e 5.6. Os testes montam rotas de teste (ex.: `GET /_t/me` com `usuario_atual`, `GET /_t/jwt` com `usuario_atual_jwt`); não se criam rotas de produção extras.
- **Restrições:** todas as falhas de credencial dão 401 idêntico (corpo e cabeçalhos); 422 sem eco da entrada; `/health` continua público e inalterado.
- **Testes:** sem cabeçalho, `Basic`, credencial vazia, credencial de 600 caracteres → 401; JWT válido → `via="jwt"`; JWT **adulterado**, **expirado**, de usuário **desativado**, **inexistente**, com `tv` antigo, com `iss` errado → 401 de corpo idêntico; token de API válido → `via="token_api"`; token de API **revogado**, **expirado**, de usuário **desativado**, **inventado** com prefixo válido → 401; token de API em rota só-JWT → 403; JWT de não admin em `exigir_admin` → 403; `ultimo_uso_em` atualizado e não regravado dentro de 5 minutos; **422 de rota com `senha` no corpo não contém o valor enviado nem `input`**; exceção inesperada → 500 `{"detail": "Erro interno."}` sem traceback; limitador: 5 falhas → 6ª com 429 e `Retry-After`; sucesso zera; chaves distintas independentes; janela expira com relógio injetado.
- **Aceitação:** `docker compose run --rm api pytest -q tests/identidade/test_deps.py tests/test_errors.py` verde; `curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8010/health` = 200.

### 1.6 Rotas da API
- **Arquivos:** `modules/identidade/router.py`, `knowledge_hub/main.py` (`include_router`), `tests/identidade/test_api.py`.
- **Comportamento:** tabela 3.2, rotas 1 a 8.
- **Restrições:** o roteador só chama o serviço (sem SQL no router); `Cache-Control: no-store` nas respostas 1 e 6; `response_model` explícito em todas; sem cadastro público.
- **Testes:** fluxo completo (admin por fixture → login → `me` → criar usuário → login do novo → criar token de API → `me` com o token → listar → revogar → `me` com o token = 401); as 4 causas de falha de login devolvem corpos idênticos; 429 após o limite; `PATCH` não desativa o próprio admin nem o último; `POST /usuarios` por não admin → 403 e por token de API de admin → 403; e-mail duplicado → 409; corpo com `autor_id` ou campo extra → 422; trocar senha: atual errada → 400, nova inválida → 422, ok → 204, JWT antigo → 401, login com a nova funciona e com a antiga não; revogar token de outro usuário → 404 idêntico ao de inexistente; `expira_em` no passado → 422; **só a resposta da criação traz `token`; listagem, `me` e revogação não contêm o token nem o hash**; nenhuma resposta contém `senha_hash`, `token_hash` nem `argon2`; respostas de erro não contêm `Traceback`, `sqlalchemy`, `pymysql`, `mysql+pymysql://` nem o `JWT_SECRET_KEY` (varredura de todos os corpos de erro); `OperationalError` simulado → 500 genérico.
- **Aceitação:** `docker compose run --rm api pytest -q tests/identidade/test_api.py` verde; `docker compose up -d --build` com `api` saudável; roteiro manual com `curl` (login, `me`, token de API), com a saída real no relatório.

### 1.7 CLI do primeiro administrador
- **Arquivos:** `modules/identidade/cli.py` (`python -m knowledge_hub.modules.identidade.cli criar-admin --email X --nome Y`), `tests/identidade/test_cli.py`.
- **Comportamento:** lê a senha de `getpass` (terminal) ou stdin (`--senha-stdin`); **nunca** de argumento de linha de comando. Cria `papel='admin'`, `ativo=1`. E-mail já existente → código ≠ 0 sem alterar nada. Saída sem a senha.
- **Restrições:** senha fora de variável de ambiente e de log; mesmas regras de senha e mesmo serviço da 1.4.
- **Testes:** cria admin com senha via stdin; senha inválida → código ≠ 0; e-mail duplicado → código ≠ 0 e nada alterado; stdout e stderr sem a senha; o admin criado faz login (via serviço).
- **Aceitação:** `printf '%s' "$SENHA" | docker compose run --rm -T api python -m knowledge_hub.modules.identidade.cli criar-admin --senha-stdin --email admin@example.com --nome Admin` retorna 0; `POST /auth/login` retorna 200; repetir o comando retorna ≠ 0.

### 1.8 Regressão transversal de segurança
- **Arquivos:** `tests/identidade/test_seguranca.py`.
- **Testes:** com `caplog` em DEBUG, executar login ok e falho, criação/uso/revogação de token, troca de senha e um 422 com senha, e verificar que nenhum registro contém senha, JWT, token de API, `senha_hash`, `token_hash` nem o e-mail em claro; `repr` de modelos e schemas sem segredo; `git grep -nE "(password|senha|secret|token)\s*=\s*['\"][^'\"]{8,}" -- knowledge_hub migrations` sem resultado; `/docs` ausente com `environment=prod` e presente em `dev`.
- **Aceitação:** `docker compose run --rm api pytest -q` totalmente verde, sem testes pulados; `alembic downgrade base` e `upgrade head` no banco principal; `docker compose ps` com os quatro serviços saudáveis; a API **não sobe** sem `JWT_SECRET_KEY` (verificado e relatado).

## 9. Impacto nos módulos existentes e nas próximas fases

### Existentes
- **`/health` (`core/health.py`):** sem mudança; segue público (usado pelo healthcheck do Compose). `create_app()` passa a validar `AuthSettings`; o teste de health precisa do `JWT_SECRET_KEY` de teste.
- **`main.py`:** registra handlers de erro e o router de identidade.
- **`core/config.py`:** acrescenta `AuthSettings`; `Settings` intacta.
- **Worker:** sem mudança e sem `JWT_SECRET_KEY` (menor privilégio). A imagem `runtime` herda as dependências novas se ficarem em `dependencies` (D17).
- **Streamlit (`knowledge_hub_ui/`):** sem mudança na fase 1 (o `client.py` só consulta `/health`).
- **`tests/conftest.py`:** a fixture `app` ganha o ambiente de autenticação de teste; fixtures `criar_usuario_teste` e `headers_jwt` em `tests/identidade/conftest.py`.
- **Compose e `.env.example`:** seção 6.

### Próximas fases
- **Fase 2 (Relatos):** `Depends(usuario_atual)` fornece o autor (`usuario.id`); schemas com `extra="forbid"`; a política de acesso central recebe `UsuarioAutenticado`. O papel `admin` **não** dá acesso a relato privado alheio (a fase 2 confirma). FKs apontam para `usuarios.id` (`BIGINT UNSIGNED`).
- **Fase 4 (Migração JSON):** usa `obter_ou_criar_usuario_legado` e `criar_usuario` (sem senha) para os usuários mapeados; sem login até o admin criar um usuário com senha ou existir rota de redefinição (D2).
- **Fase 9 (Audio-Transcriber):** o dono cria o token pela rota 6 (nome "Audio-Transcriber", `expira_em` opcional), guarda o valor mostrado uma vez em variável de ambiente do cliente, que envia `Authorization: Bearer khub_...`. O token herda os poderes do dono, menos as rotas só-JWT (D9, D16).
- **Fase 10 (Streamlit):** login chama `POST /auth/login`, guarda o JWT em `st.session_state` (não em disco), trata 401 voltando ao login e 429 mostrando a espera; a tela de tokens exibe o valor uma única vez. Nenhuma permissão só na UI.

## 10. Riscos

1. **Dependências novas** (`argon2-cffi`, `PyJWT`) dependem de download; o firewall corporativo já bloqueou downloads (memória do projeto). Verificar a instalação cedo, na 1.1.
2. **Custo do Argon2** (64 MiB por hash): muitos logins simultâneos podem esgotar a memória do contêiner; o hash ocupa uma thread do pool. Mitigação: parâmetros por env, limitador, senha ≤ 128 caracteres.
3. **Limitador em memória** não é compartilhado entre processos e zera ao reiniciar (D14).
4. **Token de API com todos os poderes do dono** (exceto senha, tokens e administração): vazamento equivale a vazamento de conta. Mitigações: expiração opcional, revogação, `ultimo_uso_em`. Escopos ficam para depois.
5. **JWT sem refresh** de 30 minutos pode incomodar a UI. Desativação e troca de senha valem na hora (checagem no banco), mas um JWT roubado vale até expirar ou até `versao_token` mudar.
6. **Segredo JWT** fraco ou vazado permite forjar tokens de qualquer usuário. Mitigação: ≥ 32 caracteres, só ambiente, recusa de `CHANGE_ME`. Rotação invalida todos os JWT (aceitável).
7. **Primeiro admin:** sem ele ninguém cria usuários; o CLI (1.7) precisa estar documentado, e o último admin é protegido contra desativação.
8. **422/500 padrão do FastAPI** vazam entrada e detalhes: coberto pelo handler da 1.5 e testado; módulos novos o herdam.
9. **`utf8mb4_0900_ai_ci` ignora acentos:** e-mails não ASCII colidiriam; por isso a validação aceita só ASCII (D11).
10. **MySQL 8.0 sem suporte de segurança:** nada nesta fase usa recurso removido do 8.4.
11. **Relógio:** a expiração depende do relógio do contêiner; os testes injetam o relógio.

## 11. Decisões para o Opus

Recomendação em negrito.

1. **D1, bibliotecas (dependências novas).** Argon2: **`argon2-cffi`** (referência, Argon2id, PHC, `check_needs_rehash`) vs `pwdlib[argon2]` (mais abstração) vs `passlib` (sem manutenção). JWT: **`PyJWT`** (pequena, basta HS256) vs `python-jose` (pouco mantida, histórico de CVEs) vs `authlib` (grande demais). Versões a verificar e fixar em `constraints.txt` na 1.1.
2. **D2, usuários sem senha (legado e mapeados da fase 4):** **sem login até o admin criar um usuário com senha; rota de redefinição pelo admin só na fase 4 se necessária** vs incluir `PUT /usuarios/{id}/senha` (admin) já na fase 1.
3. **D3, quem cria usuários:** **só administrador (rota 3 + CLI do primeiro admin)** vs cadastro aberto vs cadastro aberto com aprovação.
4. **D4, algoritmo, duração e refresh:** **HS256, 30 minutos, sem refresh token** (refaz o login) vs HS256 + refresh token rotativo em tabela vs RS256/ES256 (chaves assimétricas, desnecessárias num monólito). Reavaliar o refresh na fase 10.
5. **D5, revogação de JWT:** **`versao_token` por usuário** (troca de senha ou desativação derruba todos os JWT; custo extra zero) vs lista de `jti` revogados (permite logout individual, mais uma tabela) vs só expiração. Não há logout individual na fase 1.
6. **D6, e-mail:** **obrigatório, único, serve de login** vs campo `login` separado com e-mail opcional. Sem envio de e-mail na fase 1.
7. **D7, papel de administrador:** **dois papéis fixos (`usuario`, `admin`) em coluna com `CHECK`; admin gerencia usuários e não ganha acesso a relato privado** vs sem papéis (só CLI cria usuários) vs tabela de papéis/permissões (excessivo).
8. **D8, formato e hash do token de API:** **`khub_<id 8>_<segredo 43 base64url>` com SHA-256 simples** (segredo de 256 bits, busca por índice) vs HMAC-SHA-256 com chave de servidor `API_TOKEN_PEPPER` (camada extra contra vazamento só do banco; mais uma variável e rotação difícil) vs hash lento (inviável por requisição).
9. **D9, expiração e escopo do token de API:** **`expira_em` opcional, sem escopos** (Audio-Transcriber usa token sem expiração, revogável) vs expiração obrigatória (máx. 1 ano) vs escopos já na fase 1.
10. **D10, prefixo das rotas:** **sem prefixo** (`/auth/login`, `/usuarios/me`, `/tokens-api`), como `/health`, vs `/api/v1`. Definir agora: mudar depois quebra o Audio-Transcriber (fase 9).
11. **D11, validação de e-mail:** **regex ASCII simples + tamanho, sem dependência nova** vs `EmailStr` (exige `email-validator`, que rejeita domínios como `.invalid`/`.local`, usados em testes e no usuário legado).
12. **D12, regras de senha:** **12 a 128 caracteres, sem regras de composição, NFKC, diferente do e-mail** (linha do NIST 800-63B) vs composição clássica vs checagem contra lista de senhas vazadas (dados extras; depois).
13. **D13, `/docs` e `/openapi.json`:** **desligados em `environment=prod`** vs sempre ligados (hoje estão ligados).
14. **D14, limitação de tentativas:** **limitador em memória por (e-mail, IP) e por IP, 5 falhas em 15 minutos** vs contadores em tabela `tentativas_login` (persiste e vale para várias instâncias; mais escrita por falha) vs bloqueio de conta no banco (permite negar acesso a uma conta alheia e revela existência) vs nenhuma. Migrar para tabela se a API ganhar vários processos.
15. **D15, local dos primitivos de segurança:** **`knowledge_hub/core/security.py`** (reutilizável pela política de acesso do core) vs dentro do módulo `identidade`.
16. **D16, token de API em rotas sensíveis:** **token de API não troca senha, não cria nem revoga tokens e não administra usuários (403)** vs equivaler ao JWT (mais simples, mais perigoso).
17. **D17, dependências no worker:** **manter `argon2-cffi` e `PyJWT` em `dependencies` do `pyproject.toml`** (a imagem `runtime` do worker as leva sem usar) vs extra `api` instalado só na imagem da API. Revisar na fase 6.

## 12. Decisões e correções do Opus (vinculantes)

Onde esta seção contradiz as seções 1 a 11, vale esta seção. As três primeiras decisões foram tomadas pelo usuário.

### 12.1 Decisões
- **D3, cadastro aberto (decisão do usuário).**
  - Nova rota pública `POST /api/v1/auth/cadastro`: `CadastroIn { email, nome(1..120), senha: SecretStr }`, com `extra="forbid"`, devolve 201 `UsuarioOut`. O papel é sempre `usuario`; um campo `papel` no corpo gera 422.
  - Erros: 409 "E-mail já cadastrado." (o risco de enumeração é aceito e fica registrado), 422 e 429.
  - Limite próprio por IP: `CADASTRO_MAX_POR_IP` (padrão 5) por `CADASTRO_JANELA_MINUTOS` (padrão 60).
  - Interruptor `CADASTRO_ABERTO` (bool, padrão `true`). Com `false`, a rota devolve 403 "Cadastro desativado.".
  - `POST /usuarios` (admin) continua existindo e é a única forma de criar outro administrador. O CLI da 1.7 continua criando o primeiro.
- **D4, login de 8 horas (decisão do usuário).** HS256, `JWT_EXPIRE_MINUTES` com padrão **480** (faixa 1..1440), sem refresh token.
- **D9, validade opcional do token de API (decisão do usuário).** Conforme a recomendação: `expira_em` opcional e sem escopos.
- **D10, prefixo `/api/v1`.** Todas as rotas novas usam `/api/v1` (`/api/v1/auth/login`, `/api/v1/usuarios/me`, `/api/v1/tokens-api`...). O `/health` continua na raiz. O prefixo protege a integração da fase 9 de mudanças futuras.
- **D1, D2, D5, D6, D7, D8, D11, D12, D13, D15, D16 e D17:** aceitas conforme a recomendação da seção 11.
- **D14:** aceita (limitador em memória), com um cuidado: no Docker Desktop, `request.client.host` pode ser o mesmo endereço do gateway para todos os clientes. Por isso, o limite só por IP do login sobe para **100** em 15 minutos (`LOGIN_MAX_POR_IP`), e essa limitação fica documentada nos riscos.

### 12.2 Correções da revisão
- **C1, transações.** O `get_db` não faz commit. Regra:
  - o serviço só faz `flush`;
  - as rotas de escrita chamam `db.commit()` depois do sucesso do serviço;
  - o login faz commit de `ultimo_login_em` e do rehash;
  - `usuario_atual` faz commit só quando grava `ultimo_uso_em`;
  - em caso de exceção, nada é gravado.
  Teste obrigatório na 1.6: depois de `POST /api/v1/auth/cadastro`, o usuário é visível por **outra conexão**. Teste-o num ambiente que faça commit de verdade, não só dentro do savepoint da fixture, ou confirme pelo roteiro manual com `curl` e uma consulta ao banco principal.
- **C2, datas.** `DATETIME(6)` guarda UTC **sem fuso**.
  - Criar em `core/db.py` o tipo `UTCDateTime` (`TypeDecorator`): converte para UTC sem fuso ao gravar e devolve UTC com fuso ao ler. Todos os modelos usam esse tipo.
  - Nos schemas de entrada, `expira_em` é `AwareDatetime`; data sem fuso gera 422.
  - Teste: comparar `expira_em` com `datetime.now(UTC)` não levanta `TypeError`.
- **C3, usuário de sistema (legado).**
  - Nova coluna `sistema TINYINT(1) NOT NULL DEFAULT 0` em `usuarios`.
  - O legado tem `sistema=1`, `senha_hash NULL` e nunca autentica: o login falha, e um JWT ou token de API de usuário de sistema dá 401.
  - O domínio `knowledge-hub.invalid` é **reservado**: cadastro, `POST /usuarios` e o CLI o recusam com 422.
  - `obter_ou_criar_usuario_legado` procura por `sistema=1` e pelo e-mail reservado. Se encontrar uma linha com o e-mail reservado e `sistema=0`, levanta erro, em vez de adotá-la.
  - Sem isso, alguém poderia se cadastrar com o e-mail do legado e herdar os relatos migrados na fase 4.
- **C4, varredura de segredos.** Na 1.8, use `grep -rnE ... knowledge_hub migrations`, e não `git grep`, que ignora arquivos que ainda não estão no git.
- **C5, `.env` local.** Na 1.1, se o `.env` não tiver `JWT_SECRET_KEY`, acrescente um valor gerado com `secrets.token_hex(32)`. Nunca o mostre em saída nem em relatório, e não altere outras linhas do arquivo.
- **C6, efeito sobre a visibilidade (registrar para a fase 2).** Com cadastro aberto, `publico` passa a significar "qualquer pessoa que crie uma conta". Hoje a API só escuta em `127.0.0.1`. Se ela for exposta em rede, revise `CADASTRO_ABERTO` e esse significado antes.

### 12.3 Ordem e entrega
- Subtarefas na ordem 1.1 a 1.8. Cada uma é entregue com os testes executados e passa pela revisão do Opus antes da próxima.
- A rota de cadastro entra na 1.6, e seu limitador entra na 1.5.
- A coluna `sistema` e o tipo `UTCDateTime` entram na 1.3.


### 12.4 Divisão em Fase 1a e 1b (decisão do usuário, 2026-12-04)
Para liberar testes iniciais com usuários, a fase 1 é dividida. Onde esta seção contradiz o restante, vale esta seção.

**Fase 1a (agora): mínimo para pessoas se cadastrarem e entrarem.**
- **Dependências e configuração (1.1):** `argon2-cffi` e `PyJWT`; `AuthSettings` só com `JWT_SECRET_KEY`, `JWT_EXPIRE_MINUTES` (padrão 480), `JWT_ISSUER`, `ARGON2_*` e `CADASTRO_ABERTO`; correção C5.
- **Primitivos (1.2):** só senha (`hash_senha`, `verificar_senha`, `precisa_rehash`, `hash_ficticio`) e JWT (`criar_jwt`, `decodificar_jwt`, `TokenInvalido`).
- **Modelo e migração (1.3):** só a tabela `usuarios`, com todas as colunas da seção 2.1 mais `sistema` (C3), e o tipo `UTCDateTime` (C2). Migração `0002_identidade` cria só `usuarios`; `tokens_api` vem numa migração própria na 1b.
- **Serviço (1.4):** `criar_usuario` (com o domínio reservado `knowledge-hub.invalid` recusado), `autenticar` (exceção única e hash fictício para igualar o tempo; usuário `sistema=1` nunca autentica) e `resolver_jwt`.
- **Dependência e erros (1.5):** `usuario_atual` só pelo caminho JWT (credencial com prefixo `khub_` → 401 por enquanto); `core/errors.py` com 422 sem eco da entrada e 500 genérico.
- **Rotas (1.6):** só `POST /api/v1/auth/cadastro`, `POST /api/v1/auth/login` e `GET /api/v1/usuarios/me`, com a regra de transações C1 e `/docs` desligado em `prod` (D13).

**Fase 1b (antes da fase 9):** tabela e rotas de tokens de API, limitador de tentativas (login e cadastro), `usuario_atual_jwt` e `exigir_admin`, rotas de administração de usuários (`POST /usuarios`, `PATCH /usuarios/{id}`), troca de senha, CLI do primeiro administrador, usuário legado e a regressão transversal da 1.8.

**Risco aceito na 1a:** sem limitador, o login e o cadastro ficam sem proteção contra força bruta. Aceitável enquanto a API só escuta em `127.0.0.1`; não expor em rede antes da 1b.

### 12.5 Tamanho mínimo da senha (decisão do usuário, 2026-12-04)
O mínimo da senha de cadastro passa de 12 para **5 caracteres** (`SENHA_MIN = 5`); o máximo continua 128. A pedido do usuário, para facilitar os testes iniciais. Risco aceito: senhas curtas são muito mais fáceis de adivinhar, e o login ainda não tem limitador (fase 1b). Rever antes de expor a API fora de `127.0.0.1`.

### 12.6 Fase 1b (2026-12-09)
A fase 1b tem especificação própria em `docs/specs/fase-1b-identidade.md`, que prevalece sobre esta. Por decisão do usuário, o limitador de tentativas (D14, seção 5.6 e respostas 429) foi retirado do escopo.
