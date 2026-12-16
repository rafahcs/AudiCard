"""identidade: tabela usuarios

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-04

O downgrade apaga todos os usuarios (aceito em desenvolvimento).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "usuarios",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("nome", sa.String(120), nullable=False),
        sa.Column("senha_hash", sa.String(255), nullable=True),
        sa.Column("papel", sa.String(10), server_default=sa.text("'usuario'"), nullable=False),
        sa.Column("ativo", mysql.TINYINT(1), server_default=sa.text("1"), nullable=False),
        sa.Column("versao_token", mysql.INTEGER(unsigned=True), server_default=sa.text("0"), nullable=False),
        sa.Column("sistema", mysql.TINYINT(1), server_default=sa.text("0"), nullable=False),
        sa.Column("ultimo_login_em", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("senha_alterada_em", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("criado_em", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("atualizado_em", mysql.DATETIME(fsp=6), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_usuarios"),
        sa.UniqueConstraint("email", name="uq_usuarios_email"),
        sa.CheckConstraint("papel IN ('usuario', 'admin')", name="papel"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
    )


def downgrade() -> None:
    op.drop_table("usuarios")
