import pytest
from alembic import command
from sqlalchemy import text

from tests.conftest import alembic_config


def _versions(engine) -> list[str]:
    with engine.connect() as conn:
        return [r[0] for r in conn.execute(text("SELECT version_num FROM alembic_version"))]


def test_baseline_applied(engine):
    assert _versions(engine) == ["0012"]


def test_database_charset_and_collation(engine):
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT DEFAULT_CHARACTER_SET_NAME, DEFAULT_COLLATION_NAME "
                "FROM information_schema.SCHEMATA WHERE SCHEMA_NAME = DATABASE()"
            )
        ).one()
    assert row[0] == "utf8mb4"
    assert row[1] == "utf8mb4_0900_ai_ci"


def test_connection_charset(engine):
    with engine.connect() as conn:
        assert conn.execute(text("SELECT @@character_set_connection")).scalar_one() == "utf8mb4"


def test_strict_sql_mode(engine):
    with engine.connect() as conn:
        assert "STRICT_TRANS_TABLES" in conn.execute(text("SELECT @@sql_mode")).scalar_one()


def test_downgrade_and_upgrade(engine, test_database_url):
    cfg = alembic_config(test_database_url)
    command.downgrade(cfg, "base")
    assert _versions(engine) == []
    command.upgrade(cfg, "head")
    assert _versions(engine) == ["0012"]


def _head_cfg(test_database_url):
    return alembic_config(test_database_url)


def test_usuarios_table_engine_and_collation(engine):
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT ENGINE, TABLE_COLLATION FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'usuarios'"
            )
        ).one()
    assert row[0] == "InnoDB"
    assert row[1] == "utf8mb4_0900_ai_ci"


def test_usuarios_named_constraints(engine):
    with engine.connect() as conn:
        nomes = {
            r[0]
            for r in conn.execute(
                text(
                    "SELECT CONSTRAINT_NAME FROM information_schema.TABLE_CONSTRAINTS "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'usuarios'"
                )
            )
        }
    assert {"PRIMARY", "uq_usuarios_email", "ck_usuarios_papel"} <= nomes


def _insert(conn, email, papel="usuario"):
    conn.execute(
        text(
            "INSERT INTO usuarios (email, nome, papel, criado_em, atualizado_em) "
            "VALUES (:e, 'N', :p, NOW(6), NOW(6))"
        ),
        {"e": email, "p": papel},
    )


def test_duplicate_email_case_insensitive_rejected(engine):
    from sqlalchemy.exc import IntegrityError

    conn = engine.connect()
    trans = conn.begin()
    try:
        _insert(conn, "A@x.com")
        with pytest.raises(IntegrityError):
            _insert(conn, "a@x.com")
    finally:
        trans.rollback()
        conn.close()


def test_check_papel_rejects_unknown(engine):
    from sqlalchemy.exc import DBAPIError

    conn = engine.connect()
    trans = conn.begin()
    try:
        with pytest.raises(DBAPIError):
            _insert(conn, "r@x.com", papel="root")
    finally:
        trans.rollback()
        conn.close()


def test_downgrade_0001_removes_usuarios_and_cycle(engine, test_database_url):
    cfg = _head_cfg(test_database_url)
    try:
        command.downgrade(cfg, "0001")
        with engine.connect() as conn:
            tabelas = {r[0] for r in conn.execute(text("SHOW TABLES"))}
        assert "usuarios" not in tabelas
        assert _versions(engine) == ["0001"]
        command.downgrade(cfg, "base")
        command.upgrade(cfg, "head")
        assert "0012" in _versions(engine)
    finally:
        command.upgrade(cfg, "head")


def test_schema_matches_metadata(engine):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from knowledge_hub.core.db import Base
    from knowledge_hub.modules.identidade import models  # noqa: F401
    from knowledge_hub.modules.relatos import models as _rm  # noqa: F401
    from knowledge_hub.modules.colecoes import models as _cm  # noqa: F401
    from knowledge_hub.modules.migracao import models as _mm  # noqa: F401
    from knowledge_hub.modules.taxonomia import models as _tm  # noqa: F401
    from knowledge_hub.core import fila as _fila  # noqa: F401
    from knowledge_hub.modules.embeddings import models as _em  # noqa: F401
    from knowledge_hub.modules.relacionamentos import models as _rem  # noqa: F401

    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"compare_type": True, "compare_server_default": True})
        diff = compare_metadata(ctx, Base.metadata)
    assert diff == []


def test_downgrade_0002_removes_relatos_and_cycle(engine, test_database_url):
    cfg = _head_cfg(test_database_url)
    try:
        command.downgrade(cfg, "0002")
        with engine.connect() as conn:
            tabelas = {r[0] for r in conn.execute(text("SHOW TABLES"))}
        assert "relatos" not in tabelas and "usuarios" in tabelas
        assert _versions(engine) == ["0002"]
        command.upgrade(cfg, "head")
        assert _versions(engine) == ["0012"]
    finally:
        command.upgrade(cfg, "head")


def test_relatos_table_engine_collation_and_names(engine):
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT ENGINE, TABLE_COLLATION FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'relatos'"
            )
        ).one()
        nomes = {
            r[0]
            for r in conn.execute(
                text(
                    "SELECT CONSTRAINT_NAME FROM information_schema.TABLE_CONSTRAINTS "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'relatos'"
                )
            )
        }
        indices = {
            r[0]
            for r in conn.execute(
                text(
                    "SELECT INDEX_NAME FROM information_schema.STATISTICS "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'relatos'"
                )
            )
        }
        regra = conn.execute(
            text(
                "SELECT DELETE_RULE FROM information_schema.REFERENTIAL_CONSTRAINTS "
                "WHERE CONSTRAINT_SCHEMA = DATABASE() AND CONSTRAINT_NAME = 'fk_relatos_autor_id_usuarios'"
            )
        ).scalar_one()
    assert row[0] == "InnoDB" and row[1] == "utf8mb4_0900_ai_ci"
    assert {"PRIMARY", "fk_relatos_autor_id_usuarios", "ck_relatos_visibilidade", "ck_relatos_fonte"} <= nomes
    assert {"ix_relatos_autor_id_id", "ix_relatos_visibilidade_id"} <= indices
    assert regra == "RESTRICT"


def _inserir_relato(session, autor_id, **kw):
    valores = {"a": autor_id, "v": "privado", "f": "manual"} | kw
    session.execute(
        text(
            "INSERT INTO relatos (autor_id, titulo, conteudo, visibilidade, fonte, criado_em, atualizado_em) "
            "VALUES (:a, 'T', 'C', :v, :f, NOW(6), NOW(6))"
        ),
        valores,
    )


@pytest.mark.parametrize("campo", ["v", "f"])
def test_checks_de_relatos_rejeitam_valor_fora_da_lista(db_session, criar_usuario_teste, campo):
    from sqlalchemy.exc import DBAPIError

    u, _ = criar_usuario_teste()
    with pytest.raises(DBAPIError):
        with db_session.begin_nested():
            _inserir_relato(db_session, u.id, **{campo: "invalido"})


def test_fk_de_relatos_rejeita_autor_inexistente(db_session):
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            _inserir_relato(db_session, 999_999_999)


def test_downgrade_0003_remove_colecoes_e_ciclo(engine, test_database_url):
    cfg = _head_cfg(test_database_url)
    try:
        command.downgrade(cfg, "0003")
        with engine.connect() as conn:
            tabelas = {r[0] for r in conn.execute(text("SHOW TABLES"))}
        assert not {"colecoes", "colecao_membros", "colecao_relatos"} & tabelas
        assert {"usuarios", "relatos"} <= tabelas
        assert _versions(engine) == ["0003"]
        command.upgrade(cfg, "head")
        assert _versions(engine) == ["0012"]
    finally:
        command.upgrade(cfg, "head")


def test_tabelas_de_colecoes_motor_collation_nomes_e_regras(engine):
    with engine.connect() as conn:
        for tabela in ("colecoes", "colecao_membros", "colecao_relatos"):
            row = conn.execute(
                text(
                    "SELECT ENGINE, TABLE_COLLATION FROM information_schema.TABLES "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :t"
                ),
                {"t": tabela},
            ).one()
            assert row[0] == "InnoDB" and row[1] == "utf8mb4_0900_ai_ci"
        nomes = {
            r[0]
            for r in conn.execute(
                text(
                    "SELECT CONSTRAINT_NAME FROM information_schema.TABLE_CONSTRAINTS "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME LIKE 'colec%'"
                )
            )
        }
        indices = {
            r[0]
            for r in conn.execute(
                text(
                    "SELECT INDEX_NAME FROM information_schema.STATISTICS "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME LIKE 'colec%'"
                )
            )
        }
        regras = {
            r[0]: r[1]
            for r in conn.execute(
                text(
                    "SELECT CONSTRAINT_NAME, DELETE_RULE FROM information_schema.REFERENTIAL_CONSTRAINTS "
                    "WHERE CONSTRAINT_SCHEMA = DATABASE() AND TABLE_NAME LIKE 'colec%'"
                )
            )
        }
    assert {
        "uq_colecoes_dono_id",
        "ck_colecoes_tipo",
        "ck_colecao_membros_papel",
    } <= nomes
    assert {"ix_colecao_membros_usuario_id", "ix_colecao_relatos_relato_id"} <= indices
    assert regras["fk_colecoes_dono_id_usuarios"] == "RESTRICT"
    assert regras["fk_colecao_membros_colecao_id_colecoes"] == "CASCADE"
    assert regras["fk_colecao_membros_usuario_id_usuarios"] == "RESTRICT"
    assert regras["fk_colecao_relatos_colecao_id_colecoes"] == "CASCADE"
    assert regras["fk_colecao_relatos_relato_id_relatos"] == "CASCADE"
    assert regras["fk_colecao_relatos_adicionado_por_usuarios"] == "RESTRICT"


def test_downgrade_0005_remove_taxonomia_e_ciclo(engine, test_database_url):
    cfg = _head_cfg(test_database_url)
    try:
        command.downgrade(cfg, "0005")
        with engine.connect() as conn:
            tabelas = {r[0] for r in conn.execute(text("SHOW TABLES"))}
        assert not {"conceitos", "termos", "relato_conceitos"} & tabelas
        assert {"usuarios", "relatos", "colecoes"} <= tabelas
        assert _versions(engine) == ["0005"]
        command.upgrade(cfg, "head")
        assert _versions(engine) == ["0012"]
    finally:
        command.upgrade(cfg, "head")


def test_tabelas_de_taxonomia_motor_collation_nomes_e_regras(engine):
    with engine.connect() as conn:
        for tabela in ("conceitos", "termos", "relato_conceitos"):
            row = conn.execute(
                text(
                    "SELECT ENGINE, TABLE_COLLATION FROM information_schema.TABLES "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :t"
                ),
                {"t": tabela},
            ).one()
            assert row[0] == "InnoDB" and row[1] == "utf8mb4_0900_ai_ci"
        nomes = {
            r[0]
            for r in conn.execute(
                text(
                    "SELECT CONSTRAINT_NAME FROM information_schema.TABLE_CONSTRAINTS "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'termos'"
                )
            )
        }
        regras = {
            r[0]: r[1]
            for r in conn.execute(
                text(
                    "SELECT CONSTRAINT_NAME, DELETE_RULE FROM information_schema.REFERENTIAL_CONSTRAINTS "
                    "WHERE CONSTRAINT_SCHEMA = DATABASE() AND TABLE_NAME IN ('conceitos', 'termos', 'relato_conceitos')"
                )
            )
        }
        extra = conn.execute(
            text(
                "SELECT EXTRA, GENERATION_EXPRESSION FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'termos' AND COLUMN_NAME = 'preferido_unico'"
            )
        ).one()
    assert {"uq_termos_termo", "uq_termos_conceito_preferido"} <= nomes
    assert regras["fk_conceitos_criado_por_usuarios"] == "RESTRICT"
    assert regras["fk_termos_conceito_id_conceitos"] == "CASCADE"
    assert regras["fk_relato_conceitos_relato_id_relatos"] == "CASCADE"
    assert regras["fk_relato_conceitos_conceito_id_conceitos"] == "RESTRICT"
    assert regras["fk_relato_conceitos_adicionado_por_usuarios"] == "RESTRICT"
    assert "STORED GENERATED" in extra[0].upper()


def test_downgrade_0006_remove_fila_e_embeddings_e_ciclo(engine, test_database_url):
    cfg = _head_cfg(test_database_url)
    try:
        command.downgrade(cfg, "0006")
        with engine.connect() as conn:
            tabelas = {r[0] for r in conn.execute(text("SHOW TABLES"))}
        assert not {"jobs", "relato_embeddings"} & tabelas
        assert {"usuarios", "relatos", "conceitos"} <= tabelas
        assert _versions(engine) == ["0006"]
        command.upgrade(cfg, "head")
        assert _versions(engine) == ["0012"]
    finally:
        command.upgrade(cfg, "head")


def test_tabela_jobs_motor_collation_nomes_e_coluna_gerada(engine):
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT ENGINE, TABLE_COLLATION FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'jobs'"
            )
        ).one()
        nomes = {
            r[0]
            for r in conn.execute(
                text(
                    "SELECT CONSTRAINT_NAME FROM information_schema.TABLE_CONSTRAINTS "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'jobs'"
                )
            )
        }
        indices = {
            r[0]
            for r in conn.execute(
                text(
                    "SELECT INDEX_NAME FROM information_schema.STATISTICS "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'jobs'"
                )
            )
        }
        extra = conn.execute(
            text(
                "SELECT EXTRA FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'jobs' AND COLUMN_NAME = 'pendente_unico'"
            )
        ).scalar_one()
    assert row[0] == "InnoDB" and row[1] == "utf8mb4_0900_ai_ci"
    assert {"PRIMARY", "uq_jobs_tipo", "ck_jobs_estado"} <= nomes
    assert "ix_jobs_estado_disponivel_em" in indices
    assert "STORED GENERATED" in extra.upper()


def test_check_de_estado_de_jobs_rejeita_valor_invalido(db_session):
    from sqlalchemy.exc import DBAPIError

    with pytest.raises(DBAPIError):
        with db_session.begin_nested():
            db_session.execute(
                text(
                    "INSERT INTO jobs (tipo, alvo_id, estado, disponivel_em, criado_em, atualizado_em) "
                    "VALUES ('t', 1, 'invalido', NOW(6), NOW(6), NOW(6))"
                )
            )


def test_downgrade_0007_remove_indice_fulltext_e_ciclo(engine, test_database_url):
    cfg = _head_cfg(test_database_url)
    try:
        command.downgrade(cfg, "0007")
        assert _tipo_dos_indices_de_relatos(engine).get("ft_relatos_titulo_conteudo") is None
        assert _versions(engine) == ["0007"]
        command.upgrade(cfg, "head")
        assert _versions(engine) == ["0012"]
        assert _tipo_dos_indices_de_relatos(engine)["ft_relatos_titulo_conteudo"] == "FULLTEXT"
    finally:
        command.upgrade(cfg, "head")


def _tipo_dos_indices_de_relatos(engine) -> dict[str, str]:
    with engine.connect() as conn:
        return {r[2]: r[10] for r in conn.execute(text("SHOW INDEX FROM relatos"))}


def test_indice_fulltext_de_relatos_cobre_titulo_e_conteudo(engine):
    with engine.connect() as conn:
        colunas = [
            r[0]
            for r in conn.execute(
                text(
                    "SELECT COLUMN_NAME FROM information_schema.STATISTICS "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'relatos' "
                    "AND INDEX_NAME = 'ft_relatos_titulo_conteudo' ORDER BY SEQ_IN_INDEX"
                )
            )
        ]
    assert _tipo_dos_indices_de_relatos(engine)["ft_relatos_titulo_conteudo"] == "FULLTEXT"
    assert colunas == ["titulo", "conteudo"]


def test_0011_chave_externa_coluna_e_unicidade(engine, criar_usuario_teste, db_session):
    from sqlalchemy.exc import IntegrityError

    with engine.connect() as conn:
        col = conn.execute(
            text(
                "SELECT IS_NULLABLE, CHARACTER_MAXIMUM_LENGTH, CHARACTER_SET_NAME, COLLATION_NAME "
                "FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() "
                "AND TABLE_NAME = 'relatos' AND COLUMN_NAME = 'chave_externa'"
            )
        ).one()
        unico = [
            r[0]
            for r in conn.execute(
                text(
                    "SELECT COLUMN_NAME FROM information_schema.STATISTICS WHERE TABLE_SCHEMA = DATABASE() "
                    "AND TABLE_NAME = 'relatos' AND INDEX_NAME = 'uq_relatos_autor_chave_externa' "
                    "AND NON_UNIQUE = 0 ORDER BY SEQ_IN_INDEX"
                )
            )
        ]
    assert tuple(col) == ("YES", 120, "ascii", "ascii_bin")
    assert unico == ["autor_id", "chave_externa"]

    u, _ = criar_usuario_teste()
    sql = text(
        "INSERT INTO relatos (autor_id, titulo, conteudo, fonte, chave_externa, criado_em, atualizado_em) "
        "VALUES (:a, 'T', 'C', 'manual', :k, NOW(6), NOW(6))"
    )
    for _ in range(2):  # NULL repetido e permitido
        db_session.execute(sql, {"a": u.id, "k": None})
    db_session.execute(sql, {"a": u.id, "k": "abc"})
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            db_session.execute(sql, {"a": u.id, "k": "abc"})
    db_session.execute(sql, {"a": u.id, "k": "ABC"})  # ascii_bin distingue caixa


def test_0011_downgrade_remove_a_coluna_e_o_ciclo_funciona(engine, test_database_url):
    cfg = _head_cfg(test_database_url)
    try:
        command.downgrade(cfg, "0010")
        with engine.connect() as conn:
            colunas = {r[0] for r in conn.execute(text("SHOW COLUMNS FROM relatos"))}
        assert "chave_externa" not in colunas and _versions(engine) == ["0010"]
        command.upgrade(cfg, "head")
        assert _versions(engine) == ["0012"]
    finally:
        command.upgrade(cfg, "head")


def test_0012_colunas_de_recuperacao_e_ciclo(engine, test_database_url):
    with engine.connect() as conn:
        cols = {r[0]: r for r in conn.execute(text("SHOW COLUMNS FROM usuarios"))}
    assert cols["codigo_recuperacao_hash"][1] == "binary(32)" and cols["codigo_recuperacao_hash"][2] == "YES"
    assert cols["codigo_recuperacao_gerado_em"][1] == "datetime(6)" and cols["codigo_recuperacao_gerado_em"][2] == "YES"
    cfg = _head_cfg(test_database_url)
    try:
        command.downgrade(cfg, "0011")
        with engine.connect() as conn:
            colunas = {r[0] for r in conn.execute(text("SHOW COLUMNS FROM usuarios"))}
        assert "codigo_recuperacao_hash" not in colunas and "codigo_recuperacao_gerado_em" not in colunas
        assert _versions(engine) == ["0011"]
        command.upgrade(cfg, "head")
        assert _versions(engine) == ["0012"]
    finally:
        command.upgrade(cfg, "head")
