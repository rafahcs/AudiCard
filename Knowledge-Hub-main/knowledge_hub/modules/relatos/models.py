from datetime import UTC, datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from knowledge_hub.core.db import Base, UTCDateTime

VISIBILIDADES = ("privado", "colecao", "publico")
FONTES = ("manual", "integracao", "migracao")
UQ_CHAVE_EXTERNA = "uq_relatos_autor_chave_externa"


def _agora() -> datetime:
    return datetime.now(UTC)


class Relato(Base):
    __tablename__ = "relatos"
    __table_args__ = (
        CheckConstraint("visibilidade IN ('privado', 'colecao', 'publico')", name="visibilidade"),
        CheckConstraint("fonte IN ('manual', 'integracao', 'migracao')", name="fonte"),
        # Idempotencia da integracao (fase 9): a chave de um autor nao colide com a de outro.
        UniqueConstraint("autor_id", "chave_externa", name=UQ_CHAVE_EXTERNA),
        Index("ix_relatos_autor_id_id", "autor_id", "id"),
        Index("ix_relatos_visibilidade_id", "visibilidade", "id"),
        # Busca textual (fase 7): FULLTEXT do InnoDB, configuracao padrao do servidor (S4).
        Index("ft_relatos_titulo_conteudo", "titulo", "conteudo", mysql_prefix="FULLTEXT"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_0900_ai_ci"},
    )

    id: Mapped[int] = mapped_column(mysql.BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    autor_id: Mapped[int] = mapped_column(
        mysql.BIGINT(unsigned=True), ForeignKey("usuarios.id", ondelete="RESTRICT")
    )
    titulo: Mapped[str] = mapped_column(String(200))
    conteudo: Mapped[str] = mapped_column(mysql.MEDIUMTEXT)
    visibilidade: Mapped[str] = mapped_column(
        String(10), server_default=text("'privado'"), default="privado"
    )
    fonte: Mapped[str] = mapped_column(String(12))
    chave_externa: Mapped[str | None] = mapped_column(
        mysql.VARCHAR(120, charset="ascii", collation="ascii_bin"), nullable=True
    )
    ocorrido_em: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    metadados: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(UTCDateTime, default=_agora)
    atualizado_em: Mapped[datetime] = mapped_column(UTCDateTime, default=_agora, onupdate=_agora)

    def __repr__(self) -> str:
        return f"Relato(id={self.id!r}, autor_id={self.autor_id!r}, visibilidade={self.visibilidade!r})"
