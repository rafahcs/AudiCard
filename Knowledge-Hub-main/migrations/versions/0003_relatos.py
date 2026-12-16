"""relatos: tabela relatos

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-04

O downgrade remove a tabela e, com ela, todos os relatos (aceito em desenvolvimento).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "relatos",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("autor_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("titulo", sa.String(200), nullable=False),
        sa.Column("conteudo", mysql.MEDIUMTEXT(), nullable=False),
        sa.Column("visibilidade", sa.String(10), server_default=sa.text("'privado'"), nullable=False),
        sa.Column("fonte", sa.String(12), nullable=False),
        sa.Column("ocorrido_em", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("metadados", sa.JSON(), nullable=True),
        sa.Column("criado_em", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("atualizado_em", mysql.DATETIME(fsp=6), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_relatos"),
        sa.ForeignKeyConstraint(
            ["autor_id"], ["usuarios.id"], name="fk_relatos_autor_id_usuarios", ondelete="RESTRICT"
        ),
        sa.CheckConstraint("visibilidade IN ('privado', 'colecao', 'publico')", name="visibilidade"),
        sa.CheckConstraint("fonte IN ('manual', 'integracao', 'migracao')", name="fonte"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
    )
    op.create_index("ix_relatos_autor_id_id", "relatos", ["autor_id", "id"])
    op.create_index("ix_relatos_visibilidade_id", "relatos", ["visibilidade", "id"])


def downgrade() -> None:
    op.drop_table("relatos")
