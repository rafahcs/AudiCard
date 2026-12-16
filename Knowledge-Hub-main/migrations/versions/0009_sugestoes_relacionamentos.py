"""sugestoes de relacionamento e relacionamentos confirmados

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-11

Tabelas separadas (regra 6): a similaridade fica so em `sugestoes_relacionamento`. Todo par guarda
(menor id, maior id) com CHECK e UNIQUE. Nenhuma sugestao e criada pela migracao (isso e o worker).
O downgrade remove as duas tabelas; relatos e usuarios nao sao tocados.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0009"
down_revision: Union[str, None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABELA = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_0900_ai_ci"}


def upgrade() -> None:
    op.create_table(
        "sugestoes_relacionamento",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("relato_menor_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("relato_maior_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("similaridade", sa.Float(), nullable=False),
        sa.Column("modelo", sa.String(100), nullable=False),
        sa.Column("estado", sa.String(20), nullable=False),
        sa.Column("gerada_em", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("atualizada_em", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("decidida_por", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("decidida_em", mysql.DATETIME(fsp=6), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_sugestoes_relacionamento"),
        sa.ForeignKeyConstraint(
            ["relato_menor_id"], ["relatos.id"],
            name="fk_sugestoes_relacionamento_relato_menor_id_relatos", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["relato_maior_id"], ["relatos.id"],
            name="fk_sugestoes_relacionamento_relato_maior_id_relatos", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["decidida_por"], ["usuarios.id"],
            name="fk_sugestoes_relacionamento_decidida_por_usuarios", ondelete="SET NULL",
        ),
        sa.CheckConstraint("relato_menor_id < relato_maior_id", name="ordem_canonica"),
        sa.CheckConstraint("estado IN ('pendente', 'confirmada', 'rejeitada')", name="estado"),
        sa.UniqueConstraint("relato_menor_id", "relato_maior_id", name="uq_sugestoes_relacionamento_relato_menor_id"),
        **_TABELA,
    )
    op.create_index(
        "ix_sugestoes_relacionamento_estado_menor", "sugestoes_relacionamento", ["estado", "relato_menor_id"]
    )
    op.create_index(
        "ix_sugestoes_relacionamento_estado_maior", "sugestoes_relacionamento", ["estado", "relato_maior_id"]
    )
    op.create_index("ix_sugestoes_relacionamento_relato_maior_id", "sugestoes_relacionamento", ["relato_maior_id"])

    op.create_table(
        "relacionamentos",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("relato_menor_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("relato_maior_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("origem", sa.String(20), nullable=False),
        sa.Column("sugestao_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("criado_por", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("criado_em", mysql.DATETIME(fsp=6), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_relacionamentos"),
        sa.ForeignKeyConstraint(
            ["relato_menor_id"], ["relatos.id"],
            name="fk_relacionamentos_relato_menor_id_relatos", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["relato_maior_id"], ["relatos.id"],
            name="fk_relacionamentos_relato_maior_id_relatos", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["sugestao_id"], ["sugestoes_relacionamento.id"],
            name="fk_relacionamentos_sugestao_id_sugestoes_relacionamento", ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["criado_por"], ["usuarios.id"], name="fk_relacionamentos_criado_por_usuarios", ondelete="SET NULL"
        ),
        sa.CheckConstraint("relato_menor_id < relato_maior_id", name="ordem_canonica"),
        sa.CheckConstraint("origem IN ('sugestao')", name="origem"),
        sa.UniqueConstraint("relato_menor_id", "relato_maior_id", name="uq_relacionamentos_relato_menor_id"),
        **_TABELA,
    )
    op.create_index("ix_relacionamentos_relato_maior_id", "relacionamentos", ["relato_maior_id"])


def downgrade() -> None:
    op.drop_table("relacionamentos")
    op.drop_table("sugestoes_relacionamento")
