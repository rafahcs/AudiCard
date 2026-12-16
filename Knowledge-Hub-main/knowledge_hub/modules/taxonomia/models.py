from datetime import UTC, datetime

from sqlalchemy import Computed, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from knowledge_hub.core.db import Base, UTCDateTime

_TABELA = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_0900_ai_ci"}

TERMO_MAX = 100
DESCRICAO_MAX = 500


def _agora() -> datetime:
    return datetime.now(UTC)


class Conceito(Base):
    __tablename__ = "conceitos"
    __table_args__ = (_TABELA,)

    id: Mapped[int] = mapped_column(mysql.BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    descricao: Mapped[str | None] = mapped_column(String(DESCRICAO_MAX), nullable=True)
    criado_por: Mapped[int] = mapped_column(
        mysql.BIGINT(unsigned=True), ForeignKey("usuarios.id", ondelete="RESTRICT")
    )
    criado_em: Mapped[datetime] = mapped_column(UTCDateTime, default=_agora)
    atualizado_em: Mapped[datetime] = mapped_column(UTCDateTime, default=_agora, onupdate=_agora)

    def __repr__(self) -> str:
        return f"Conceito(id={self.id!r})"


class Termo(Base):
    __tablename__ = "termos"
    __table_args__ = (
        UniqueConstraint("termo", name="uq_termos_termo"),
        UniqueConstraint("conceito_id", "preferido_unico", name="uq_termos_conceito_preferido"),
        _TABELA,
    )

    id: Mapped[int] = mapped_column(mysql.BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    conceito_id: Mapped[int] = mapped_column(
        mysql.BIGINT(unsigned=True), ForeignKey("conceitos.id", ondelete="CASCADE")
    )
    termo: Mapped[str] = mapped_column(String(TERMO_MAX))
    preferido: Mapped[bool] = mapped_column(mysql.TINYINT(1))
    # Coluna gerada: 1 so quando preferido; o UNIQUE com conceito_id limita a um preferido por conceito.
    preferido_unico: Mapped[int | None] = mapped_column(
        mysql.TINYINT, Computed("IF(preferido = 1, 1, NULL)", persisted=True), nullable=True
    )
    criado_em: Mapped[datetime] = mapped_column(UTCDateTime, default=_agora)

    def __repr__(self) -> str:
        return f"Termo(id={self.id!r}, conceito_id={self.conceito_id!r}, preferido={self.preferido!r})"


class RelatoConceito(Base):
    __tablename__ = "relato_conceitos"
    __table_args__ = (Index("ix_relato_conceitos_conceito_id", "conceito_id", "relato_id"), _TABELA)

    relato_id: Mapped[int] = mapped_column(
        mysql.BIGINT(unsigned=True), ForeignKey("relatos.id", ondelete="CASCADE"), primary_key=True
    )
    conceito_id: Mapped[int] = mapped_column(
        mysql.BIGINT(unsigned=True), ForeignKey("conceitos.id", ondelete="RESTRICT"), primary_key=True
    )
    adicionado_por: Mapped[int] = mapped_column(
        mysql.BIGINT(unsigned=True), ForeignKey("usuarios.id", ondelete="RESTRICT")
    )
    adicionado_em: Mapped[datetime] = mapped_column(UTCDateTime, default=_agora)
