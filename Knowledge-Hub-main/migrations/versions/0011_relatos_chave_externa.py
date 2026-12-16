"""relatos: coluna chave_externa (idempotencia da integracao)

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-14

`chave_externa` identifica o relato no sistema de origem (fase 9). VARCHAR(120) em ascii_bin, NULL,
UNIQUE por autor: a chave de um usuario nao bloqueia outro. Linhas existentes ficam com NULL.
O downgrade remove a coluna e a unicidade; os relatos nao sao apagados.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0011"
down_revision: Union[str, None] = "0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "relatos",
        sa.Column("chave_externa", mysql.VARCHAR(120, charset="ascii", collation="ascii_bin"), nullable=True),
    )
    op.create_unique_constraint("uq_relatos_autor_chave_externa", "relatos", ["autor_id", "chave_externa"])


def downgrade() -> None:
    op.drop_constraint("uq_relatos_autor_chave_externa", "relatos", type_="unique")
    op.drop_column("relatos", "chave_externa")
