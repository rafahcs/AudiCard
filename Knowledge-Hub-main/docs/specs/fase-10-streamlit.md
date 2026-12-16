# Especificação da Fase 10: Interface completa no Streamlit

Status: **aprovada em 2026-12-15 com U1 a U6 (seção 11); U3 e U5 revistos pelo usuário na mesma data: "esqueci a senha" com código de recuperação, e o admin pode definir uma senha temporária para qualquer conta, sem troca obrigatória. Acréscimo 10.4 (coleções no card) aprovado na mesma data com C1 a C4 (seção 12)**
Base: CLAUDE.md (Streamlit só consome a API REST; Segurança), `docs/PLANO.md` (fase 10: "Nenhuma permissão só na UI"), `docs/specs/fase-1-identidade.md` (seção 9, "Fase 10"), `docs/specs/fase-1b-identidade.md` (B2: telas de senha, tokens e administração ficaram para esta fase), especificações das fases 2, 3, 5, 7 e 8 (telas mínimas já entregues).

O texto segue as decisões da seção 11 (U1, U2...).

## 1. Objetivo e fora do escopo

### Entrega
- **Minha conta:** dados da conta, troca de senha, código de recuperação e tokens de API (criar, listar e revogar).
- **Esqueci a senha** sem servidor de e-mail (U5): o usuário informa o e-mail, o **código de recuperação** recebido no cadastro, a senha nova e a repetição.
- **Administração**, só para admin: listar usuários, ativar e desativar, criar contas de admin e **definir uma senha temporária para qualquer conta**, para ajudar quem esqueceu a senha e perdeu o código (U3, U5).
- **Texto de usuário exibido como texto**, sem interpretar markdown (seção 5). Corrige uma falha de segurança das telas atuais.
- **Relato mais legível:** visibilidade, origem e metadados com nomes em português, sem o JSON cru (U6).
- **Testes automáticos das telas** com o `AppTest` do Streamlit (U4). Isso resolve uma pendência registrada desde a fase 2.
- **Roteiro de conferência** para você fechar as verificações visuais pendentes das fases 2 a 9 (seção 9).

### Fora do escopo
- Mudar o que as telas atuais já fazem, além do que está na seção 5 e em U6.
- Reorganizar o `app.py` atual. O código novo fica em módulos próprios (U1).
- Editar nome, e-mail ou papel de um usuário, excluir usuário ou ver o histórico de acessos.
- Recuperação de senha por e-mail: não há servidor de e-mail.
- Troca obrigatória da senha temporária no primeiro acesso: a tela recomenda a troca, mas não a obriga (U5).
- Tema visual, logotipo ou outro idioma.
- Revisão geral de segurança e documentação, que é a fase 11.

## 2. O que existe hoje (levantamento de 2026-12-15)

- `knowledge_hub_ui/app.py` (889 linhas) tem entrada, cadastro e as seções Meus relatos, Explorar, Novo relato, Coleções, Conceitos e Sugestões, com busca e "Relacionados" no relato. `client.py` cobre todas as rotas da API, **menos** troca de senha, tokens e administração.
- O JWT fica só em `st.session_state`; 401 volta ao login. A navegação é um `st.radio` na barra lateral.
- **Falha de segurança encontrada no levantamento:** títulos, nomes, descrições, termos e o conteúdo dos relatos, escritos por outros usuários, passam por `st.markdown`, `st.caption`, `st.subheader` e `st.write`, que interpretam markdown. Cerca de 30 pontos. Um título como `![](http://site-externo/x.png)` faz o navegador de quem o vê buscar uma imagem fora da rede, revelando o endereço e o momento da leitura. Links falsos também funcionam. Só os termos de conceito (`_etiqueta`) têm um escape parcial.
- Não há "esqueci a senha": quem esquece a senha só volta a entrar com alteração direta no banco. As 15 contas atuais não têm código de recuperação.
- Os testes das telas cobrem só o cliente HTTP: o Streamlit não está na imagem de testes.
- A imagem `ui` não monta o código: toda mudança exige `docker compose up -d --build --no-deps ui`.

## 3. Senha: código de recuperação e senha temporária (U5)

### 3.1 Regras
- **Usuários comuns** criam a própria senha no cadastro, como hoje, e recebem nesse momento um **código de recuperação**, mostrado uma única vez.
- **Esqueci a senha:** e-mail, código, senha nova e repetição. Não usa e-mail nem depende do admin. Depois da recuperação, a pessoa recebe um código novo, porque o antigo deixa de valer.
- **Senha temporária definida pelo admin, para qualquer conta:** quem esqueceu a senha e perdeu o código pede ajuda ao admin. Ele define uma senha temporária e a entrega à pessoa por fora do sistema. A pessoa entra com ela, e a tela recomenda trocá-la e gerar um código novo; nada é obrigatório.
- Quem já tem conta (as 15 atuais) gera o código em "Minha conta". Até gerar, vê um aviso a cada entrada.

### 3.2 O código de recuperação
- 20 caracteres do alfabeto base32 de Crockford (100 bits), em grupos: `XXXXX-XXXXX-XXXXX-XXXXX`. Ao conferir, ignora caixa, espaços e hífens.
- Guardado só como SHA-256, como os tokens de API (com 100 bits, adivinhar é inviável mesmo sem limitador de tentativas). Nem o admin consegue vê-lo.
- Um código por conta: gerar outro invalida o anterior.

### 3.3 Modelo de dados: migração `0012_recuperacao_senha`
| Coluna nova em `usuarios` | Tipo | Regra |
|---|---|---|
| `codigo_recuperacao_hash` | `BINARY(32)` NULL | SHA-256 do código normalizado |
| `codigo_recuperacao_gerado_em` | `DATETIME(6)` NULL | UTC |

### 3.4 API
| Rota | Autenticação | Corpo → resposta | Regras |
|---|---|---|---|
| `POST /api/v1/auth/cadastro` (muda) | nenhuma | igual → 201 `UsuarioOut` **+ `codigo_recuperacao`**, com `Cache-Control: no-store` | único momento, além das rotas abaixo, em que o código aparece |
| `POST /api/v1/auth/recuperar-senha` (nova) | nenhuma | `{ email, codigo: SecretStr, senha_nova: SecretStr }` → 200 `{ codigo_recuperacao }`, `no-store` | ver abaixo |
| `POST /api/v1/usuarios/me/codigo-recuperacao` (nova) | só JWT | `{ senha_atual: SecretStr }` → 200 `{ codigo_recuperacao }`, `no-store` | senha atual errada → 400; token de API → 403 |
| `PUT /api/v1/usuarios/{id}/senha` (nova) | JWT de admin | `{ senha_nova: SecretStr }` → 204 | qualquer conta, menos a própria; ver abaixo |
| `GET /api/v1/usuarios/me` (muda) | JWT ou token | `UsuarioOut` **+ `tem_codigo_recuperacao`** | |

**`recuperar-senha`:**
- E-mail inexistente, código errado, conta sem código, conta inativa ou de sistema → **o mesmo 400** "E-mail ou código de recuperação inválido.", com o mesmo trabalho de conferência, para não revelar se o e-mail existe.
- Senha nova com as regras do cadastro → 422 sem eco.
- Sucesso, numa transação com a linha do usuário travada (`FOR UPDATE`), para o código ser usado uma vez só:
  - grava o hash Argon2 e `senha_alterada_em`;
  - faz `versao_token += 1` (as sessões abertas caem);
  - gera e devolve o código novo.
- Os tokens de API continuam valendo, como na troca de senha. A tela lembra que eles podem ser revogados em "Minha conta".

**`PUT /usuarios/{id}/senha`:**
- O próprio admin → 409 "Use a troca de senha da sua conta."
- Inexistente ou de sistema → 404; token de API → 403.
- Efeito: hash Argon2 novo, `senha_alterada_em`, `versao_token += 1` (as sessões abertas da pessoa caem; os tokens de API continuam). O código de recuperação da pessoa não muda; ela gera outro em "Minha conta" se o perdeu.
- Mesmas regras de senha do cadastro → 422 sem eco. Conta inativa: permitido, e a conta continua inativa.

**Logs:** eventos `codigo_recuperacao_gerado`, `senha_recuperada`, `recuperacao_recusada` e `senha_definida_por_admin` (com os ids do admin e da conta), só com ids. Nunca e-mail, senha ou código.

## 4. Telas novas

Duas entradas novas na barra lateral: **"Minha conta"** para todos e **"Administração"** só quando `GET /api/v1/usuarios/me` diz `papel = "admin"`. Esconder a entrada é só apresentação: quem decide é a API, e um 403 aparece como mensagem.

### 4.1 Entrada
- Abas **"Entrar"**, **"Cadastrar"** e **"Esqueci a senha"**.
- **Cadastrar:** depois do 201, mostra o código de recuperação em `st.code`, com o aviso "Guarde este código num lugar seguro. Ele é a única forma de recuperar sua senha e não será mostrado de novo." O botão "Guardei o código" leva ao login.
- **Esqueci a senha:** e-mail, código, senha nova e "Repita a senha nova". Repetição diferente é recusada na tela, sem chamar a API. Depois do sucesso, mostra o código novo da mesma forma.

### 4.2 Minha conta
- **Dados:** nome, e-mail e papel, lidos de `GET /api/v1/usuarios/me`.
- **Trocar senha:** campos "Senha atual", "Senha nova" e "Repita a senha nova", com `type="password"`.
  - A repetição diferente é recusada na tela, antes da chamada. Isso é conferência de digitação, não permissão.
  - 204 → sai da conta com o aviso "Senha alterada. Entre novamente com a senha nova." e lembra que os tokens de API continuam valendo.
  - 400 e 422 → mensagem da API.
- **Código de recuperação:** diz se a conta tem um. "Gerar novo código" pede a senha atual e mostra o código uma vez. Sem código, aparece um aviso no topo da tela após cada entrada.
- **Tokens de API:**
  - Lista com nome, prefixo, criado em, expira em, último uso e situação (ativo, expirado ou revogado).
  - Criar: nome e, opcionalmente, data de expiração.
  - O token aparece **uma única vez**, em `st.code`, com o aviso "Copie agora: ele não será mostrado de novo." Some quando a pessoa clica em "Já copiei", muda de seção ou sai. Nunca vai para log, URL nem disco.
  - Revogar pede confirmação.
  - 409 do limite de tokens → mensagem da API.
  - Explica que o token serve para integrações como o Audio-Transcriber e que este pode ser conectado pelo script dele.

### 4.3 Administração (só admin)
- **Lista de usuários:** nome, e-mail, papel, ativo e criado em.
- **Criar conta de admin:** e-mail, nome e senha inicial. Usuários comuns se cadastram sozinhos (U3).
- **Ativar e desativar:** pede confirmação ao desativar e avisa que isso derruba as sessões e tokens da pessoa. Os 409 da API (a si mesmo, último admin) aparecem como vieram.
- **Definir senha temporária:** em qualquer linha, menos a do próprio admin, com confirmação. A tela lembra de entregar a senha à pessoa por fora do sistema e de recomendar que ela a troque e gere um código novo.

## 5. Texto de usuário (correção de segurança)

- Função única `seguro(texto)` em `knowledge_hub_ui`, que escapa **todos** os caracteres que o markdown do Streamlit interpreta (inclusive `!`, `[`, `]`, `(`, `)`, `<`, `>`, `:`, `$` e `~`) e quebras de linha usadas para montar estrutura.
- Todo texto vindo da API e escrito por um usuário passa por ela antes de `st.markdown`, `st.caption`, `st.subheader`, `st.info`, `st.error` e afins:
  - títulos, trechos, nomes, descrições, termos e mensagens que embutem esses valores;
  - inclusive o `:blue-badge[...]` dos conceitos.
- O **conteúdo** do relato é mostrado como texto, preservando as quebras de linha: escapado, ou com `st.text`, se a leitura ficar boa.
- As mensagens de erro da API (`detail`) também passam por `seguro`, porque algumas repetem valores do usuário.
- Teste que percorre o código-fonte da interface e falha se um texto vindo da API chegar a uma função de markdown sem `seguro`. Pode ser por AST, como os testes atuais da interface, ou por uma lista explícita de chamadas.

## 6. Relato mais legível (U6)

- **Visibilidade com nomes:** "Só eu", "Membros das coleções" e "Todos os usuários", nas listas, no relato e no formulário. O valor enviado à API não muda.
- **Origem:** "Escrito aqui", "Enviado pelo Audio-Transcriber" ou "Importado do Audio-Transcriber", a partir de `fonte`.
- **Metadados** em lista de rótulo e valor ("Relator", "Prioridade", "Origem do problema", "URL", "Resposta da equipe", "Arquivo", "Status"), escapados. Chave desconhecida aparece com o próprio nome.

## 7. Segurança

- **Nenhuma permissão só na UI:** esconder "Administração" e botões é apresentação. A API decide, e os testes chamam as rotas com um usuário comum para provar o 403.
- **Credenciais:** senha, código de recuperação, JWT e token de API nunca vão para log, URL, `st.query_params` ou mensagem de erro. O token e o código recém-criados vivem em `st.session_state` só até serem dispensados.
- **Saída da conta:** "Sair" apaga do `session_state` o JWT, o token e o código recém-criados e as listas carregadas.
- **O código de recuperação vale como uma senha:** quem tem o e-mail e o código de alguém entra na conta. A tela diz isso ao mostrá-lo.
- Os formulários de senha usam `st.form` com `clear_on_submit=True`, para a senha não ficar no campo depois do envio.

## 8. Subtarefas

Uma por vez, com revisão do Opus entre elas.

### 10.1 API: código de recuperação e senha definida pelo admin
- **Arquivos:** `migrations/versions/0012_recuperacao_senha.py`; `core/security.py` (geração e normalização do código, se couber ali); `modules/identidade/{models,schemas,service,router,deps}.py`; testes em `tests/identidade/` e `tests/test_migrations.py`.
- **Testes:**
  - cadastro devolve o código uma vez, com `no-store`; só o SHA-256 fica no banco; nenhuma outra resposta o contém;
  - recuperação: código certo troca a senha, derruba o JWT antigo, mantém os tokens de API e devolve um código novo; o código usado não vale mais; o código antigo não vale depois de gerar outro;
  - caixa, espaços e hífens ignorados no código;
  - mesmo 400 (corpo e cabeçalhos) para e-mail inexistente, código errado, conta sem código, inativa e de sistema;
  - duas recuperações simultâneas com o mesmo código → uma 200 e uma 400;
  - gerar código em "Minha conta": senha atual errada → 400; token de API → 403;
  - `PUT /usuarios/{id}/senha` para conta comum e para conta de admin: a senha nova entra, a antiga não, o JWT antigo da pessoa dá 401 e os tokens de API dela continuam; 409 para si mesmo; 404 para inexistente ou de sistema; 403 para token de API e para usuário comum; conta inativa continua inativa;
  - nenhuma senha, código ou hash em respostas e logs; 422 sem eco;
  - ciclo `downgrade` / `upgrade` da migração.

### 10.2 Testes das telas e texto seguro
- **Arquivos:**
  - `pyproject.toml`: `streamlit` no grupo `dev`;
  - `constraints.txt`: `streamlit` e as dependências dele, com as mesmas versões de `docker/ui/constraints.txt`, para os testes rodarem com a versão da imagem `ui`;
  - `knowledge_hub_ui/app.py`: só a troca para `seguro`, mais U6;
  - módulo novo com `seguro`;
  - testes novos em `tests/ui/`.
- **Testes com `AppTest`** e `httpx.MockTransport` ou uma API falsa; nada de rede real:
  - entrar, errar a senha, 401 no meio da sessão volta ao login, sair limpa a sessão;
  - navegar pelas seis seções atuais sem exceção;
  - um título, nome e conteúdo com `![](http://x/y.png)`, link e HTML aparecem literalmente, sem virar imagem, link ou HTML;
  - nomes da visibilidade e da origem, metadados em lista.
- **Atenção:** a imagem de testes fica maior. Se o firewall bloquear a instalação, parar e relatar.

### 10.3 Minha conta e Administração
- **Arquivos:**
  - `knowledge_hub_ui/client.py`: as rotas de senha, tokens e usuários;
  - `knowledge_hub_ui/conta.py` e `knowledge_hub_ui/admin.py` (novos);
  - `app.py`: só as duas entradas da barra lateral e a limpeza ao sair;
  - testes.
- **Testes:**
  - cliente: cada rota nova, com os códigos de erro da API;
  - telas com `AppTest`:
    - repetição de senha diferente não chama a API;
    - troca com sucesso sai da conta;
    - token mostrado uma vez e some ao dispensar, mudar de seção ou sair;
    - revogar pede confirmação;
    - usuário comum não vê "Administração";
    - cadastro e "Esqueci a senha" mostram o código uma vez e o escondem depois de "Guardei o código";
    - repetição diferente em "Esqueci a senha" não chama a API;
    - sem código, aviso em "Minha conta"; gerar código pede a senha atual;
    - o admin cria conta de admin, desativa (com confirmação), reativa e define senha temporária em conta comum e de admin, nunca na própria;
    - os 409 aparecem como vieram;
  - senha e token ausentes de logs e do `session_state` depois de dispensados.

## 9. Aceitação

**Opus:**
- Suíte completa verde, sem skips, incluindo os testes novos das telas; quatro serviços saudáveis; imagem `ui` reconstruída.
- Roteiro com a API real e contas temporárias:
  - troca de senha pela tela derruba a sessão e a senha nova entra;
  - token criado pela tela conecta o Audio-Transcriber e é revogado pela tela;
  - cadastro pela tela mostra o código; "Esqueci a senha" com ele troca a senha e entrega um código novo; o código usado não serve mais;
  - admin cria uma conta de admin; define senha temporária para uma conta comum, que entra com ela; desativa e reativa;
  - usuário comum recebe 403 se chamar as rotas de admin;
  - relato com markdown malicioso aparece como texto para outro usuário;
  - nenhum segredo nos logs da API e da interface.
- Contas e relatos temporários apagados no fim.

**Você** (em http://127.0.0.1:8511), fechando também as verificações pendentes das fases anteriores:
1. **Fases 2 e 4:** entrar com Ana e Bruno. Ana vê 10 relatos migrados e Bruno vê 9. Criar, editar e excluir um relato seu.
2. **Fase 3:** criar uma coleção coletiva, adicionar um membro e um relato com visibilidade "Membros das coleções", e conferir que o membro vê o relato.
3. **Fase 5:** criar um conceito com sinônimo e ligar a um relato; a busca pelo sinônimo encontra o relato.
4. **Fase 7:** buscar por um assunto com palavras diferentes das do relato.
5. **Fase 8:** dois relatos públicos do mesmo tema, em contas diferentes, geram uma sugestão; confirmar e ver em "Relacionados".
6. **Fase 9:** enviar um relato pelo Audio-Transcriber e vê-lo aqui com a origem "Enviado pelo Audio-Transcriber".
7. **Fase 10:** gerar seu código de recuperação, usar "Esqueci a senha", trocar a senha, criar e revogar um token e, como admin, administrar uma conta.

## 10. Riscos

1. **Imagem de testes maior** com o Streamlit (pandas, pyarrow). A instalação depende do PyPI; a imagem `ui` já instalou essas versões, então o firewall não deve bloquear.
2. **`AppTest` não cobre o navegador:** botão de copiar, aparência e rolagem continuam na conferência visual.
3. **Código de recuperação vale como senha:** com o e-mail e o código de alguém, entra-se na conta. Por isso ele aparece uma vez, fica só como hash e é trocado a cada uso.
4. **Quem perde a senha e o código** depende do admin, que define uma senha temporária. A tela insiste em guardar o código e avisa quem ainda não tem, para isso ser raro.
5. **As 15 contas atuais começam sem código:** ficam sem recuperação até gerarem um em "Minha conta".
6. **Senha temporária** é conhecida pelo admin que a definiu até a pessoa trocá-la, e a troca não é obrigatória (U5). Um admin mal-intencionado pode entrar na conta de alguém definindo uma senha nova; a pessoa percebe porque a senha dela para de funcionar, e o log registra quem fez.
7. **Escapar markdown muda a aparência** de textos que usavam `**negrito**` de propósito: passam a aparecer com os asteriscos. É o preço de não interpretar texto de outros usuários.
8. **`app.py` grande:** as telas novas ficam em módulos próprios para não crescer mais; reorganizar o resto fica para depois.

## 11. Decisões

Adotada a opção em negrito em todas, decididas pelo usuário em 2026-12-15. U3 e U5 foram revistos pelo usuário na mesma data.

1. **U1, navegação:** **duas entradas novas no menu atual da barra lateral, com o código novo em módulos próprios** vs refazer a navegação com as páginas nativas do Streamlit (`st.navigation`), mexendo em todas as telas.
2. **U2, tokens de API na tela:** **criar, listar e revogar, com o token mostrado uma única vez** vs só listar e revogar, criando tokens apenas pelo script do Audio-Transcriber.
3. **U3, administração (revista):** **listar, ativar e desativar usuários e criar contas de admin; usuários comuns se cadastram sozinhos.** A recomendação inicial era criar qualquer conta, sem mudar o papel. A rota `POST /usuarios` da 1b continua aceitando `papel = "usuario"`, para quando o cadastro estiver fechado (`CADASTRO_ABERTO=false`), mas a tela não oferece.
4. **U4, testes das telas:** **`AppTest` do Streamlit na imagem de testes** (imagem maior, telas testadas de verdade) vs só os testes do cliente HTTP, como hoje, e conferência visual.
5. **U5, senha esquecida (revista):** **código de recuperação entregue no cadastro, e "Esqueci a senha" com e-mail, código, senha nova e repetição; para quem perdeu a senha e o código, o admin define uma senha temporária para qualquer conta, sem troca obrigatória.** Recusadas: "Esqueci a senha" só com e-mail e senha nova (quem soubesse o e-mail tomaria a conta), e senha temporária só para admins com troca obrigatória (versão intermediária, retirada pelo usuário). Considerado: pedido aprovado pelo admin.
6. **U6, relato mais legível:** **nomes em português para visibilidade e origem e metadados em lista** vs manter os valores técnicos e o JSON.

## 12. Acréscimo 10.4: coleções no card do relato

Pedido do usuário em 2026-12-15, depois da aceitação da 10.3. Decisões C1 a C4 aprovadas na mesma data, todas conforme a recomendação.

### 12.1 Objetivo
O card de relato mostra as coleções de que o relato faz parte, quando houver alguma que quem está vendo pode ver.

### 12.2 API: `GET /api/v1/colecoes-dos-relatos` (nova, C1)
| Parâmetro | Regra |
|---|---|
| `ids` | lista separada por vírgula de 1 a 100 inteiros positivos; repetidos contam uma vez; fora disso → 422 sem eco |
| Autenticação | JWT ou token de API, como as outras rotas de leitura |

- Resposta 200: `[{ "relato_id": int, "colecoes": [{ "id": int, "nome": str, "tipo": "pessoal" | "coletiva" }] }]`, só para os relatos que têm pelo menos uma coleção listável, ordenada por `relato_id`; as coleções por nome e id.
- **Regra de acesso (C2):** a mesma de `GET /relatos/{id}/colecoes`. Entram só as coleções de que o usuário é **membro**, e só para relatos que ele **enxerga**. A visibilidade é filtrada dentro do SQL, com `relatos.service.subconsulta_visiveis(usuario_id)`, em **uma única consulta** para todos os ids.
- Id inexistente, invisível ou sem coleção é omitido, sem erro: a resposta não revela se o relato existe.
- **Fronteira de módulos:** a rota e a consulta ficam em `modules/colecoes`; de `relatos` só se usa o serviço (`subconsulta_visiveis`). Caminho próprio, porque `/relatos/colecoes` colidiria com `/relatos/{relato_id}` e `/colecoes/...` com `/colecoes/{colecao_id}`.

### 12.3 Interface
- Uma linha a mais no card, entre a legenda (autor, visibilidade e data) e o trecho, **só quando há coleção**: `📁` seguido de etiquetas com os nomes, cada nome passado por `seguro()`.
- **C3:** até 3 etiquetas, na ordem da API; acima disso, "+N". A lista completa continua no relato aberto.
- **C4:** coleção pessoal e coletiva com a mesma aparência.
- Vale para Meus relatos, Explorar (inclusive resultados de busca) e a lista de relatos de um conceito. Na lista de relatos de uma coleção, essa mesma coleção não aparece no card. "Relacionados" fica como está.
- Uma chamada por lista carregada (e por "Carregar mais"), com os ids da página. O resultado fica em `st.session_state` junto com a lista e é descartado quando a lista é recarregada ou quando um relato é adicionado ou removido de uma coleção. Falha da rota não impede a lista: os cards aparecem sem a linha.
- `knowledge_hub_ui/client.py` ganha `colecoes_dos_relatos(ids)`.

### 12.4 Subtarefa 10.4
- **Arquivos:** `modules/colecoes/{schemas,service,router}.py`, `main.py` se a rota precisar de registro próprio, `knowledge_hub_ui/{client,app}.py`, `tests/colecoes/`, `tests/ui/` (API falsa e testes de tela). Sem migração e sem dependência nova.
- **Testes da API:**
  - só coleções de que o usuário é membro; a coleção pessoal de outra pessoa nunca aparece, nem para relato público;
  - coleção coletiva da qual o usuário saiu deixa de aparecer;
  - relato invisível, inexistente ou sem coleção é omitido; a resposta para id inexistente e para id invisível é igual;
  - ids repetidos, 100 ids aceitos, 101 ids, vazio, negativo e não numérico → 422 sem eco;
  - token de API funciona; sem autenticação → 401;
  - uma única consulta SQL de leitura para vários ids (contar as instruções executadas);
  - nenhum embedding nem conteúdo de relato é carregado.
- **Testes das telas (`AppTest`):**
  - a linha aparece só quando há coleção; até 3 etiquetas, e "+N" acima disso;
  - nome de coleção com markdown aparece como texto;
  - na lista de uma coleção, ela mesma não aparece no card;
  - adicionar o relato a uma coleção atualiza a linha;
  - falha da rota não derruba a lista;
  - o teste de AST continua cobrindo o código novo.

### 12.5 Decisões
1. **C1, origem dos dados:** **rota nova que responde por vários relatos de uma vez** vs só na interface, chamando a rota atual uma vez por card.
2. **C2, quais coleções:** **só as de que quem está vendo é membro** vs todas (revelaria nome e existência da coleção pessoal de outra pessoa).
3. **C3, quantas etiquetas:** **até 3 e "+N"** vs todas sempre.
4. **C4, pessoal e coletiva:** **iguais no card** vs cores diferentes.
