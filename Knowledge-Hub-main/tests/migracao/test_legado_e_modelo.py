import pytest
from alembic import command
from sqlalchemy import text

from knowledge_hub.core import acesso
from knowledge_hub.core.security import criar_jwt
from knowledge_hub.modules.identidade import service as identidade
from knowledge_hub.modules.identidade.models import Usuario
from knowledge_hub.modules.migracao.models import ImportacaoJson
from knowledge_hub.modules.relatos import service as relatos
from knowledge_hub.modules.relatos.schemas import RelatoCriarIn
from tests.conftest import alembic_config


def test_legado_e_idempotente_e_de_sistema(db_session):
    a = identidade.obter_ou_criar_usuario_legado(db_session)
    b = identidade.obter_ou_criar_usuario_legado(db_session)
    assert a.id == b.id
    assert a.sistema is True and a.senha_hash is None and a.email == "legado@knowledge-hub.invalid"
    assert identidade.id_por_email(db_session, a.email) is None  # sistema nunca e conta mapeavel


def test_legado_nao_autentica_nem_com_jwt_forjado(db_session, client, auth_settings):
    legado = identidade.obter_ou_criar_usuario_legado(db_session)
    with pytest.raises(identidade.CredenciaisInvalidas):
        identidade.autenticar(db_session, auth_settings, email=legado.email, senha="qualquer-coisa-12345")
    r = client.post("/api/v1/auth/login", json={"email": legado.email, "senha": "qualquer-coisa-12345"})
    assert r.status_code == 401
    token, _ = criar_jwt(legado.id, legado.versao_token, auth_settings)
    r = client.get("/api/v1/usuarios/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


def test_legado_nao_adota_linha_com_sistema_zero(db_session):
    db_session.add(
        Usuario(email=identidade.EMAIL_LEGADO, nome="Impostor", senha_hash="x", papel="usuario", sistema=False)
    )
    db_session.flush()
    with pytest.raises(identidade.LegadoInvalido):
        identidade.obter_ou_criar_usuario_legado(db_session)


def test_registrar_extensoes_e_idempotente_e_create_app_usa(auth_env):
    from knowledge_hub.bootstrap import registrar_extensoes
    from knowledge_hub.main import create_app

    assert not acesso.condicao_compartilhamento_registrada()
    registrar_extensoes()
    assert acesso.condicao_compartilhamento_registrada()
    registrar_extensoes()  # nao levanta
    create_app()  # tambem nao


def test_create_app_registra_via_bootstrap(auth_env):
    from knowledge_hub.main import create_app

    assert not acesso.condicao_compartilhamento_registrada()
    create_app()
    assert acesso.condicao_compartilhamento_registrada()


def test_excluir_relato_deixa_relato_id_nulo_e_mantem_registro(db_session, criar_usuario_teste):
    from datetime import UTC, datetime

    u, _ = criar_usuario_teste()
    r = relatos.criar(db_session, u.id, RelatoCriarIn(titulo="T", conteudo="C"))
    agora = datetime.now(UTC)
    imp = ImportacaoJson(
        origem="audio-transcriber", arquivo="x.json", sha256=b"\x01" * 32,
        relato_id=r.id, importado_em=agora, sincronizado_em=agora,
    )
    db_session.add(imp)
    db_session.flush()
    relatos.excluir(db_session, u.id, r.id)
    db_session.expire_all()
    imp = db_session.get(ImportacaoJson, imp.id)
    assert imp is not None and imp.relato_id is None and imp.sha256 == b"\x01" * 32


def test_chave_unica_origem_arquivo(db_session):
    from datetime import UTC, datetime

    from sqlalchemy.exc import IntegrityError

    agora = datetime.now(UTC)
    for _ in range(2):
        db_session.add(ImportacaoJson(origem="o", arquivo="a.json", sha256=b"\x00" * 32,
                                      importado_em=agora, sincronizado_em=agora))
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            db_session.flush()


def test_downgrade_0004_remove_importacoes_e_ciclo(engine, test_database_url):
    cfg = alembic_config(test_database_url)
    try:
        command.downgrade(cfg, "0004")
        with engine.connect() as conn:
            tabelas = {r[0] for r in conn.execute(text("SHOW TABLES"))}
        assert "importacoes_json" not in tabelas and "relatos" in tabelas
        command.downgrade(cfg, "base")
        command.upgrade(cfg, "head")
        with engine.connect() as conn:
            assert "importacoes_json" in {r[0] for r in conn.execute(text("SHOW TABLES"))}
    finally:
        command.upgrade(cfg, "head")


def test_importacoes_json_regras(engine):
    with engine.connect() as conn:
        regra = conn.execute(
            text(
                "SELECT DELETE_RULE FROM information_schema.REFERENTIAL_CONSTRAINTS WHERE "
                "CONSTRAINT_SCHEMA = DATABASE() AND CONSTRAINT_NAME = 'fk_importacoes_json_relato_id_relatos'"
            )
        ).scalar_one()
        nomes = {
            r[0]
            for r in conn.execute(
                text(
                    "SELECT CONSTRAINT_NAME FROM information_schema.TABLE_CONSTRAINTS "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'importacoes_json'"
                )
            )
        }
    assert regra == "SET NULL"
    assert "uq_importacoes_json_origem" in nomes
