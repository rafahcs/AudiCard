"""taxonomia: conceitos, termos e relato_conceitos

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-09

`termos.preferido_unico` e coluna gerada (IF(preferido = 1, 1, NULL)) com UNIQUE junto de
conceito_id: o banco garante no maximo um termo preferido por conceito.
O downgrade remove as tres tabelas (aceito em desenvolvimento); relatos nao sao tocados.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0006"
down_revision: Union[str, None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABELA = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_0900_ai_ci"}


def upgrade() -> None:
    op.create_table(
        "conceitos",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("descricao", sa.String(500), nullable=True),
        sa.Column("criado_por", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("criado_em", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("atualizado_em", mysql.DATETIME(fsp=6), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_conceitos"),
        sa.ForeignKeyConstraint(
            ["criado_por"], ["usuarios.id"], name="fk_conceitos_criado_por_usuarios", ondelete="RESTRICT"
        ),
        **_TABELA,
    )
    op.create_table(
        "termos",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("conceito_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("termo", sa.String(100), nullable=False),
        sa.Column("preferido", mysql.TINYINT(1), nullable=False),
        sa.Column(
            "preferido_unico",
            mysql.TINYINT,
            sa.Computed("IF(preferido = 1, 1, NULL)", persisted=True),
            nullable=True,
        ),
        sa.Column("criado_em", mysql.DATETIME(fsp=6), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_termos"),
        sa.ForeignKeyConstraint(
            ["conceito_id"], ["conceitos.id"], name="fk_termos_conceito_id_conceitos", ondelete="CASCADE"
        ),
        sa.UniqueConstraint("termo", name="uq_termos_termo"),
        sa.UniqueConstraint("conceito_id", "preferido_unico", name="uq_termos_conceito_preferido"),
        **_TABELA,
    )
    op.create_table(
        "relato_conceitos",
        sa.Column("relato_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("conceito_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("adicionado_por", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("adicionado_em", mysql.DATETIME(fsp=6), nullable=False),
        sa.PrimaryKeyConstraint("relato_id", "conceito_id", name="pk_relato_conceitos"),
        sa.ForeignKeyConstraint(
            ["relato_id"], ["relatos.id"], name="fk_relato_conceitos_relato_id_relatos", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["conceito_id"], ["conceitos.id"], name="fk_relato_conceitos_conceito_id_conceitos", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["adicionado_por"], ["usuarios.id"], name="fk_relato_conceitos_adicionado_por_usuarios", ondelete="RESTRICT"
        ),
        **_TABELA,
    )
    op.create_index("ix_relato_conceitos_conceito_id", "relato_conceitos", ["conceito_id", "relato_id"])


def downgrade() -> None:
    op.drop_table("relato_conceitos")
    op.drop_table("termos")
    op.drop_table("conceitos")
