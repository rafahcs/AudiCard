from datetime import UTC, datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from knowledge_hub.core.db import Base, UTCDateTime

TIPOS = ("pessoal", "coletiva")
PAPEIS = ("dono", "membro")

_TABELA = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_0900_ai_ci"}


def _agora() -> datetime:
    return datetime.now(UTC)


class Colecao(Base):
    __tablename__ = "colecoes"
    __table_args__ = (
        CheckConstraint("tipo IN ('pessoal', 'coletiva')", name="tipo"),
        UniqueConstraint("dono_id", "nome"),
        _TABELA,
    )

    id: Mapped[int] = mapped_column(mysql.BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    dono_id: Mapped[int] = mapped_column(
        mysql.BIGINT(unsigned=True), ForeignKey("usuarios.id", ondelete="RESTRICT")
    )
    nome: Mapped[str] = mapped_column(String(120))
    descricao: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    tipo: Mapped[str] = mapped_column(String(10))
    criado_em: Mapped[datetime] = mapped_column(UTCDateTime, default=_agora)
    atualizado_em: Mapped[datetime] = mapped_column(UTCDateTime, default=_agora, onupdate=_agora)

    def __repr__(self) -> str:
        return f"Colecao(id={self.id!r}, dono_id={self.dono_id!r}, tipo={self.tipo!r})"


class ColecaoMembro(Base):
    __tablename__ = "colecao_membros"
    __table_args__ = (
        CheckConstraint("papel IN ('dono', 'membro')", name="papel"),
        Index("ix_colecao_membros_usuario_id", "usuario_id", "colecao_id"),
        _TABELA,
    )

    colecao_id: Mapped[int] = mapped_column(
        mysql.BIGINT(unsigned=True), ForeignKey("colecoes.id", ondelete="CASCADE"), primary_key=True
    )
    usuario_id: Mapped[int] = mapped_column(
        mysql.BIGINT(unsigned=True), ForeignKey("usuarios.id", ondelete="RESTRICT"), primary_key=True
    )
    papel: Mapped[str] = mapped_column(String(10))
    adicionado_em: Mapped[datetime] = mapped_column(UTCDateTime, default=_agora)


class ColecaoRelato(Base):
    __tablename__ = "colecao_relatos"
    __table_args__ = (
        Index("ix_colecao_relatos_relato_id", "relato_id", "colecao_id"),
        _TABELA,
    )

    colecao_id: Mapped[int] = mapped_column(
        mysql.BIGINT(unsigned=True), ForeignKey("colecoes.id", ondelete="CASCADE"), primary_key=True
    )
    relato_id: Mapped[int] = mapped_column(
        mysql.BIGINT(unsigned=True), ForeignKey("relatos.id", ondelete="CASCADE"), primary_key=True
    )
    adicionado_por: Mapped[int] = mapped_column(
        mysql.BIGINT(unsigned=True), ForeignKey("usuarios.id", ondelete="RESTRICT")
    )
    adicionado_em: Mapped[datetime] = mapped_column(UTCDateTime, default=_agora)
