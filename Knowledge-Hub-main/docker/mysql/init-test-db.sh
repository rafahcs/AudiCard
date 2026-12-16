#!/bin/bash
# Cria o banco de testes e concede acesso ao usuario da aplicacao.
# Executado pelo entrypoint da imagem mysql apenas na primeira inicializacao do volume.
# O corpo roda num subshell para que o set -euo pipefail nao vaze para o entrypoint
# quando o arquivo e carregado com source (caso nao seja executavel).
(
  set -euo pipefail

  mysql --protocol=socket -uroot -p"$MYSQL_ROOT_PASSWORD" <<SQL
CREATE DATABASE IF NOT EXISTS \`knowledge_hub_test\`
  CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
GRANT ALL PRIVILEGES ON \`knowledge_hub_test\`.* TO '$MYSQL_USER'@'%';
FLUSH PRIVILEGES;
SQL
)
