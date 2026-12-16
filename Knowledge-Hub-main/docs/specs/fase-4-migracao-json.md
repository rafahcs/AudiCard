# Especificação da Fase 4: Migração dos JSON do Audio-Transcriber

Status: **aprovada em 2026-12-04 com M1 a M6 conforme a recomendação (seção 11)** · Autor: Opus · Implementação: Sonnet
Base: CLAUDE.md (regras 1, 7 e 10; Segurança), ADR 0002 ("relatos migrados entram como `privado`"), `docs/specs/fase-1-identidade.md` (C3, usuário legado), `docs/specs/fase-2-relatos.md` (campos `fonte`, `ocorrido_em` e `metadados`), `docs/specs/fase-3-colecoes.md` (seção 4.2, registro da política), `docs/PLANO.md` (fase 4: "Checksums dos JSON inalterados; reexecução não duplica"; risco 5).

O texto segue as decisões da seção 11 (M1, M2...).

## 1. Objetivo e fora do escopo

### Entrega
- Comando de terminal que importa os relatos de `Downloads/Audio-Transcriber-main/data/reports/*.json` para o Knowledge Hub:
  - **idempotente**: reexecutar não duplica nada;
  - com **`--dry-run`**: faz todo o trabalho, mostra o relatório e não grava;
  - com **mapa relator → usuário**: um arquivo que diz a qual conta pertence cada nome de relator;
  - com **relatório** ao final.
- **Os JSON originais são só lidos** (regra 10): montados como somente leitura no contêiner e conferidos por SHA-256 antes e depois.
- Usuário **legado** (de sistema) para os relatos de relatores não mapeados (risco 5 do plano), adiantado da fase 1b.
- **Sincronização** de arquivos alterados no Audio-Transcriber depois da importação (M5).

### Fora do escopo
- Integração contínua via API e token (fase 9). Esta fase é uma importação executada sob demanda.
- Qualquer alteração no projeto Audio-Transcriber.
- Tela de migração no Streamlit; a operação é por terminal.
- Reatribuir relatos entre usuários comuns (só sai do legado, seção 6).

## 2. O que existe hoje (levantamento de 2026-12-04, só leitura)

> Atualização de 2026-12-09: os 24 arquivos originais foram perdidos e substituídos por 24 relatos fictícios no mesmo formato, com 3 relatores (ver PLANO.md). Os valores aceitos pelo Audio-Transcriber também incluem prioridade "média" e "crítica" e origem "backend" e "banco"; a migração já os aceita, porque vão só para `metadados`.

- 24 arquivos `AAAA-MM-DD_<8 hex>.json`, um objeto cada, sempre com as 8 chaves abaixo. Um único relator distinto.
- `relato` tem até ~900 caracteres; `data` é `AAAA-MM-DDTHH:MM:SS` **sem fuso**, gravada com `datetime.now()` na hora local da máquina (`core/report.py` do Audio-Transcriber).
- O Audio-Transcriber tem `PUT /reports/{filename}`, que **reescreve** um arquivo (por exemplo, ao corrigir o texto e mudar `status` de "Bruto" para "Corrigido"). Logo, um arquivo já importado pode mudar.

| Chave JSON | Valores vistos | Destino no Knowledge Hub |
|---|---|---|
| `relato` | texto | `conteudo` (aparado; vazio → arquivo recusado) |
| `relator` | nome livre | autor, pelo mapa (seção 5); o nome original vai também para `metadados.relator` |
| `data` | ISO sem fuso | `ocorrido_em`, interpretada no fuso `MIGRACAO_FUSO` (M3) |
| `status` | "Bruto", "Corrigido" | `metadados.status` |
| `prioridade` | "alta", "baixa" | `metadados.prioridade` |
| `origem` | "outro", "frontend", "infra" | `metadados.origem` |
| `url` | nulo ou texto | `metadados.url` |
| `resposta_dev` | nulo ou texto | `metadados.resposta_dev` |
| (nome do arquivo) | — | `metadados.arquivo` e chave de idempotência |

- `titulo`: os primeiros 80 caracteres do relato, cortados no último espaço, com "…" quando cortado (M4).
- `visibilidade`: sempre `privado` (ADR 0002). `fonte`: `migracao`.
- Chaves extras desconhecidas no JSON: ignoradas e contadas no relatório. Chave obrigatória ausente ou de tipo errado: arquivo recusado, com o motivo no relatório.

## 3. Modelo de dados

### 3.1 `importacoes_json` (módulo novo `migracao`)
| Coluna | Tipo | Nulo | Observação |
|---|---|---|---|
| `id` | `BIGINT UNSIGNED AUTO_INCREMENT` | não | PK |
| `origem` | `VARCHAR(40)` | não | `'audio-transcriber'`; permite outras origens no futuro |
| `arquivo` | `VARCHAR(255)` | não | nome do arquivo, sem caminho; único com `origem` (`uq_importacoes_json_origem`) |
| `sha256` | `BINARY(32)` | não | hash do conteúdo na última sincronização |
| `relato_id` | `BIGINT UNSIGNED` | sim | FK → `relatos.id`, **`ON DELETE SET NULL`** |
| `importado_em` | `DATETIME(6)` | não | primeira importação |
| `sincronizado_em` | `DATETIME(6)` | não | última vez que o relato foi gravado a partir do arquivo |

Por que `SET NULL` e não `CASCADE` (exceção à regra R2 da fase 2): se o usuário excluir um relato importado, o registro fica com `relato_id` nulo e a próxima execução **não o reimporta**. O registro guarda só nome de arquivo e hash, nenhum conteúdo do relato.

### 3.2 Sem coluna nova em `relatos`
A ligação entre arquivo e relato fica toda em `importacoes_json`. O módulo `migracao` não escreve na tabela `relatos`: usa funções do serviço de relatos (seção 7).

## 4. Execução

### 4.1 Comando
```
docker compose run --rm migracao importar [--dry-run]
```
- Serviço novo `migracao` no `docker-compose.yml`, com `profiles: ["ferramentas"]` (não sobe com `docker compose up`), imagem alvo `runtime`, banco principal, e dois volumes **somente leitura**:
  - `${AUDIO_TRANSCRIBER_REPORTS}:/dados/reports:ro`. A variável fica no `.env` (no `.env.example`, um exemplo com caminho genérico).
  - `./dados_migracao:/dados/mapa:ro`, com o arquivo de mapa.
- Ponto de entrada: `python -m knowledge_hub.modules.migracao.cli importar --pasta /dados/reports --mapa /dados/mapa/mapa_relatores.json [--dry-run]`.
- Antes de consultar relatos, o comando chama a mesma inicialização da API que registra a condição de coleções (fase 3, seção 4.2). Para isso, o registro sai de `create_app()` para uma função `knowledge_hub/bootstrap.py: registrar_extensoes()`, chamada pela API e pelo comando.

### 4.2 Passos
1. **Inventário e checksums iniciais:** lista os `*.json` da pasta (sem subpastas nem links simbólicos; arquivo acima de 1 MB é recusado) e calcula o SHA-256 de cada um.
2. **Leitura e validação** de cada arquivo (UTF-8, um objeto JSON, chaves da seção 2).
3. **Mapa:** carrega e valida o mapa (seção 5). Se faltar alguma conta do mapa, **aborta antes de gravar** (M2).
4. **Plano por arquivo**, com uma ação para cada:
   - `importar`: arquivo novo;
   - `sem_mudanca`: já importado, com o mesmo hash;
   - `atualizar`: hash mudou e o relato não foi editado no Knowledge Hub desde a última sincronização (M5);
   - `conflito`: hash mudou, mas o relato foi editado no Knowledge Hub; nada é gravado;
   - `excluido_no_hub`: já importado, mas o relato foi excluído no Knowledge Hub; nada é gravado;
   - `reatribuir`: relato do legado cujo relator agora está no mapa (seção 6);
   - `recusado`: arquivo inválido, com o motivo.
5. **Gravação** de tudo numa **única transação**: ou todas as ações entram, ou nenhuma (M6). Com `--dry-run`, a transação é desfeita no final, depois de o relatório ser montado pelo mesmo caminho de código.
6. **Checksums finais:** recalcula o SHA-256 de todos os arquivos. Se algum diferir do passo 1, o relatório marca **ERRO** e o comando termina com código ≠ 0. Pela montagem somente leitura isso não deveria acontecer; a conferência é a prova pedida pelo PLANO.md.

### 4.3 Relatório
- Na saída padrão: contagem por ação, a lista de arquivos por ação (exceto `sem_mudanca`), os relatores não mapeados com a quantidade de arquivos, e o resultado dos checksums.
- `--relatorio-json <caminho>` opcional grava o mesmo conteúdo em JSON.
- **Nunca** contém o texto dos relatos, URLs ou `resposta_dev`. Contém nomes de arquivo, ações, motivos, ids de relato e os **nomes de relator** (o operador precisa deles para completar o mapa). Nenhum e-mail.
- Códigos de saída: `0` sucesso (inclusive com conflitos e recusas, que são informativos); `2` mapa inválido ou contas faltando; `3` divergência de checksum; `1` qualquer outro erro, com mensagem genérica e sem traceback na saída padrão.

## 5. Mapa relator → usuário

Arquivo `dados_migracao/mapa_relatores.json` (pasta inteira no `.gitignore`, porque contém e-mails). Exemplo versionado em `docs/exemplos/mapa_relatores.exemplo.json`:
```json
{ "relatores": { "Nome do Relator": "pessoa@example.com" } }
```
- A comparação de nomes ignora caixa, acentos não, e espaços nas pontas (`strip` + `casefold`). Dois nomes do mapa que colidem após a normalização → mapa inválido.
- Cada e-mail precisa ser de uma **conta existente**, ativa e que não seja de sistema (`identidade.service.id_por_email`). Faltando alguma → código `2`, com a lista dos e-mails ausentes e nada gravado (M2).
- Relator que não está no mapa → relato vai para o usuário **legado** (M1).
- Mapa ausente: permitido (todos vão para o legado), com aviso no relatório.

## 6. Usuário legado e reatribuição

- `identidade.service.obter_ou_criar_usuario_legado(db)` (fase 1, C3): e-mail reservado `legado@knowledge-hub.invalid`, `sistema=1`, `senha_hash` nulo, nunca autentica. Idempotente. Se existir uma linha com o e-mail reservado e `sistema=0`, levanta erro em vez de adotá-la.
- Relatos do legado são `privado` e o legado nunca faz login: **ninguém os vê** até serem reatribuídos. É o comportamento seguro para nomes que ninguém identificou.
- **Reatribuição:** ao reexecutar com o mapa completado, cada relato importado que ainda pertence ao legado e cujo `metadados.relator` agora está no mapa passa para a conta mapeada. A função nova `relatos.service.transferir_do_legado(db, relato_id, novo_autor_id)` só aceita relatos cujo autor atual é de sistema; qualquer outro caso levanta erro. Não há rota de API para ela.
- Relatos já atribuídos a uma pessoa **nunca** mudam de dono pela migração, mesmo que o mapa mude depois. Corrigir isso fica fora do escopo e o relatório avisa quando o mapa atual diverge do dono atual.

## 7. Fronteiras entre módulos

- Módulo novo `knowledge_hub/modules/migracao/` (`models`, `service`, `cli`; sem router). Lê e escreve só `importacoes_json`.
- **Relatos:** funções novas no serviço de relatos, sem rota de API:
  - `criar_importado(db, autor_id, dados, ocorrido_em, metadados) -> Relato` (grava `fonte='migracao'` e `visibilidade='privado'`);
  - `atualizar_importado(db, relato_id, titulo, conteudo, ocorrido_em, metadados)`;
  - `situacao_importado(db, relato_id) -> (existe, autor_id, atualizado_em) | None`;
  - `transferir_do_legado(...)` (seção 6).

  São funções internas de sistema, sem `usuario_id` de quem consulta e, portanto, fora da política de visibilidade. Por isso: (1) só aceitam relatos com `fonte='migracao'`; (2) não são importadas por nenhum router; (3) um teste garante que nenhuma rota as usa.
- **Identidade:** `id_por_email` (já existe) e `obter_ou_criar_usuario_legado` (nova).
- **Edição no Hub, para a regra de conflito:** a ação é `atualizar` se `relatos.atualizado_em <= importacoes_json.sincronizado_em`, e `conflito` caso contrário. Ao gravar uma atualização, a migração define os dois com o mesmo instante.

## 8. Segurança e privacidade

- Regra 10: montagem `:ro`, nenhuma chamada de escrita, remoção ou renomeação na pasta de origem (teste estático no código do módulo) e conferência de checksum.
- Nenhum dado de relato sai do ambiente: não há chamada de rede no comando.
- O relatório não traz conteúdo, URL, resposta de desenvolvedor nem e-mail (seção 4.3). Os logs seguem a mesma regra.
- O mapa com e-mails fica fora do git (`.gitignore`); só o exemplo, com `example.com`, é versionado.
- Relatos migrados entram como `privado`; o legado não autentica.
- Leitura de JSON com limite de tamanho, sem avaliar nada do conteúdo; caminhos de arquivo vindos da listagem da pasta, nunca do conteúdo.

## 9. Subtarefas

Cada uma com testes e a suíte inteira verde. Testes em `tests/migracao/`, sempre com **JSON sintéticos** gerados em pastas temporárias; nunca com os arquivos reais. Nenhuma dependência nova (fuso fixo, sem `tzdata`; M3).

### 4.1 Legado, inicialização comum e modelo
- **Arquivos:**
  - `knowledge_hub/bootstrap.py`, `main.py` (passa a chamá-lo);
  - `modules/identidade/service.py` (`obter_ou_criar_usuario_legado`);
  - `modules/migracao/__init__.py`, `models.py`;
  - `migrations/versions/0005_importacoes_json.py`, `migrations/env.py`;
  - testes.
- **Testes:**
  - o legado é idempotente, não autentica (login e JWT forjado com o id dele dão 401) e não adota uma linha com `sistema=0`;
  - `create_app()` e `registrar_extensoes()` registram uma única vez;
  - migração com esquema igual a `Base.metadata` e ciclo `downgrade base` / `upgrade head`;
  - excluir o relato deixa `relato_id` nulo e mantém o registro.

### 4.2 Funções internas de relatos
- **Arquivos:** `modules/relatos/service.py`, testes.
- **Testes:**
  - `criar_importado` grava `privado` e `migracao`;
  - as funções recusam relatos com `fonte` diferente de `migracao`;
  - `transferir_do_legado` recusa autor que não é de sistema;
  - nenhum router importa essas funções.

### 4.3 Serviço de migração e comando
- **Arquivos:** `modules/migracao/service.py`, `cli.py`, `docker-compose.yml` (serviço `migracao`), `.env.example`, `.gitignore` (`dados_migracao/`), `docs/exemplos/mapa_relatores.exemplo.json`, testes.
- **Testes** (pasta temporária com JSON sintéticos):
  - primeira execução importa tudo; **a segunda não cria nada** (todos `sem_mudanca`);
  - `--dry-run` produz o mesmo relatório e não grava nada (contagem de linhas antes e depois);
  - os SHA-256 de todos os arquivos ficam iguais antes e depois, e a pasta não ganha nem perde arquivos;
  - campos mapeados conforme a seção 2, inclusive título cortado e fuso;
  - não mapeado → legado; mapa completado → `reatribuir` na reexecução; relato de pessoa nunca troca de dono;
  - e-mail do mapa sem conta → código 2 e nada gravado;
  - arquivo alterado sem edição no Hub → `atualizar`; alterado com edição no Hub → `conflito` e nada sobrescrito;
  - relato excluído no Hub → `excluido_no_hub`, sem reimportar;
  - JSON inválido, chave faltando, tipo errado, relato vazio e arquivo grande → `recusado`, e o resto segue;
  - erro no meio da gravação → nada gravado (transação única);
  - o relatório não contém o texto dos relatos, URLs nem e-mails;
  - relatos importados não aparecem para outro usuário (matriz da fase 2 aplicada a `fonte='migracao'`).

### 4.4 Execução real (aceitação, com o usuário)
1. O usuário cria a conta do relator pela tela de cadastro e preenche `dados_migracao/mapa_relatores.json`.
2. `docker compose run --rm migracao importar --dry-run`: relatório com 24 `importar` e checksums iguais.
3. Execução real, depois uma segunda execução: na segunda, 24 `sem_mudanca`.
4. O relator entra na interface e vê os 24 relatos em "Meus relatos"; outra conta não vê nenhum.
5. Conferência, fora do contêiner, de que os 24 arquivos continuam com o mesmo SHA-256 e a mesma data de modificação de antes da fase.

O Opus registra os hashes da origem **antes** da 4.3 (como referência independente) e confere na 4.4.

## 10. Riscos

1. **Alterar os JSON de origem** (regra 10): montagem somente leitura, nenhuma operação de escrita no código e checksum antes e depois.
2. **Atribuir relato à pessoa errada:** mapa explícito, contas obrigatoriamente existentes, nenhum dono trocado depois de atribuído, legado invisível para todos.
3. **Duplicação:** chave única (`origem`, `arquivo`) e transação única.
4. **Sobrescrever edição feita no Hub:** regra de `conflito` (M5).
5. **Fuso errado nas datas:** o fuso fixo pode errar se algum arquivo foi gravado em outra máquina. Impacto pequeno (só `ocorrido_em`) e ajustável por variável (M3).
6. **Funções internas sem política de visibilidade:** restritas a `fonte='migracao'` e verificadas por teste para não entrarem em rotas.
7. **Arquivos do Audio-Transcriber mudando durante a execução** (a rota `PUT` dele): o checksum final acusa e o comando termina com código 3; basta reexecutar.

## 11. Decisões

Adotada a opção em negrito em todas. M1, M2 e M5 foram aprovadas pelo usuário em 2026-12-04, ao pedir a execução da fase com a especificação proposta; M3, M4 e M6 foram assumidas pelo Opus.

1. **M1, relator fora do mapa:** **vai para o usuário legado**, invisível até o mapa ser completado e a migração rodar de novo (risco 5 do plano) vs abortar a execução até todos os relatores estarem mapeados.
2. **M2, e-mail do mapa sem conta:** **abortar antes de gravar, listando os e-mails** (a pessoa se cadastra e roda de novo) vs criar a conta sem senha (exige depois uma forma de definir a senha, que só existe na fase 1b).
3. **M3, fuso das datas:** **`-03:00` fixo, configurável por `MIGRACAO_FUSO`** (Brasil sem horário de verão desde 2019; sem dependência nova) vs tratar como UTC.
4. **M4, título:** **primeiros 80 caracteres do relato** vs "Relato de <relator> em <data>".
5. **M5, arquivo alterado no Audio-Transcriber depois de importado:** **atualizar o relato, a menos que ele tenha sido editado no Hub (aí vira conflito, relatado e não sobrescrito)** vs nunca atualizar (só a primeira importação vale) vs sempre sobrescrever.
6. **M6, falha no meio:** **transação única, tudo ou nada** vs gravar arquivo a arquivo (o que entrou fica).
