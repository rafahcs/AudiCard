import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError


def _conceito(db, criado_por):
    db.execute(
        text("INSERT INTO conceitos (criado_por, criado_em, atualizado_em) VALUES (:u, NOW(6), NOW(6))"),
        {"u": criado_por},
    )
    return db.execute(text("SELECT LAST_INSERT_ID()")).scalar_one()


def _termo(db, conceito_id, termo, preferido=0):
    db.execute(
        text(
            "INSERT INTO termos (conceito_id, termo, preferido, criado_em) "
            "VALUES (:c, :t, :p, NOW(6))"
        ),
        {"c": conceito_id, "t": termo, "p": preferido},
    )


def _relato(db, autor_id):
    db.execute(
        text(
            "INSERT INTO relatos (autor_id, titulo, conteudo, visibilidade, fonte, criado_em, atualizado_em) "
            "VALUES (:a, 'T', 'C', 'privado', 'manual', NOW(6), NOW(6))"
        ),
        {"a": autor_id},
    )
    return db.execute(text("SELECT LAST_INSERT_ID()")).scalar_one()


def _ligar(db, relato_id, conceito_id, por):
    db.execute(
        text(
            "INSERT INTO relato_conceitos (relato_id, conceito_id, adicionado_por, adicionado_em) "
            "VALUES (:r, :c, :p, NOW(6))"
        ),
        {"r": relato_id, "c": conceito_id, "p": por},
    )


@pytest.fixture
def u(criar_usuario_teste):
    usuario, _ = criar_usuario_teste()
    return usuario


@pytest.mark.parametrize("repetido", ["lentidao", "LENTIDÃO", "Lentidao"])
def test_termo_unico_ignora_caixa_e_acento(db_session, u, repetido):
    c1 = _conceito(db_session, u.id)
    c2 = _conceito(db_session, u.id)
    _termo(db_session, c1, "Lentidão", 1)
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            _termo(db_session, c2, repetido, 1)


def test_dois_preferidos_no_mesmo_conceito_sao_recusados(db_session, u):
    c = _conceito(db_session, u.id)
    _termo(db_session, c, "A", 1)
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            _termo(db_session, c, "B", 1)


def test_varios_sinonimos_e_preferidos_em_conceitos_distintos(db_session, u):
    c1 = _conceito(db_session, u.id)
    c2 = _conceito(db_session, u.id)
    _termo(db_session, c1, "A", 1)
    _termo(db_session, c1, "B", 0)
    _termo(db_session, c1, "C", 0)
    _termo(db_session, c2, "D", 1)
    unicos = db_session.execute(text("SELECT preferido_unico FROM termos ORDER BY id")).scalars().all()
    assert unicos == [1, None, None, 1]


def test_excluir_relato_apaga_ligacoes(db_session, u):
    c = _conceito(db_session, u.id)
    r = _relato(db_session, u.id)
    _ligar(db_session, r, c, u.id)
    db_session.execute(text("DELETE FROM relatos WHERE id = :r"), {"r": r})
    assert db_session.execute(text("SELECT COUNT(*) FROM relato_conceitos")).scalar_one() == 0
    assert db_session.execute(text("SELECT COUNT(*) FROM conceitos WHERE id = :c"), {"c": c}).scalar_one() == 1


def test_excluir_conceito_em_uso_e_recusado_pela_fk(db_session, u):
    c = _conceito(db_session, u.id)
    r = _relato(db_session, u.id)
    _ligar(db_session, r, c, u.id)
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            db_session.execute(text("DELETE FROM conceitos WHERE id = :c"), {"c": c})


def test_excluir_conceito_livre_apaga_termos(db_session, u):
    c = _conceito(db_session, u.id)
    _termo(db_session, c, "X", 1)
    db_session.execute(text("DELETE FROM conceitos WHERE id = :c"), {"c": c})
    assert db_session.execute(text("SELECT COUNT(*) FROM termos WHERE conceito_id = :c"), {"c": c}).scalar_one() == 0


def test_ligacao_duplicada_e_recusada(db_session, u):
    c = _conceito(db_session, u.id)
    r = _relato(db_session, u.id)
    _ligar(db_session, r, c, u.id)
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            _ligar(db_session, r, c, u.id)
