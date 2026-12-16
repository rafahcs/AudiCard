import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.embeddings.conftest import inserir_relato


def _inserir(db, relato_id, vetor: bytes, dimensao=1024, modelo="bge-m3"):
    db.execute(
        text(
            "INSERT INTO relato_embeddings (relato_id, modelo, dimensao, vetor, texto_hash, truncado, gerado_em) "
            "VALUES (:r, :m, :d, :v, :h, 0, NOW(6))"
        ),
        {"r": relato_id, "m": modelo, "d": dimensao, "v": vetor, "h": "a" * 64},
    )


def test_check_do_tamanho_do_blob(db_session, autor):
    rid = inserir_relato(db_session, autor.id)
    _inserir(db_session, rid, b"\x00" * 4096)  # correto
    rid2 = inserir_relato(db_session, autor.id)
    with pytest.raises(DBAPIError):
        with db_session.begin_nested():
            _inserir(db_session, rid2, b"\x00" * 4095)
    with pytest.raises(DBAPIError):
        with db_session.begin_nested():
            _inserir(db_session, rid2, b"\x00" * 4096, dimensao=512)


def test_excluir_relato_apaga_o_embedding(db_session, autor):
    rid = inserir_relato(db_session, autor.id)
    _inserir(db_session, rid, b"\x00" * 4096)
    db_session.execute(text("DELETE FROM relatos WHERE id = :i"), {"i": rid})
    assert db_session.execute(text("SELECT COUNT(*) FROM relato_embeddings WHERE relato_id = :i"), {"i": rid}).scalar_one() == 0


def test_fk_rejeita_relato_inexistente(db_session):
    with pytest.raises(DBAPIError):
        with db_session.begin_nested():
            _inserir(db_session, 999_999_999, b"\x00" * 4096)


def test_esquema_da_tabela(engine):
    with engine.connect() as conn:
        motor = conn.execute(
            text(
                "SELECT ENGINE, TABLE_COLLATION FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'relato_embeddings'"
            )
        ).one()
        indices = {
            r[0]
            for r in conn.execute(
                text(
                    "SELECT INDEX_NAME FROM information_schema.STATISTICS "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'relato_embeddings'"
                )
            )
        }
        colunas = {
            r[0]: r[1:]
            for r in conn.execute(
                text(
                    "SELECT COLUMN_NAME, COLUMN_TYPE, COLLATION_NAME FROM information_schema.COLUMNS "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'relato_embeddings'"
                )
            )
        }
        regra = conn.execute(
            text(
                "SELECT DELETE_RULE FROM information_schema.REFERENTIAL_CONSTRAINTS "
                "WHERE CONSTRAINT_SCHEMA = DATABASE() AND CONSTRAINT_NAME = 'fk_relato_embeddings_relato_id_relatos'"
            )
        ).scalar_one()
        checks = {
            r[0]
            for r in conn.execute(
                text(
                    "SELECT CONSTRAINT_NAME FROM information_schema.TABLE_CONSTRAINTS "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'relato_embeddings'"
                )
            )
        }
    assert motor == ("InnoDB", "utf8mb4_0900_ai_ci")
    assert "ix_relato_embeddings_modelo" in indices
    assert colunas["vetor"][0] == "blob"
    assert colunas["texto_hash"] == ("char(64)", "ascii_bin")
    assert regra == "CASCADE"
    assert "ck_relato_embeddings_vetor_tamanho" in checks
