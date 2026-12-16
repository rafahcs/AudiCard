# ADR 0004: Identidade (fase 1)

Data: 2026-12-03 · Status: aceita; limitador de tentativas removido em 2026-12-09 (ver o fim) · Detalhes: `docs/specs/fase-1-identidade.md` (seção 12)

## Decisão

- Senhas com Argon2id (`argon2-cffi`); JWT HS256 (`PyJWT`), com validade de 8 horas e sem refresh token. Trocar a senha ou desativar a conta invalida os JWT, por meio de `versao_token`.
- Tokens de API no formato `khub_...`, guardados como SHA-256, mostrados uma única vez, revogáveis, com expiração opcional e sem escopos. Não servem para trocar senha, gerenciar tokens nem administrar usuários.
- **Cadastro aberto** (decisão do usuário), com papel sempre `usuario`, limite por IP e o interruptor `CADASTRO_ABERTO`. Administradores são criados por um administrador ou, o primeiro, pelo CLI.
- Papéis `usuario` e `admin`. O administrador não ganha acesso a relato privado alheio.
- Rotas de negócio sob `/api/v1`; o `/health` fica na raiz.
- O usuário "legado" é marcado como `sistema` e nunca autentica. O domínio `knowledge-hub.invalid` é reservado.

## Consequências

- Com cadastro aberto, a visibilidade `publico` alcança qualquer pessoa que crie uma conta. Expor a API fora de `127.0.0.1` exige rever essa decisão.
- O limitador de tentativas fica em memória: vale só para um processo e zera ao reiniciar.
- O cadastro revela se um e-mail já existe (409). Esse risco foi aceito.

## Alteração de 2026-12-09

Por decisão do usuário, não há limitador de tentativas no login, no cadastro nem na troca de senha. As menções acima a limite por IP e a limitador em memória deixam de valer. Risco aceito com uma condição: a API não pode ser exposta fora de `127.0.0.1` sem nova decisão (`docs/specs/fase-1b-identidade.md`, seção 8).
