# ADR 0002: Identidade, visibilidade e confirmação de sugestões

Data: 2026-12-02 · Status: aceita

## Decisão

1. **Autenticação**: usuários locais, senhas com Argon2, login emitindo JWT. Integrações (Audio-Transcriber) usam tokens de API pessoais, armazenados como hash e revogáveis; o autor de um relato criado por token é o dono do token. SSO fica para versão futura.
2. **Visibilidade de relato**:
   - `privado`: só o autor.
   - `colecao`: o autor e os membros das coleções coletivas que contêm o relato.
   - `publico`: todo usuário autenticado.
   Relatos migrados dos JSON entram como `privado`.
3. **Sugestões de relacionamento**: qualquer um dos dois autores pode confirmar ou rejeitar, desde que tenha permissão de ver os dois relatos. Sugestões só são geradas e mostradas entre relatos visíveis a quem as recebe.

## Consequências

- A política de acesso central é a única fonte dessas regras e é aplicada no SQL de listagem, busca e sugestões.
- Adicionar um relato `privado` a uma coleção coletiva não o expõe aos membros.
