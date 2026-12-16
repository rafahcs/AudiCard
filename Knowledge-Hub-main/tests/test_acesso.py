import pytest
from sqlalchemy import select

from knowledge_hub.core import acesso
from knowledge_hub.modules.relatos.models import Relato


def _condicao(usuario_id):
    return acesso.condicao_relato_visivel(
        usuario_id,
        relato_id_col=Relato.id,
        autor_col=Relato.autor_id,
        visibilidade_col=Relato.visibilidade,
    )


@pytest.fixture
def cenario(db_session, criar_usuario_teste):
    a, _ = criar_usuario_teste()
    b, _ = criar_usuario_teste()
    ids = {}
    for vis in ("privado", "colecao", "publico"):
        r = Relato(autor_id=a.id, titulo=vis, conteudo="c", visibilidade=vis, fonte="manual")
        db_session.add(r)
        db_session.flush()
        ids[vis] = r.id
    return a, b, ids


def _ver(db, usuario_id):
    stmt = select(Relato.id).where(_condicao(usuario_id))
    return set(db.scalars(stmt))


def test_autor_ve_os_tres(db_session, cenario):
    a, _, ids = cenario
    assert _ver(db_session, a.id) >= set(ids.values())


def test_outro_usuario_ve_so_publico(db_session, cenario):
    _, b, ids = cenario
    visiveis = _ver(db_session, b.id)
    assert ids["publico"] in visiveis
    assert ids["privado"] not in visiveis
    assert ids["colecao"] not in visiveis  # R5: colecao se comporta como privado


def test_admin_nao_tem_privilegio(db_session, cenario, criar_usuario_teste):
    from knowledge_hub.modules.identidade.models import Usuario

    d, _ = criar_usuario_teste()
    d.papel = "admin"
    db_session.flush()
    assert isinstance(d, Usuario)
    _, _, ids = cenario
    visiveis = _ver(db_session, d.id)
    assert ids["publico"] in visiveis
    assert ids["privado"] not in visiveis and ids["colecao"] not in visiveis


def test_condicao_e_expressao_sql_sem_modelos_de_modulos():
    import ast
    import inspect

    fonte = inspect.getsource(acesso)
    for no in ast.walk(ast.parse(fonte)):
        if isinstance(no, ast.ImportFrom):
            assert not (no.module or "").startswith("knowledge_hub.modules")
    assert "autor_id" in str(_condicao(1))


def test_pode_alterar_relato():
    assert acesso.pode_alterar_relato(1, 1) is True
    assert acesso.pode_alterar_relato(2, 1) is False


def test_registro_so_aceita_uma_funcao_e_create_app_registra(auth_env):
    from knowledge_hub.main import create_app
    from knowledge_hub.modules.colecoes import service as colecoes_service

    assert not acesso.condicao_compartilhamento_registrada()  # a fixture autouse limpa o estado
    create_app()
    assert acesso.condicao_compartilhamento_registrada()
    create_app()  # repetir create_app nao falha
    with pytest.raises(RuntimeError):
        acesso.registrar_condicao_compartilhamento(colecoes_service.condicao_compartilhado)


def test_sem_registro_colecao_so_o_autor_ve(db_session, cenario):
    _, b, ids = cenario
    assert not acesso.condicao_compartilhamento_registrada()
    assert ids["colecao"] not in _ver(db_session, b.id)
