# Especificação da Fase 9: Integração com o Audio-Transcriber

Status: **implementada e aceita pelo Opus em 2026-12-14, falta a verificação do usuário;** **decisões A1 a A6 aprovadas em 2026-12-14 conforme a recomendação (seção 10); alterações no Audio-Transcriber (seção 5) autorizadas pelo usuário na mesma data** · Autor: Opus · Implementação: Sonnet
Base: CLAUDE.md (regras 1, 7, 9 e 10; Segurança), ADR 0002 (tokens de API para integrações), `docs/specs/fase-1b-identidade.md` (token de API, só `127.0.0.1`), `docs/specs/fase-2-relatos.md` (campo `fonte`), `docs/specs/fase-4-migracao-json.md` (importador dos JSON), `docs/PLANO.md` (fase 9: "Autor vem do token; JSON local continua sendo salvo"; risco 7).

O texto segue as decisões da seção 10 (A1, A2...).

## 1. Objetivo e fora do escopo

### Entrega
- No Audio-Transcriber, depois de revisar o relato estruturado, o usuário clica em **"Enviar ao Knowledge Hub"** e o relato é criado pela API REST, com o token de API dele.
- O **autor é o dono do token**. O nome digitado em "Seu nome" vai só como informação, nos metadados.
- **Enviar duas vezes não duplica**, nem por clique repetido, nem por repetição depois de um tempo esgotado.
- O **importador da fase 4 não duplica** um relato já enviado pela API.
- O Audio-Transcriber funciona exatamente como hoje quando a integração não está configurada ou o Knowledge Hub está fora do ar.
- Um script que cria o token e o grava no `.env` do Audio-Transcriber, porque a tela de tokens só chega na fase 10.

### Fora do escopo
- Enviar áudio, transcrição bruta ou segmentos: só o relato revisado.
- Enviar em lote os JSON antigos: isso já é feito pelo importador da fase 4.
- Atualizar no Knowledge Hub um relato já enviado, ou trazer alterações de volta. Depois do envio, a edição é no Knowledge Hub.
- Fila de reenvio automático no Audio-Transcriber.
- Corrigir limitações conhecidas do Audio-Transcriber, inclusive "Confirmar e Salvar" não regravar o JSON (A2).
- Login ou controle de acesso no Audio-Transcriber; a interface antiga em `frontend/`.

## 2. O que existe hoje (levantamento de 2026-12-14, só leitura)

**Audio-Transcriber** (`Downloads/Audio-Transcriber-main`, sem repositório git na pasta):
- A interface (`app/streamlit_app.py`, 8501) chama o backend (`app/main.py`, 8000). Os dois rodam no Windows, em `127.0.0.1`, iniciados por `scripts/run_dev.ps1`. Há também um backend em contêiner do DDEV, nas portas 8001 e 8002.
- `POST /structure-report` chama o Ollama, **grava o JSON na hora** (status "Bruto") e devolve os campos mais `file`, o caminho do arquivo `AAAA-MM-DD_<8 hex>.json`.
- A revisão (prioridade, origem, texto, URL) acontece **depois** da gravação. "Confirmar e Salvar" só muda a sessão e não regrava o arquivo (limitação registrada no guia do projeto). Logo, **o texto revisado não existe em nenhum arquivo**.
- O backend não tem autenticação e aceita CORS de qualquer origem.
- `config/settings.py` lê o `.env` e **recusa chave desconhecida**: uma variável nova no `.env` sem o campo correspondente impede o backend de subir (testado com a versão instalada, pydantic-settings 2.14.0). Hoje não há `.env` na pasta.
- O `.dockerignore` não lista o `.env`. Como o `Dockerfile` faz `COPY . .`, um `.env` iria para dentro da imagem.
- `requests` já é dependência. Não há testes automatizados nem `pytest` instalado.

**Knowledge Hub:**
- `POST /api/v1/relatos` e `GET /api/v1/usuarios/me` já aceitam token de API (fase 1b).
- **Falha a corrigir:** a fase 2 definiu `fonte = 'integracao'` para relato criado por token de API, mas `relatos.service.criar` grava sempre `'manual'`. A fase 1b não ajustou isso e a revisão não percebeu. Nenhum dado foi afetado: não há tokens no banco.
- O importador da fase 4 reconhece arquivos só por `importacoes_json`. Um relato enviado pela API e depois importado do JSON **seria duplicado**.

## 3. Princípios

1. **O token fica só no servidor da interface.** Quem fala com o Knowledge Hub é o processo Python do Streamlit, não o backend nem o navegador. Uma rota de envio no backend, com CORS aberto e sem autenticação, deixaria qualquer página aberta no navegador criar relatos em nome do dono do token.
2. **Só esta máquina.** O cliente aceita apenas endereços `http://` de `127.0.0.1`, `localhost` ou `::1`, não segue redirecionamentos e ignora proxy do sistema. Um proxy corporativo receberia o token e o relato.
3. **Falha no envio não afeta o Audio-Transcriber.** O JSON já foi salvo, o relato continua na tela e o usuário pode tentar de novo.
4. **Mudança aditiva.** Sem configuração, nenhum elemento novo aparece na tela e nenhuma chamada nova é feita.
5. **O JSON nunca é alterado** (regra 10). O cliente só usa o nome do arquivo e não abre a pasta `data/reports`.

## 4. Alterações no Knowledge Hub

### 4.1 Modelo de dados: migração `0011_relatos_chave_externa`
| Coluna nova em `relatos` | Tipo | Regra |
|---|---|---|
| `chave_externa` | `VARCHAR(120)` `ascii_bin`, NULL | identificador do relato no sistema de origem; `UNIQUE (autor_id, chave_externa)` |

- A unicidade é **por autor**: a chave de um usuário não bloqueia outro nem revela que o relato existe.
- Linhas existentes ficam com NULL. Ciclo `downgrade base` / `upgrade head` testado.

### 4.2 `POST /api/v1/relatos`
- `RelatoCriarIn` ganha `chave_externa: str | None = None`, que segue `[A-Za-z0-9._:-]{1,120}`. O `PATCH` não a aceita e nenhuma resposta a devolve.
- **`fonte`** é definida pelo backend conforme a credencial: `token_api` → `'integracao'`; `jwt` → `'manual'`. Continua recusada no corpo (422).
- **Repetição:** se o autor já tem um relato com a mesma chave, a resposta é **200** com o relato existente, sem alterar nada, mesmo que o corpo seja diferente, e sem job novo na fila. Relato novo continua **201**.
- **Corrida:** duas requisições simultâneas com a mesma chave criam um relato só, uma com 201 e a outra com 200. O `INSERT` roda em savepoint; se violar a unicidade, o relato é relido **com trava de leitura** (`FOR SHARE`), porque a leitura comum do `REPEATABLE READ` pode não enxergar a linha recém-confirmada. Só a violação desse índice é tratada assim; outro `IntegrityError` segue como erro. Deadlock, espera de trava esgotada ou disputa repetida (3 tentativas) → **503** genérico; repetir o envio é seguro.
- Relato excluído no Knowledge Hub e enviado de novo é criado novamente: o envio é um ato explícito do dono.
- Sem `chave_externa`, nada muda para quem já usa a rota.

### 4.3 Importador da fase 4
- Nova ação **`ja_integrado`**: se o arquivo não está em `importacoes_json` e existe relato com `chave_externa = 'audio-transcriber:<arquivo>'`, de qualquer autor, o arquivo não é importado e aparece no relatório.
- A consulta é uma função de sistema em `relatos.service` que recebe as chaves e devolve só as que existem. Nenhuma rota a usa, com teste, como nas outras funções de sistema.
- Arquivo já importado segue o fluxo atual, sem mudança.

## 5. Alterações no Audio-Transcriber (autorizadas em 2026-12-14, só os arquivos da tabela)

**Pasta de trabalho (decisão do usuário, 2026-12-14):** as alterações são feitas na cópia `Aplicacao-Teste/Audio-Transcriber-main`, dentro do repositório. A pasta original, `Downloads/Audio-Transcriber-main`, **não é alterada**. A cópia foi conferida por SHA-256 com a original antes do início.

Consequências:
- A integração só existe quando o Audio-Transcriber é iniciado pela cópia. A original e a cópia usam as mesmas portas (8000 e 8501), então só uma roda por vez.
- Relatos novos feitos na cópia são salvos no `data/reports` dela. O importador da fase 4 continua lendo a pasta definida em `AUDIO_TRANSCRIBER_REPORTS`; para importar os da cópia, o usuário precisa mudar essa variável. Os 24 arquivos são iguais e têm os mesmos nomes, então a troca não os duplica.
- `.venv/`, `data/` e `.env` da cópia ficam fora do git pelo `.gitignore` dela. O envio pelo site do GitHub não aplica o `.gitignore`.

| Arquivo | Tipo | Alteração |
|---|---|---|
| `services/knowledge_hub_client.py` | novo | cliente REST (5.1) |
| `scripts/conectar_knowledge_hub.py` | novo | cria o token e grava no `.env` (5.3) |
| `tests/unit/test_knowledge_hub_client.py`, `tests/unit/test_conectar_knowledge_hub.py` | novos | testes com `unittest`, da biblioteca padrão (mais `tests/unit/servidor_falso.py`, `tests/unit/test_tela_knowledge_hub.py` e os `__init__.py`) |
| `config/settings.py` | 2 campos | `knowledge_hub_url: str = "http://127.0.0.1:8010"` e `knowledge_hub_token: SecretStr = SecretStr("")` |
| `app/streamlit_app.py` | trechos novos | estado na barra lateral e botão de envio (5.2) |
| `app/state/session.py` | trecho novo | resultado do envio na sessão, limpo em "Novo relato" e quando outro relato é estruturado |
| `.dockerignore` | 1 linha | `.env`, para o token não entrar na imagem |
| `docs/GUIA_DO_PROJETO.md` | seção nova | como conectar, enviar e desconectar |

`app/main.py`, `core/`, `requirements.txt`, `Dockerfile`, `scripts/run_dev.*` e `data/` **não mudam**. Nenhuma dependência nova.

Antes de alterar, o Opus guarda uma cópia dos arquivos da tabela que já existem em `Downloads/Audio-Transcriber-backup-fase9/`, porque a pasta não tem git. A volta atrás é restaurar essa cópia e apagar os arquivos novos.

### 5.1 Cliente
- `requests.Session` com `trust_env = False` (sem proxy do ambiente), `allow_redirects=False` e tempo limite de 3 s para conectar e 15 s para ler.
- URL fora dos endereços do princípio 2, ou com usuário e senha embutidos, dá erro de configuração antes de qualquer chamada.
- `conta()` → `GET /api/v1/usuarios/me`, com o nome da conta dona do token.
- `enviar(relato, visibilidade)` → `POST /api/v1/relatos`:

| Campo enviado | Origem |
|---|---|
| `titulo` | primeiros 80 caracteres do texto, cortados no último espaço, com "…" (mesma regra M4 da fase 4) |
| `conteudo` | texto revisado na tela |
| `visibilidade` | escolha na tela, com padrão `privado` (A3) |
| `ocorrido_em` | `data` do relato, com o fuso da máquina |
| `chave_externa` | `audio-transcriber:<nome do arquivo>`, só o nome, aceitando caminho com `\` ou `/` |
| `metadados` | `relator`, `arquivo`, `status` = "Corrigido", `prioridade`, `origem`, `url`, `resposta_dev` |

- Não envia `autor_id` nem `fonte`.
- Erros viram mensagens próprias, sem corpo da resposta, URL, token nem exceção:

| Situação | Mensagem |
|---|---|
| 201 | "Relato enviado ao Knowledge Hub." |
| 200 | "Este relato já tinha sido enviado. Para corrigir, edite no Knowledge Hub." |
| 401 | "O Knowledge Hub recusou o token. Conecte de novo." |
| 422 | "O Knowledge Hub não aceitou os dados do relato. Confira o texto e a URL." |
| sem conexão, tempo esgotado ou 5xx | "Knowledge Hub indisponível. O relato continua salvo neste computador; tente de novo." |
| outro código | "Não foi possível enviar o relato." |

- O log registra só o evento e o código HTTP. Nunca o token, o cabeçalho ou o texto do relato.

### 5.2 Tela
- **Barra lateral**, só com token configurado: "Knowledge Hub: conectado como **Ana Souza**", ou "indisponível", ou "token recusado". O resultado fica guardado por 60 s, para não consultar a cada interação. Serve para o usuário ver em nome de quem vai enviar.
- **Relato estruturado**, abaixo dos botões atuais: seletor "Quem pode ver" ("Só eu" ou "Todos os usuários") e o botão **"Enviar ao Knowledge Hub"**. Envia o que está nos campos naquele momento, mesmo sem "Confirmar e Salvar".
- Depois do sucesso, o botão fica desabilitado para aquele relato. Texto vazio não é enviado.
- "Confirmar e Salvar" e "Novo relato" continuam iguais.

### 5.3 Script de conexão
`.\.venv\Scripts\python.exe scripts\conectar_knowledge_hub.py`
1. Pede e-mail e senha da conta do Knowledge Hub (senha por `getpass`, nunca por argumento).
2. Faz login e cria o token "Audio-Transcriber", sem expiração (A5).
3. Grava `KNOWLEDGE_HUB_URL` e `KNOWLEDGE_HUB_TOKEN` no `.env`, por arquivo temporário e troca atômica, **preservando as outras linhas**.
4. Se já havia um token no `.env`, revoga o antigo **depois** de gravar o novo. Se a gravação falhar, revoga o novo.
5. Mostra só o nome da conta e o aviso para reiniciar o Audio-Transcriber. Nunca mostra senha, JWT nem token.

Para desconectar: apagar a linha do token do `.env` e reiniciar. Para invalidar o token, revogar no Knowledge Hub (`DELETE /api/v1/tokens-api/{id}`).

## 6. Segurança

- Um token vazado permite ler e criar relatos como o dono, mas não trocar senha, criar tokens nem administrar (fase 1b). É revogável a qualquer momento.
- O token fica em texto puro no `.env` do Audio-Transcriber, fora do git e, com esta fase, fora da imagem Docker. É o lado cliente; no Knowledge Hub só existe o hash. O contêiner do DDEV monta a pasta do projeto e, portanto, também consegue ler o `.env`.
- **Um token por instalação, de uma pessoa só.** Todo relato enviado por aquela instalação terá o mesmo autor. A interface precisa continuar em `127.0.0.1`: aberta na rede, qualquer colega enviaria relatos em nome do dono do token.
- Nada sai da máquina: Audio-Transcriber, Knowledge Hub e Ollama são todos locais.

## 7. Subtarefas

Uma por vez, com revisão do Opus entre elas. A 9.1 não toca no Audio-Transcriber.

### 9.1 Knowledge Hub
- **Arquivos:** `migrations/versions/0011_relatos_chave_externa.py`; `modules/relatos/{models,schemas,service,router}.py`; `modules/migracao/service.py`; testes de `relatos`, `migracao` e `test_migrations.py`.
- **Testes:**
  - relato por token → `fonte = 'integracao'` e autor igual ao dono do token; por JWT → `'manual'`; `fonte` e `autor_id` no corpo → 422;
  - mesma chave duas vezes → 201 e depois 200 com o mesmo `id`, conteúdo original intacto, um relato e um job;
  - mesma chave em contas diferentes → dois relatos, e nenhuma resposta revela o do outro;
  - duas requisições simultâneas com a mesma chave → um relato, 201 e 200, sem 500;
  - chave inválida, vazia ou longa → 422 sem eco; `PATCH` com a chave → 422; a chave não aparece em nenhuma resposta;
  - sem chave, dois relatos iguais continuam permitidos;
  - importador: arquivo já enviado → `ja_integrado`, sem relato novo; os demais importados normalmente; reexecução idempotente; `--dry-run` mostra a ação;
  - nenhuma rota importa a função de sistema nova.

### 9.2 Audio-Transcriber: cliente e script
- **Arquivos:** os novos da seção 5, `config/settings.py` e `.dockerignore`.
- **Testes** (`python -m unittest`, com servidor HTTP falso em `127.0.0.1`, porta livre e pasta temporária):
  - corpo e cabeçalhos enviados; caminho com `\` e com `/`; fuso presente em `ocorrido_em`; corte do título igual ao da fase 4;
  - cada linha da tabela de erros; tempo esgotado; resposta que não é JSON;
  - URL externa, `https`, com credencial embutida ou redirecionamento → recusados, sem enviar o token;
  - `HTTP_PROXY` definido no ambiente é ignorado;
  - token ausente de mensagens, exceções, `repr` e log;
  - script: preserva as outras linhas do `.env`, troca o token antigo, trata senha errada e Knowledge Hub fora do ar sem alterar o `.env`, e não mostra segredo;
  - sem `.env`, `Settings()` continua carregando como hoje.

### 9.3 Audio-Transcriber: tela e guia
- **Arquivos:** `app/streamlit_app.py`, `app/state/session.py`, `docs/GUIA_DO_PROJETO.md`, testes com `streamlit.testing`.
- **Testes:** sem token, a tela é igual à atual e não há chamada ao Knowledge Hub; com token, conta na barra lateral; envio usa os valores editados; botão desabilitado depois do sucesso; falha mantém o relato na tela e permite repetir.

## 8. Aceitação da fase (Opus)

- Suíte do Knowledge Hub completa verde, sem skips (hoje: 875); quatro serviços saudáveis; migração 0011 aplicada sem perder dados. Testes do Audio-Transcriber verdes.
- Roteiro com uma conta temporária e uma **cópia** do Audio-Transcriber fora da pasta original, em outras portas e com `data/` própria, sem parar a instância em uso:
  - estruturar um texto, editar e enviar → relato no Knowledge Hub com o texto editado, autor igual ao dono do token mesmo com outro nome em "Seu nome", `fonte = 'integracao'`, data e fuso corretos;
  - enviar de novo → mesmo relato;
  - importador com `--dry-run` sobre a pasta da cópia → `ja_integrado`;
  - Knowledge Hub inacessível → mensagem de indisponível, JSON presente e relato ainda na tela; de volta, o envio funciona;
  - token revogado → mensagem de token recusado;
  - o relato enviado ganha vetor pelo worker e aparece na busca do dono;
  - token ausente dos logs dos dois lados.
- **Os 24 JSON originais, e os 24 da cópia,** com SHA-256 e data de modificação iguais a `dados_migracao/baseline_origem.txt`.
- Comparação com a pasta original: na pasta de trabalho só mudaram os arquivos da seção 5, e na original nada mudou.
- Conta, token, relato e cópia temporários apagados no fim.
- Verificação do usuário: conectar a própria conta com o script, reiniciar o Audio-Transcriber e enviar um relato.

## 9. Riscos

1. **Autor errado:** quem usa a interface com o token de outra pessoa envia em nome dela. A barra lateral mostra a conta e o guia orienta um token por instalação.
2. **JSON local e Knowledge Hub diferentes:** o arquivo guarda a versão da IA; o Knowledge Hub recebe a revisada. É efeito da limitação atual do "Confirmar e Salvar" (A2).
3. **Importação entre a estruturação e o envio:** se o importador rodar nesse intervalo, o arquivo entra como migrado e o envio cria um segundo relato. O intervalo é curto e o importador é manual; basta excluir um dos dois.
4. **Fuso:** `data` é gravada sem fuso pelo backend. Com o backend no Windows, como hoje, está certo. O do DDEV roda em UTC e daria 3 horas de diferença; a interface não o usa.
5. **`.env` com a variável nova e código antigo:** o backend antigo não sobe. Se a cópia de segurança for restaurada, é preciso apagar as duas linhas do `.env`. Vai no guia.
6. **Relato privado não gera sugestão** com os de outros autores (fase 8). Quem quiser sugestões escolhe "Todos os usuários" ou publica depois.
7. **Dependência do Ollama:** sem IA não há relato estruturado e, portanto, não há o que enviar. É o comportamento atual.

## 10. Decisões

Adotada a opção em negrito em todas, decididas pelo usuário em 2026-12-14.

1. **A1, quando enviar:** **botão próprio "Enviar ao Knowledge Hub", depois da revisão** vs junto com "Confirmar e Salvar" (um clique a menos, mas todo relato confirmado sai para o Knowledge Hub) vs automático ao estruturar (envia o texto da IA sem revisão).
2. **A2, "Confirmar e Salvar" não regrava o JSON:** **não mexer nesta fase** (a alteração continua só aditiva e o Knowledge Hub recebe o texto revisado) vs corrigir junto (o arquivo passa a guardar a revisão, mas muda o comportamento atual e o backend ganha uma rota de escrita sem autenticação).
3. **A3, visibilidade:** **escolha na tela entre "Só eu" e "Todos os usuários", com "Só eu" já marcado** vs sempre privado, publicando depois no Knowledge Hub.
4. **A4, relato enviado de novo depois de editado:** **não altera o que já está no Knowledge Hub; a correção é feita lá** vs sobrescrever (poderia apagar uma edição feita no Knowledge Hub).
5. **A5, validade do token:** **sem expiração, revogável** (D9 da fase 1) vs expirar em 1 ano (mais seguro se o `.env` vazar, mas a integração para de funcionar até alguém reconectar).
6. **A6, como obter o token antes da fase 10:** **script de conexão no Audio-Transcriber** vs criar por `curl` e colar no `.env` à mão (sem script novo, mas o token passa pela tela e pela área de transferência).
