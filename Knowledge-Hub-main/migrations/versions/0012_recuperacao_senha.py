"""usuarios: codigo de recuperacao de senha

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-15

`codigo_recuperacao_hash` guarda o SHA-256 do codigo normalizado (BINARY(32), NULL) e
`codigo_recuperacao_gerado_em` o instante da geracao (UTC, NULL). Usuarios existentes ficam sem codigo.
O downgrade remove as duas colunas.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0012"
down_revision: Union[str, None] = "0011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("usuarios", sa.Column("codigo_recuperacao_hash", mysql.BINARY(32), nullable=True))
    op.add_column("usuarios", sa.Column("codigo_recuperacao_gerado_em", mysql.DATETIME(fsp=6), nullable=True))


def downgrade() -> None:
    op.drop_column("usuarios", "codigo_recuperacao_gerado_em")
    op.drop_column("usuarios", "codigo_recuperacao_hash")
