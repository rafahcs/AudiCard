"""fila de jobs e embeddings de relatos

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-10

`jobs.pendente_unico` e coluna gerada (IF(estado = 'pendente', 1, NULL)) com UNIQUE junto de
(tipo, alvo_id): o banco garante no maximo um job pendente por alvo.
A migracao nao cria jobs para os relatos existentes (isso e o comando `reindexar`).
O downgrade remove as tabelas desta fase; relatos nao sao tocados.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0007"
down_revision: Union[str, None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABELA = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_0900_ai_ci"}


def upgrade() -> None:
    op.create_table(
        "jobs",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("tipo", sa.String(40), nullable=False),
        sa.Column("alvo_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("parametros", sa.JSON(), nullable=True),
        sa.Column("estado", sa.String(12), nullable=False),
        sa.Column("resultado", sa.String(20), nullable=True),
        sa.Column("tentativas", mysql.SMALLINT(unsigned=True), server_default=sa.text("0"), nullable=False),
        sa.Column("disponivel_em", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("iniciado_em", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("ultimo_erro", sa.String(200), nullable=True),
        sa.Column("criado_em", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("atualizado_em", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column(
            "pendente_unico",
            mysql.TINYINT,
            sa.Computed("IF(estado = 'pendente', 1, NULL)", persisted=True),
            nullable=True,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_jobs"),
        sa.CheckConstraint("estado IN ('pendente', 'executando', 'concluido', 'falhou')", name="estado"),
        sa.UniqueConstraint("tipo", "alvo_id", "pendente_unico", name="uq_jobs_tipo"),
        **_TABELA,
    )
    op.create_index("ix_jobs_estado_disponivel_em", "jobs", ["estado", "disponivel_em", "id"])

    op.create_table(
        "relato_embeddings",
        sa.Column("relato_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("modelo", sa.String(100), nullable=False),
        sa.Column("dimensao", mysql.SMALLINT(unsigned=True), nullable=False),
        sa.Column("vetor", sa.LargeBinary(), nullable=False),
        sa.Column("texto_hash", mysql.CHAR(64, charset="ascii", collation="ascii_bin"), nullable=False),
        sa.Column("tokens", mysql.INTEGER(unsigned=True), nullable=True),
        sa.Column("truncado", mysql.TINYINT(1), nullable=False),
        sa.Column("gerado_em", mysql.DATETIME(fsp=6), nullable=False),
        sa.PrimaryKeyConstraint("relato_id", name="pk_relato_embeddings"),
        sa.ForeignKeyConstraint(
            ["relato_id"], ["relatos.id"], name="fk_relato_embeddings_relato_id_relatos", ondelete="CASCADE"
        ),
        sa.CheckConstraint("LENGTH(vetor) = dimensao * 4", name="vetor_tamanho"),
        **_TABELA,
    )
    op.create_index("ix_relato_embeddings_modelo", "relato_embeddings", ["modelo"])


def downgrade() -> None:
    op.drop_table("relato_embeddings")
    op.drop_table("jobs")
