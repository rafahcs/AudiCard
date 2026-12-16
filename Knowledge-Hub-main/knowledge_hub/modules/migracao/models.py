from datetime import datetime

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from knowledge_hub.core.db import Base, UTCDateTime


class ImportacaoJson(Base):
    """Registro de arquivo importado. Guarda so nome e hash, nunca conteudo do relato.

    `relato_id` usa SET NULL (excecao a R2): relato excluido no Hub nao e reimportado.
    """

    __tablename__ = "importacoes_json"
    __table_args__ = (
        UniqueConstraint("origem", "arquivo"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_0900_ai_ci"},
    )

    id: Mapped[int] = mapped_column(mysql.BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    origem: Mapped[str] = mapped_column(String(40))
    arquivo: Mapped[str] = mapped_column(String(255))
    sha256: Mapped[bytes] = mapped_column(mysql.BINARY(32))
    relato_id: Mapped[int | None] = mapped_column(
        mysql.BIGINT(unsigned=True), ForeignKey("relatos.id", ondelete="SET NULL"), nullable=True
    )
    importado_em: Mapped[datetime] = mapped_column(UTCDateTime)
    sincronizado_em: Mapped[datetime] = mapped_column(UTCDateTime)
