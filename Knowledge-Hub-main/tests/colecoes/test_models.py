import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError


def _colecao(db, dono_id, nome="Col", tipo="coletiva"):
    db.execute(
        text(
            "INSERT INTO colecoes (dono_id, nome, tipo, criado_em, atualizado_em) "
            "VALUES (:d, :n, :t, NOW(6), NOW(6))"
        ),
        {"d": dono_id, "n": nome, "t": tipo},
    )
    return db.execute(text("SELECT LAST_INSERT_ID()")).scalar_one()


def _relato(db, autor_id):
    db.execute(
        text(
            "INSERT INTO relatos (autor_id, titulo, conteudo, visibilidade, fonte, criado_em, atualizado_em) "
            "VALUES (:a, 'T', 'C', 'colecao', 'manual', NOW(6), NOW(6))"
        ),
        {"a": autor_id},
    )
    return db.execute(text("SELECT LAST_INSERT_ID()")).scalar_one()


def _membro(db, colecao_id, usuario_id, papel="membro"):
    db.execute(
        text("INSERT INTO colecao_membros (colecao_id, usuario_id, papel, adicionado_em) VALUES (:c, :u, :p, NOW(6))"),
        {"c": colecao_id, "u": usuario_id, "p": papel},
    )


def _vinculo(db, colecao_id, relato_id, por):
    db.execute(
        text(
            "INSERT INTO colecao_relatos (colecao_id, relato_id, adicionado_por, adicionado_em) "
            "VALUES (:c, :r, :p, NOW(6))"
        ),
        {"c": colecao_id, "r": relato_id, "p": por},
    )


def _contar(db, tabela, **filtro):
    onde = " AND ".join(f"{k} = :{k}" for k in filtro) or "1=1"
    return db.execute(text(f"SELECT COUNT(*) FROM {tabela} WHERE {onde}"), filtro).scalar_one()


def test_check_de_tipo(db_session, criar_usuario_teste):
    u, _ = criar_usuario_teste()
    with pytest.raises(DBAPIError):
        with db_session.begin_nested():
            _colecao(db_session, u.id, tipo="publica")


def test_check_de_papel(db_session, criar_usuario_teste):
    u, _ = criar_usuario_teste()
    c = _colecao(db_session, u.id)
    with pytest.raises(DBAPIError):
        with db_session.begin_nested():
            _membro(db_session, c, u.id, papel="admin")


def test_chave_composta_impede_duplicacao_de_membro_e_vinculo(db_session, criar_usuario_teste):
    u, _ = criar_usuario_teste()
    c = _colecao(db_session, u.id)
    r = _relato(db_session, u.id)
    _membro(db_session, c, u.id, "dono")
    _vinculo(db_session, c, r, u.id)
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            _membro(db_session, c, u.id)
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            _vinculo(db_session, c, r, u.id)


def test_nome_repetido_do_mesmo_dono_rejeitado_inclusive_com_outra_caixa(db_session, criar_usuario_teste):
    u, _ = criar_usuario_teste()
    _colecao(db_session, u.id, "Projeto")
    for nome in ("Projeto", "PROJETO"):
        with pytest.raises(IntegrityError):
            with db_session.begin_nested():
                _colecao(db_session, u.id, nome)


def test_mesmo_nome_em_donos_diferentes_e_aceito(db_session, criar_usuario_teste):
    a, _ = criar_usuario_teste()
    b, _ = criar_usuario_teste()
    _colecao(db_session, a.id, "Projeto")
    _colecao(db_session, b.id, "Projeto")


def test_excluir_relato_apaga_vinculos(db_session, criar_usuario_teste):
    u, _ = criar_usuario_teste()
    c = _colecao(db_session, u.id)
    r = _relato(db_session, u.id)
    _vinculo(db_session, c, r, u.id)
    db_session.execute(text("DELETE FROM relatos WHERE id = :r"), {"r": r})
    assert _contar(db_session, "colecao_relatos", relato_id=r) == 0
    assert _contar(db_session, "colecoes", id=c) == 1


def test_excluir_colecao_apaga_membros_e_vinculos_e_mantem_relatos(db_session, criar_usuario_teste):
    u, _ = criar_usuario_teste()
    c = _colecao(db_session, u.id)
    r = _relato(db_session, u.id)
    _membro(db_session, c, u.id, "dono")
    _vinculo(db_session, c, r, u.id)
    db_session.execute(text("DELETE FROM colecoes WHERE id = :c"), {"c": c})
    assert _contar(db_session, "colecao_membros", colecao_id=c) == 0
    assert _contar(db_session, "colecao_relatos", colecao_id=c) == 0
    assert _contar(db_session, "relatos", id=r) == 1


def test_fks_de_usuario_sao_restrict(db_session, criar_usuario_teste):
    u, _ = criar_usuario_teste()
    c = _colecao(db_session, u.id)
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            db_session.execute(text("DELETE FROM usuarios WHERE id = :u"), {"u": u.id})
    assert _contar(db_session, "colecoes", id=c) == 1
