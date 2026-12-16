"""baseline: charset utf8mb4 do banco

Revision ID: 0001
Revises:
Create Date: 2026-12-02
"""
from typing import Sequence, Union

from alembic import op
from sqlalchemy import text

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    version = conn.execute(text("SELECT VERSION()")).scalar_one()
    if int(str(version).split(".")[0]) < 8:
        raise RuntimeError(f"MySQL 8 ou superior e necessario (encontrado: {version})")
    name = conn.execute(text("SELECT DATABASE()")).scalar_one()
    if name is None or "`" in name:
        raise RuntimeError("Nome de banco invalido")
    op.execute(
        f"ALTER DATABASE `{name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"
    )


def downgrade() -> None:
    # O charset do banco nao e revertido: nao ha valor anterior confiavel a restaurar.
    pass
