from datetime import UTC, datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, text
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from knowledge_hub.core.db import Base, UTCDateTime


def _agora() -> datetime:
    return datetime.now(UTC)


class Usuario(Base):
    __tablename__ = "usuarios"
    __table_args__ = (
        CheckConstraint("papel IN ('usuario', 'admin')", name="papel"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_0900_ai_ci"},
    )

    id: Mapped[int] = mapped_column(mysql.BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    nome: Mapped[str] = mapped_column(String(120))
    senha_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    papel: Mapped[str] = mapped_column(String(10), server_default=text("'usuario'"), default="usuario")
    ativo: Mapped[bool] = mapped_column(mysql.TINYINT(1), server_default=text("1"), default=True)
    versao_token: Mapped[int] = mapped_column(mysql.INTEGER(unsigned=True), server_default=text("0"), default=0)
    sistema: Mapped[bool] = mapped_column(mysql.TINYINT(1), server_default=text("0"), default=False)
    ultimo_login_em: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    senha_alterada_em: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    codigo_recuperacao_hash: Mapped[bytes | None] = mapped_column(mysql.BINARY(32), nullable=True)
    codigo_recuperacao_gerado_em: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(UTCDateTime, default=_agora)
    atualizado_em: Mapped[datetime] = mapped_column(UTCDateTime, default=_agora, onupdate=_agora)

    def __repr__(self) -> str:
        return f"Usuario(id={self.id!r}, papel={self.papel!r}, ativo={self.ativo!r})"


class TokenApi(Base):
    __tablename__ = "tokens_api"
    __table_args__ = (
        Index("ix_tokens_api_usuario_id", "usuario_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_0900_ai_ci"},
    )

    id: Mapped[int] = mapped_column(mysql.BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    usuario_id: Mapped[int] = mapped_column(
        mysql.BIGINT(unsigned=True), ForeignKey("usuarios.id", ondelete="RESTRICT")
    )
    nome: Mapped[str] = mapped_column(String(100))
    prefixo: Mapped[str] = mapped_column(String(16))
    token_hash: Mapped[bytes] = mapped_column(mysql.BINARY(32), unique=True)
    criado_em: Mapped[datetime] = mapped_column(UTCDateTime, default=_agora)
    expira_em: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    revogado_em: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    ultimo_uso_em: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    def __repr__(self) -> str:
        return f"TokenApi(id={self.id!r}, usuario_id={self.usuario_id!r}, prefixo={self.prefixo!r})"
