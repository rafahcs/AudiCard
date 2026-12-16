"""identidade: tabela tokens_api

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-14

Guarda so o SHA-256 do token de API (nunca o token). FK para usuarios com RESTRICT.
O downgrade apaga a tabela e, com ela, todos os tokens de API (aceito em desenvolvimento).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0010"
down_revision: Union[str, None] = "0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "tokens_api",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("usuario_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("nome", sa.String(100), nullable=False),
        sa.Column("prefixo", sa.String(16), nullable=False),
        sa.Column("token_hash", mysql.BINARY(32), nullable=False),
        sa.Column("criado_em", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("expira_em", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("revogado_em", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("ultimo_uso_em", mysql.DATETIME(fsp=6), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_tokens_api"),
        sa.ForeignKeyConstraint(
            ["usuario_id"], ["usuarios.id"], name="fk_tokens_api_usuario_id_usuarios", ondelete="RESTRICT"
        ),
        sa.UniqueConstraint("token_hash", name="uq_tokens_api_token_hash"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
    )
    op.create_index("ix_tokens_api_usuario_id", "tokens_api", ["usuario_id"])


def downgrade() -> None:
    op.drop_table("tokens_api")
