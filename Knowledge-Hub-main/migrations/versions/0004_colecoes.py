"""colecoes: colecoes, colecao_membros e colecao_relatos

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-04

O downgrade remove as tres tabelas e, com elas, colecoes, membros e vinculos
(aceito em desenvolvimento). Os relatos nao sao tocados.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABELA = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_0900_ai_ci"}


def upgrade() -> None:
    op.create_table(
        "colecoes",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("dono_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("nome", sa.String(120), nullable=False),
        sa.Column("descricao", sa.String(2000), nullable=True),
        sa.Column("tipo", sa.String(10), nullable=False),
        sa.Column("criado_em", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("atualizado_em", mysql.DATETIME(fsp=6), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_colecoes"),
        sa.ForeignKeyConstraint(["dono_id"], ["usuarios.id"], name="fk_colecoes_dono_id_usuarios", ondelete="RESTRICT"),
        sa.UniqueConstraint("dono_id", "nome", name="uq_colecoes_dono_id"),
        sa.CheckConstraint("tipo IN ('pessoal', 'coletiva')", name="tipo"),
        **_TABELA,
    )
    op.create_table(
        "colecao_membros",
        sa.Column("colecao_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("usuario_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("papel", sa.String(10), nullable=False),
        sa.Column("adicionado_em", mysql.DATETIME(fsp=6), nullable=False),
        sa.PrimaryKeyConstraint("colecao_id", "usuario_id", name="pk_colecao_membros"),
        sa.ForeignKeyConstraint(
            ["colecao_id"], ["colecoes.id"], name="fk_colecao_membros_colecao_id_colecoes", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["usuario_id"], ["usuarios.id"], name="fk_colecao_membros_usuario_id_usuarios", ondelete="RESTRICT"
        ),
        sa.CheckConstraint("papel IN ('dono', 'membro')", name="papel"),
        **_TABELA,
    )
    op.create_index("ix_colecao_membros_usuario_id", "colecao_membros", ["usuario_id", "colecao_id"])
    op.create_table(
        "colecao_relatos",
        sa.Column("colecao_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("relato_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("adicionado_por", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("adicionado_em", mysql.DATETIME(fsp=6), nullable=False),
        sa.PrimaryKeyConstraint("colecao_id", "relato_id", name="pk_colecao_relatos"),
        sa.ForeignKeyConstraint(
            ["colecao_id"], ["colecoes.id"], name="fk_colecao_relatos_colecao_id_colecoes", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["relato_id"], ["relatos.id"], name="fk_colecao_relatos_relato_id_relatos", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["adicionado_por"], ["usuarios.id"], name="fk_colecao_relatos_adicionado_por_usuarios", ondelete="RESTRICT"
        ),
        **_TABELA,
    )
    op.create_index("ix_colecao_relatos_relato_id", "colecao_relatos", ["relato_id", "colecao_id"])


def downgrade() -> None:
    op.drop_table("colecao_relatos")
    op.drop_table("colecao_membros")
    op.drop_table("colecoes")
