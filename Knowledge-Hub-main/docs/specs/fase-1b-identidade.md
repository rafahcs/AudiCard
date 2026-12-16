# Especificação da Fase 1b: Tokens de API, administração e troca de senha

Status: **aprovada em 2026-12-09 (B1 sim, B2 não, por decisão do usuário; B3 e B4 conforme a recomendação)** · Autor: Opus · Implementação: Sonnet
Base: `docs/specs/fase-1-identidade.md` (seções 2.2, 3, 4, 5 e 12, que continuam valendo onde esta especificação não diz outra coisa), ADR 0002, CLAUDE.md (regra 9; Segurança), `docs/PLANO.md` (fase 9 depende desta).

## 0. Atualização de 2026-12-14 (Opus, antes da implementação)

A especificação é anterior às fases 5 a 8. As decisões não mudam; estes pontos prevalecem sobre o resto do texto:

1. **Migração:** `0010_tokens_api`, depois da `0009`.
2. **Testes:** `docker compose exec -T api pytest -q` (`docker compose run` recria o contêiner `db`). A suíte parte de 805 testes.
3. **Rotas existentes:** além de relatos e coleções, as de taxonomia, busca, sugestões e relacionamentos usam `usuario_atual` e passam a aceitar token de API (o token tem os poderes do dono, sem escopos: D8 e ADR 0004). As suítes delas precisam passar sem alteração.
4. **Concorrência no último admin:** `definir_ativo(False)` trava com `FOR UPDATE` as linhas dos admins ativos, em ordem de `id`, antes de contar. Dois admins que se desativam um ao outro ao mesmo tempo não podem deixar o sistema sem admin.
5. **Concorrência no limite de tokens:** `criar_token_api` trava a linha do usuário dono antes de contar os tokens ativos. Ativo é o token não revogado e não expirado.
6. **CLI:** usar `docker compose exec -T api python -m ...` no lugar de `docker compose run` no exemplo da seção 6.

## 1. Objetivo e fora do escopo

### Entrega
- **Tokens de API pessoais**: guardados só como hash, mostrados uma única vez, com expiração opcional e revogáveis. São a credencial que o Audio-Transcriber vai usar na fase 9.
- `usuario_atual` passa a aceitar **JWT ou token de API**; novas dependências `usuario_atual_jwt` (só JWT) e `exigir_admin`.
- **Troca de senha** pelo próprio usuário.
- **Administração de usuários**: criar usuário (inclusive outro admin), listar, ativar e desativar.
- **CLI do primeiro administrador.**
- **Regressão transversal de segurança** (antiga 1.8).

### Fora do escopo
- **Limitador de tentativas** (login, cadastro e troca de senha): **removido por decisão do usuário em 2026-12-09** (seção 8). Substitui o D14 e as menções a 429 da especificação da fase 1.
- Escopos por token (todo token tem os poderes do dono, exceto as rotas só-JWT).
- Refresh token, "esqueci a senha", e-mail transacional, MFA, SSO.
- Admin revogar tokens de outro usuário (desativar o usuário já os neutraliza).
- Usuário legado: **já entregue na fase 4** (`obter_ou_criar_usuario_legado`).
- **Telas no Streamlit** (troca de senha, tokens de API, administração): ficam para a fase 10 (B2). Nesta fase tudo é por API e CLI; o token da fase 9 é criado por `curl` (o Opus pode fazê-lo junto com o usuário).

## 2. Modelo de dados

### 2.1 `tokens_api` (migração `tokens_api`, com o próximo número livre; a fase 5 pode ocupar o `0006`)
Exatamente a tabela da seção 2.2 da especificação da fase 1, com `UTCDateTime` em todas as datas (C2):

| Coluna | Tipo | Nulo | Observação |
|---|---|---|---|
| `id` | `BIGINT UNSIGNED AUTO_INCREMENT` | não | PK |
| `usuario_id` | `BIGINT UNSIGNED` | não | FK → `usuarios.id`, `ON DELETE RESTRICT`; índice `ix_tokens_api_usuario_id` |
| `nome` | `VARCHAR(100)` | não | rótulo dado pelo dono (ex.: "Audio-Transcriber") |
| `prefixo` | `VARCHAR(16)` | não | `khub_` + 8 caracteres, não secreto, para reconhecer o token na lista |
| `token_hash` | `BINARY(32)` | não | SHA-256 do token completo; único (`uq_tokens_api_token_hash`) |
| `criado_em` | `DATETIME(6)` | não | |
| `expira_em` | `DATETIME(6)` | sim | `NULL` = não expira |
| `revogado_em` | `DATETIME(6)` | sim | `NULL` = ativo; revogação lógica, a linha fica |
| `ultimo_uso_em` | `DATETIME(6)` | sim | gravado no máximo a cada 5 minutos por token |

`usuarios` não muda: `papel`, `ativo`, `versao_token` e `senha_alterada_em` já existem.

## 3. Contratos da API

Prefixo `/api/v1`. Erros `{"detail": "..."}` sem detalhes internos; 401 com `WWW-Authenticate: Bearer`; 422 sem eco da entrada (handler já existente).

### 3.1 Esquemas (todos os `In` com `extra="forbid"`)
```
SenhaTrocarIn     { senha_atual: SecretStr, senha_nova: SecretStr }        # senha_nova: mesmas regras do cadastro (5..128, NFKC, diferente do e-mail)
UsuarioCriarIn    { email, nome(1..120), senha: SecretStr, papel: "usuario"|"admin" = "usuario" }
UsuarioAtivoIn    { ativo: bool }
TokenApiCriarIn   { nome: str(1..100), expira_em: AwareDatetime | None = None }
TokenApiOut       { id, nome, prefixo, criado_em, expira_em, revogado_em, ultimo_uso_em }
TokenApiCriadoOut(TokenApiOut) { token: str }                              # único lugar em que o token aparece
```

### 3.2 Rotas novas
| # | Método e caminho | Autenticação | Corpo → resposta | Erros |
|---|---|---|---|---|
| 1 | `POST /api/v1/usuarios/me/senha` | só JWT | `SenhaTrocarIn` → 204 | 401; 403 (token de API); 400 "Senha atual incorreta."; 422 |
| 2 | `POST /api/v1/tokens-api` | só JWT | `TokenApiCriarIn` → 201 `TokenApiCriadoOut`, com `Cache-Control: no-store` | 401; 403; 409 (limite de tokens ativos, `TOKENS_API_MAX_ATIVOS`, padrão 20); 422 (`expira_em` no passado ou sem fuso) |
| 3 | `GET /api/v1/tokens-api` | JWT ou token de API | → 200 `list[TokenApiOut]`, só do usuário autenticado, `id` decrescente | 401 |
| 4 | `DELETE /api/v1/tokens-api/{id}` | só JWT | → 204 | 401; 403; 404 "Não encontrado." para inexistente **ou de outro usuário** (mesma resposta); já revogado → 204 |
| 5 | `POST /api/v1/usuarios` | JWT de admin | `UsuarioCriarIn` → 201 `UsuarioOut` | 401; 403 (não admin ou token de API); 409 "E-mail já cadastrado."; 422 (inclusive domínio reservado) |
| 6 | `GET /api/v1/usuarios` | JWT de admin | → 200 `list[UsuarioOut]`, sem usuários de sistema, `id` crescente | 401; 403 |
| 7 | `PATCH /api/v1/usuarios/{id}` | JWT de admin | `UsuarioAtivoIn` → 200 `UsuarioOut` | 401; 403; 404 (inexistente **ou de sistema**); 409 (desativar a si mesmo ou o último admin ativo); 422 |

A rota 6 não estava na especificação da fase 1. Entra porque, sem ela, o admin não tem como descobrir o `id` para a rota 7.

### 3.3 Regras
- **Token de API não** troca senha, não cria nem revoga tokens e não administra usuários (rotas 1, 2, 4, 5, 6 e 7 → 403). Assim, um token vazado não se perpetua (D16).
- **Troca de senha:** `versao_token += 1` e `senha_alterada_em = agora`. Todos os JWT caem, inclusive o usado, e o cliente refaz o login. Os tokens de API continuam valendo, porque são credenciais separadas e revogáveis uma a uma.
- **Desativar usuário:** `versao_token += 1`. Os tokens de API dele param de valer porque `usuario_atual` confere `ativo`; reativar o usuário os reabilita.
- **Rotas já existentes** (relatos e coleções) continuam com `usuario_atual` e passam a aceitar token de API. O autor do relato vem do dono do token (regra 1 do CLAUDE.md), o que a fase 9 precisa.
- O admin **não** ganha acesso a relato privado alheio (decisão da fase 2, sem mudança).

## 4. `usuario_atual` e dependências

Ordem da seção 4 da especificação da fase 1, agora completa:
1. Cabeçalho ausente, esquema diferente de Bearer, credencial vazia ou acima de 512 caracteres → 401.
2. Começa com `khub_` → caminho **token de API**; senão → **JWT**. O formato decide o caminho; não se tenta um e depois o outro.
3. **Token de API:** SHA-256 do recebido; busca por `token_hash` junto com o dono; `hmac.compare_digest`; recusa com 401 se não encontrado, revogado, expirado (`expira_em <= agora`), dono inativo ou dono de sistema. Se válido, grava `ultimo_uso_em` quando nulo ou com mais de 5 minutos e faz commit só dessa gravação (C1).
4. Todas as falhas dão **o mesmo 401** (corpo e cabeçalhos). O motivo vai ao log só como código (`token_revogado`, `token_expirado`...), nunca com a credencial.
5. `UsuarioAutenticado` ganha `via: "jwt" | "token_api"` e `token_api_id: int | None`.

- `usuario_atual_jwt`: igual, mas credencial `khub_` válida → **403** "Acesso negado." (autenticado sem permissão). Credencial inválida continua 401.
- `exigir_admin`: `usuario_atual_jwt` + `papel == "admin"`, senão 403.

## 5. Segurança

- **Formato do token** (D8): `khub_<8>_<43>`: 8 caracteres públicos e 32 bytes de `secrets.token_bytes` em base64url sem preenchimento. Guardado só o SHA-256; irrecuperável depois da criação, nem pelo admin.
- Nunca registrar em log: senha, JWT, token, `token_hash`, `senha_hash`, cabeçalho `Authorization`, corpo de requisição. Eventos: `token_api_criado`, `token_api_revogado`, `senha_trocada`, `usuario_criado`, `usuario_ativo_alterado`, `acesso_negado`.
- Nenhuma resposta contém `token_hash`, `senha_hash` nem `argon2`; só a resposta 201 da rota 2 contém o token.
- Troca de senha: a verificação da senha atual usa o Argon2 (sem `==`).

## 6. CLI do primeiro administrador

`python -m knowledge_hub.modules.identidade.cli criar-admin --email X --nome Y [--senha-stdin]`
- Senha por `getpass` ou, com `--senha-stdin`, pela entrada padrão; **nunca** por argumento nem variável de ambiente.
- Mesmas regras e mesmo serviço do cadastro (domínio reservado recusado, 5 a 128 caracteres). Cria `papel='admin'`, `ativo=1`.
- E-mail já existente → código ≠ 0 e nada alterado. A saída nunca contém a senha.
- Uso: `printf '%s' "$SENHA" | docker compose run --rm -T api python -m knowledge_hub.modules.identidade.cli criar-admin --senha-stdin --email ... --nome ...`

## 7. Telas no Streamlit

Fora desta fase (B2): ficam para a fase 10. A `knowledge_hub_ui` não muda.

## 8. Remoção do limitador (decisão do usuário, 2026-12-09)

- Nada de `core/ratelimit.py`, nem variáveis `LOGIN_*` ou `CADASTRO_MAX_*`, nem respostas 429. Vale para login, cadastro e troca de senha (B1).
- **Risco aceito:** com o mínimo de 5 caracteres na senha (seção 12.5 da fase 1), uma senha pode ser adivinhada por tentativa e erro sem nenhum freio. Por isso **a API não pode ser exposta fora de `127.0.0.1`** sem uma nova decisão. A fase 9 respeita isso: o Audio-Transcriber fala com a API na mesma máquina.
- O que continua protegendo: hash fictício e resposta única no login (sem revelar se o e-mail existe), custo do Argon2 por tentativa, tokens de API de 256 bits (inviáveis de adivinhar).

## 9. Decisões

Recomendação em negrito. Decididas em 2026-12-09: B1 e B2 pelo usuário, B3 e B4 pelo Opus conforme a recomendação.

1. **B1 (decidido: sim, sem limitador), cadastro e troca de senha também sem limitador:** **sim, nenhum limitador na 1b** (coerente com a decisão sobre o login; mesmo risco, mesma condição de só `127.0.0.1`) vs manter um limite só no cadastro (5 por hora por IP; no Docker Desktop todos os clientes podem aparecer com o mesmo IP, o que bloquearia testes).
2. **B2 (decidido: não, telas só na fase 10), telas nesta fase:** sim, troca de senha e tokens de API no Streamlit vs **só API, com as telas na fase 10** (escolha do usuário).
3. **B3, listagem de usuários para o admin (rota 6):** **incluir** vs administrar só por `id` conhecido.
4. **B4, CLI:** **só `criar-admin` (conta nova)** vs também promover uma conta existente a admin.

## 10. Subtarefas

Cada uma com testes e a suíte inteira verde (`docker compose run --rm api pytest -q`; hoje 375). Nenhuma dependência nova.

### 1b.1 Primitivos, modelo e migração
- **Arquivos:**
  - `core/security.py`: `gerar_token_api() -> (token, prefixo, hash)` e `hash_token_api(token)`;
  - `core/config.py`: `tokens_api_max_ativos` (1..1000, padrão 20);
  - `modules/identidade/models.py`: `TokenApi`, com `token_hash` fora do `repr`;
  - `migrations/versions/<próximo número>_tokens_api.py` e `migrations/env.py`;
  - `.env.example`;
  - testes.
- **Testes:**
  - formato do token;
  - 1000 gerações sem repetição;
  - o hash tem 32 bytes e não contém o token;
  - esquema igual a `Base.metadata`;
  - ciclo `downgrade base` / `upgrade head`;
  - FK e unique funcionam.

### 1b.2 Serviço e dependências
- **Arquivos:** `modules/identidade/service.py`, `deps.py`, `schemas.py`, testes.
- **Funções:** `criar_token_api`, `listar_tokens_api`, `revogar_token_api`, `resolver_token_api`, `trocar_senha`, `criar_usuario(..., papel=...)`, `listar_usuarios`, `definir_ativo`.
- **Testes:**
  - token criado passa em `resolver_token_api`; a linha só tem hash;
  - revogado, expirado, inventado com prefixo válido, de dono inativo e de dono de sistema → 401 idêntico;
  - `ultimo_uso_em` não é regravado dentro de 5 minutos (relógio injetado);
  - limite de tokens ativos;
  - revogar token de outro usuário → mesmo erro de inexistente;
  - troca de senha: exige a atual, invalida o JWT anterior, mantém os tokens de API;
  - desativar invalida JWT e tokens, reativar reabilita;
  - não desativa a si mesmo nem o último admin;
  - token em rota só-JWT → 403;
  - não admin em `exigir_admin` → 403.

### 1b.3 Rotas
- **Arquivos:** `modules/identidade/router.py`, testes.
- **Testes:**
  - fluxo completo: admin por fixture → criar usuário → login → criar token → `me` com o token → criar relato com o token (autor = dono) → listar tokens → revogar → `me` com o token = 401;
  - só a resposta de criação traz `token`, com `no-store`;
  - nenhuma resposta traz hash nem `argon2`;
  - 403 nas rotas só-JWT com token e nas de admin com não admin;
  - 404 idêntico na revogação de token alheio;
  - `expira_em` sem fuso ou no passado → 422;
  - `PATCH` no legado → 404;
  - `autor_id` ou campo extra → 422;
  - troca de senha: atual errada → 400, nova inválida → 422, sucesso → 204, JWT antigo → 401, nova senha funciona e a antiga não;
  - corpos de erro sem `Traceback`, `sqlalchemy`, `pymysql` nem o segredo;
  - transação: o token criado é visível por outra conexão (ou pelo roteiro `curl` com consulta ao banco principal).

### 1b.4 CLI
- **Arquivos:** `modules/identidade/cli.py`, testes.
- **Testes:** seção 6:
  - cria o admin via stdin;
  - senha inválida → código ≠ 0;
  - duplicado → código ≠ 0 e nada alterado;
  - saída sem a senha;
  - o admin criado faz login.

### 1b.5 Regressão de segurança
- **Arquivos:** `tests/identidade/test_seguranca.py`.
- **Testes:**
  - com `caplog` em DEBUG: login ok e falho, criação, uso e revogação de token, troca de senha e um 422 com senha. Nenhum registro contém senha, JWT, token, hashes nem e-mail em claro;
  - `repr` de modelos e schemas sem segredo;
  - `grep -rnE "(password|senha|secret|token)\s*=\s*['\"][^'\"]{8,}" knowledge_hub migrations` sem resultado;
  - `/docs` ausente com `environment=prod`.

### Aceitação da fase (Opus)
- Suíte completa verde, sem skips; quatro serviços saudáveis.
- Migração de tokens aplicada no banco principal sem perder dados.
- Roteiro `curl`: criar token pela API, criar relato com ele e conferir o autor; revogar e receber 401.
- A interface em `127.0.0.1:8511` continua funcionando como antes (login com JWT).

## 11. Riscos

1. **Força bruta sem limitador** (seção 8): aceito só enquanto a API escuta em `127.0.0.1`.
2. **Token com os poderes do dono** sobre relatos e coleções: vazamento equivale a acesso à conta, menos senha, tokens e administração. Mitigações: expiração opcional, revogação imediata, `ultimo_uso_em` visível na tela.
3. **Mudança de `usuario_atual`** afeta todas as rotas: a suíte de relatos e coleções precisa passar inalterada, e os testes da 1a que esperam 401 para `khub_` são atualizados para tokens inválidos.
4. **Último admin:** protegido contra desativação; sem admin, só o CLI cria um.
