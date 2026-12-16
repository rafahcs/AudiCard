"""indice FULLTEXT em relatos para a busca textual

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-11

Indice FULLTEXT do InnoDB sobre (titulo, conteudo), com a configuracao padrao do servidor (fase 7, S4).
O primeiro FULLTEXT de uma tabela InnoDB a recria (coluna oculta FTS_DOC_ID): rapido com poucos relatos.
Nenhuma tabela nova. O downgrade remove so o indice; os relatos nao sao tocados.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0008"
down_revision: Union[str, None] = "0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ft_relatos_titulo_conteudo", "relatos", ["titulo", "conteudo"], mysql_prefix="FULLTEXT"
    )


def downgrade() -> None:
    op.drop_index("ft_relatos_titulo_conteudo", table_name="relatos")
