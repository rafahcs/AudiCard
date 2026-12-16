"""Tabelas da fase 8: sugestoes geradas pela IA e relacionamentos confirmados por pessoas (regra 6).

Sao tabelas separadas: a similaridade vive so em `sugestoes_relacionamento` e nunca sai pela API.
Todo par e guardado em ordem canonica (menor id, maior id).
"""

from datetime import UTC, datetime

from sqlalchemy import CheckConstraint, Float, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from knowledge_hub.core.db import Base, UTCDateTime

ESTADOS_SUGESTAO = ("pendente", "confirmada", "rejeitada")
ORIGENS = ("sugestao",)
MODELO_MAX = 100

_TABELA = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_0900_ai_ci"}


def _agora() -> datetime:
    return datetime.now(UTC)


class SugestaoRelacionamento(Base):
    __tablename__ = "sugestoes_relacionamento"
    __table_args__ = (
        CheckConstraint("relato_menor_id < relato_maior_id", name="ordem_canonica"),
        CheckConstraint("estado IN ('pendente', 'confirmada', 'rejeitada')", name="estado"),
        UniqueConstraint("relato_menor_id", "relato_maior_id"),
        Index("ix_sugestoes_relacionamento_estado_menor", "estado", "relato_menor_id"),
        Index("ix_sugestoes_relacionamento_estado_maior", "estado", "relato_maior_id"),
        Index("ix_sugestoes_relacionamento_relato_maior_id", "relato_maior_id"),
        _TABELA,
    )

    id: Mapped[int] = mapped_column(mysql.BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    relato_menor_id: Mapped[int] = mapped_column(
        mysql.BIGINT(unsigned=True), ForeignKey("relatos.id", ondelete="CASCADE")
    )
    relato_maior_id: Mapped[int] = mapped_column(
        mysql.BIGINT(unsigned=True), ForeignKey("relatos.id", ondelete="CASCADE")
    )
    # Cosseno no momento da geracao. Nunca exposto pela API.
    similaridade: Mapped[float] = mapped_column(Float)
    modelo: Mapped[str] = mapped_column(String(MODELO_MAX))
    estado: Mapped[str] = mapped_column(String(20))
    gerada_em: Mapped[datetime] = mapped_column(UTCDateTime, default=_agora)
    atualizada_em: Mapped[datetime] = mapped_column(UTCDateTime, default=_agora, onupdate=_agora)
    decidida_por: Mapped[int | None] = mapped_column(
        mysql.BIGINT(unsigned=True), ForeignKey("usuarios.id", ondelete="SET NULL"), nullable=True
    )
    decidida_em: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    def __repr__(self) -> str:
        return f"SugestaoRelacionamento(id={self.id!r}, estado={self.estado!r})"


class Relacionamento(Base):
    __tablename__ = "relacionamentos"
    __table_args__ = (
        CheckConstraint("relato_menor_id < relato_maior_id", name="ordem_canonica"),
        CheckConstraint("origem IN ('sugestao')", name="origem"),
        UniqueConstraint("relato_menor_id", "relato_maior_id"),
        Index("ix_relacionamentos_relato_maior_id", "relato_maior_id"),
        _TABELA,
    )

    id: Mapped[int] = mapped_column(mysql.BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    relato_menor_id: Mapped[int] = mapped_column(
        mysql.BIGINT(unsigned=True), ForeignKey("relatos.id", ondelete="CASCADE")
    )
    relato_maior_id: Mapped[int] = mapped_column(
        mysql.BIGINT(unsigned=True), ForeignKey("relatos.id", ondelete="CASCADE")
    )
    origem: Mapped[str] = mapped_column(String(20))
    sugestao_id: Mapped[int | None] = mapped_column(
        mysql.BIGINT(unsigned=True),
        ForeignKey("sugestoes_relacionamento.id", ondelete="SET NULL"),
        nullable=True,
    )
    criado_por: Mapped[int | None] = mapped_column(
        mysql.BIGINT(unsigned=True), ForeignKey("usuarios.id", ondelete="SET NULL"), nullable=True
    )
    criado_em: Mapped[datetime] = mapped_column(UTCDateTime, default=_agora)

    def __repr__(self) -> str:
        return f"Relacionamento(id={self.id!r}, origem={self.origem!r})"
