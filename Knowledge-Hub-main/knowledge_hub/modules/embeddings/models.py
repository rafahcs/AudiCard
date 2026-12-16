from datetime import UTC, datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, LargeBinary, String
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from knowledge_hub.core.db import Base, UTCDateTime

MODELO_MAX = 100


def _agora() -> datetime:
    return datetime.now(UTC)


class RelatoEmbedding(Base):
    """Embedding do texto de um relato (titulo + conteudo). Um vetor por relato, de um unico modelo.

    O vetor e privado como o texto: nunca sai em resposta da API nem em log.
    """

    __tablename__ = "relato_embeddings"
    __table_args__ = (
        CheckConstraint("LENGTH(vetor) = dimensao * 4", name="vetor_tamanho"),
        Index("ix_relato_embeddings_modelo", "modelo"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_0900_ai_ci"},
    )

    relato_id: Mapped[int] = mapped_column(
        mysql.BIGINT(unsigned=True), ForeignKey("relatos.id", ondelete="CASCADE"), primary_key=True
    )
    modelo: Mapped[str] = mapped_column(String(MODELO_MAX))
    dimensao: Mapped[int] = mapped_column(mysql.SMALLINT(unsigned=True))
    # float32 little-endian, norma 1: a similaridade de cosseno e o produto escalar.
    vetor: Mapped[bytes] = mapped_column(LargeBinary)
    texto_hash: Mapped[str] = mapped_column(mysql.CHAR(64, charset="ascii", collation="ascii_bin"))
    tokens: Mapped[int | None] = mapped_column(mysql.INTEGER(unsigned=True), nullable=True)
    truncado: Mapped[bool] = mapped_column(mysql.TINYINT(1), default=False)
    gerado_em: Mapped[datetime] = mapped_column(UTCDateTime, default=_agora)

    def __repr__(self) -> str:
        return f"RelatoEmbedding(relato_id={self.relato_id!r}, modelo={self.modelo!r})"
