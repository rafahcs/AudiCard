"""importacoes_json: controle de idempotencia da migracao dos JSON

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-04

O downgrade remove a tabela (so guarda nome de arquivo e hash); os relatos nao sao tocados.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0005"
down_revision: Union[str, None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABELA = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_0900_ai_ci"}


def upgrade() -> None:
    op.create_table(
        "importacoes_json",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("origem", sa.String(40), nullable=False),
        sa.Column("arquivo", sa.String(255), nullable=False),
        sa.Column("sha256", mysql.BINARY(32), nullable=False),
        sa.Column("relato_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("importado_em", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("sincronizado_em", mysql.DATETIME(fsp=6), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_importacoes_json"),
        sa.ForeignKeyConstraint(
            ["relato_id"], ["relatos.id"], name="fk_importacoes_json_relato_id_relatos", ondelete="SET NULL"
        ),
        sa.UniqueConstraint("origem", "arquivo", name="uq_importacoes_json_origem"),
        **_TABELA,
    )


def downgrade() -> None:
    op.drop_table("importacoes_json")
