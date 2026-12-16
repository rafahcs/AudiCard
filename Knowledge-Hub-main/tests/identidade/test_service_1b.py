"""Fase 1b.2: servico de tokens de API, troca de senha e administracao."""

import threading
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from knowledge_hub.core.security import criar_jwt, verificar_senha
from knowledge_hub.modules.identidade import service
from knowledge_hub.modules.identidade.models import TokenApi, Usuario


@pytest.fixture
def admin(db_session, auth_settings):
    def _novo(email=None):
        return service.criar_usuario(
            db_session,
            auth_settings,
            email=email or f"adm{datetime.now().timestamp()}@example.com",
            nome="Admin",
            senha="senha-do-admin",
            papel="admin",
        )

    return _novo


def _criar(db, settings, usuario, **kw):
    return service.criar_token_api(db, settings, usuario_id=usuario.id, nome=kw.pop("nome", "t"), **kw)


# --- criar_usuario com papel -------------------------------------------------------------------------------


def test_criar_usuario_papel_padrao_e_admin(db_session, auth_settings):
    comum = service.criar_usuario(db_session, auth_settings, email="c@example.com", nome="C", senha="12345")
    adm = service.criar_usuario(db_session, auth_settings, email="a@example.com", nome="A", senha="12345", papel="admin")
    assert comum.papel == "usuario" and adm.papel == "admin" and adm.ativo
    with pytest.raises(ValueError):
        service.criar_usuario(db_session, auth_settings, email="x@example.com", nome="X", senha="12345", papel="root")


def test_listar_usuarios_sem_sistema_por_id(db_session, auth_settings, criar_usuario_teste):
    service.obter_ou_criar_usuario_legado(db_session)
    a, _ = criar_usuario_teste()
    b, _ = criar_usuario_teste()
    lista = service.listar_usuarios(db_session)
    ids = [u.id for u in lista]
    assert ids == sorted(ids) and a.id in ids and b.id in ids
    assert all(not u.sistema for u in lista)


# --- tokens de API -----------------------------------------------------------------------------------------


def test_token_criado_resolve_e_linha_so_tem_hash(db_session, auth_settings, criar_usuario_teste):
    u, _ = criar_usuario_teste()
    linha, token = _criar(db_session, auth_settings, u)
    dono, achado, _ = service.resolver_token_api(db_session, token)
    assert dono.id == u.id and achado.id == linha.id
    valores = db_session.execute(
        text("SELECT nome, prefixo, HEX(token_hash) FROM tokens_api WHERE id = :i"), {"i": linha.id}
    ).one()
    assert all(token not in str(v) for v in valores)
    assert linha.prefixo == token[:13]
    assert [t.id for t in service.listar_tokens_api(db_session, u.id)] == [linha.id]


def test_falhas_do_token_dao_a_mesma_excecao(db_session, auth_settings, criar_usuario_teste):
    u, _ = criar_usuario_teste()
    inativo, _ = criar_usuario_teste()
    sistema, _ = criar_usuario_teste()
    agora = datetime.now(UTC)
    _, revogado = _criar(db_session, auth_settings, u)
    service.revogar_token_api(db_session, usuario_id=u.id, token_id=service.listar_tokens_api(db_session, u.id)[0].id)
    _, expirado = _criar(db_session, auth_settings, u, expira_em=agora + timedelta(minutes=1))
    _, de_inativo = _criar(db_session, auth_settings, inativo)
    _, de_sistema = _criar(db_session, auth_settings, sistema)
    inativo.ativo = False
    sistema.sistema = True
    db_session.flush()
    inventado = "khub_abcdefgh_" + "x" * 43
    casos = [
        (revogado, agora),
        (expirado, agora + timedelta(minutes=2)),
        (de_inativo, agora),
        (de_sistema, agora),
        (inventado, agora),
    ]
    for credencial, relogio in casos:
        with pytest.raises(service.NaoAutenticado) as exc:
            service.resolver_token_api(db_session, credencial, agora=relogio)
        assert str(exc.value) == ""


def test_expira_em_igual_ao_relogio_ja_expirou(db_session, auth_settings, criar_usuario_teste):
    u, _ = criar_usuario_teste()
    limite = datetime.now(UTC) + timedelta(hours=1)
    _, token = _criar(db_session, auth_settings, u, expira_em=limite)
    service.resolver_token_api(db_session, token, agora=limite - timedelta(seconds=1))
    with pytest.raises(service.NaoAutenticado):
        service.resolver_token_api(db_session, token, agora=limite)


def test_ultimo_uso_gravado_no_maximo_a_cada_5_minutos(db_session, auth_settings, criar_usuario_teste):
    u, _ = criar_usuario_teste()
    linha, token = _criar(db_session, auth_settings, u)
    assert linha.ultimo_uso_em is None
    t0 = datetime.now(UTC)
    assert service.resolver_token_api(db_session, token, agora=t0)[2] is True
    assert service.resolver_token_api(db_session, token, agora=t0 + timedelta(minutes=4))[2] is False
    assert service.resolver_token_api(db_session, token, agora=t0 + timedelta(minutes=4, seconds=59))[2] is False
    assert service.resolver_token_api(db_session, token, agora=t0 + timedelta(minutes=6))[2] is True
    db_session.expire_all()
    assert db_session.get(TokenApi, linha.id).ultimo_uso_em == t0 + timedelta(minutes=6)


def test_limite_de_tokens_ativos(db_session, auth_settings, criar_usuario_teste, monkeypatch):
    monkeypatch.setenv("TOKENS_API_MAX_ATIVOS", "2")
    from knowledge_hub.core.config import AuthSettings

    cfg = AuthSettings()
    u, _ = criar_usuario_teste()
    outro, _ = criar_usuario_teste()
    agora = datetime.now(UTC)
    a, _ = _criar(db_session, cfg, u)
    _criar(db_session, cfg, u, expira_em=agora + timedelta(seconds=30))
    with pytest.raises(service.LimiteDeTokens):
        _criar(db_session, cfg, u)
    _criar(db_session, cfg, outro)  # o limite e por usuario
    service.revogar_token_api(db_session, usuario_id=u.id, token_id=a.id)
    _criar(db_session, cfg, u)  # revogado nao conta
    with pytest.raises(service.LimiteDeTokens):
        _criar(db_session, cfg, u)
    # expirado nao conta: daqui a 1 minuto o segundo token ja expirou
    _criar(db_session, cfg, u, agora=agora + timedelta(minutes=1))


def test_revogar_token_de_outro_ou_inexistente_da_o_mesmo_erro(db_session, auth_settings, criar_usuario_teste):
    dono, _ = criar_usuario_teste()
    outro, _ = criar_usuario_teste()
    linha, token = _criar(db_session, auth_settings, dono)
    with pytest.raises(service.TokenNaoEncontrado):
        service.revogar_token_api(db_session, usuario_id=outro.id, token_id=linha.id)
    with pytest.raises(service.TokenNaoEncontrado):
        service.revogar_token_api(db_session, usuario_id=outro.id, token_id=99999999)
    service.resolver_token_api(db_session, token)  # continua valendo
    service.revogar_token_api(db_session, usuario_id=dono.id, token_id=linha.id)
    primeira = linha.revogado_em
    service.revogar_token_api(db_session, usuario_id=dono.id, token_id=linha.id)  # idempotente
    assert linha.revogado_em == primeira and primeira is not None
    with pytest.raises(service.NaoAutenticado):
        service.resolver_token_api(db_session, token)


# --- troca de senha ----------------------------------------------------------------------------------------


def test_trocar_senha_exige_a_atual_e_invalida_jwt_mas_nao_tokens(db_session, auth_settings, criar_usuario_teste):
    u, senha = criar_usuario_teste()
    _, token = _criar(db_session, auth_settings, u)
    jwt_antigo, _ = criar_jwt(u.id, u.versao_token, auth_settings)
    with pytest.raises(service.SenhaAtualIncorreta):
        service.trocar_senha(db_session, auth_settings, usuario_id=u.id, senha_atual="errada", senha_nova="nova-senha")
    assert u.versao_token == 0
    antes = u.senha_alterada_em
    service.trocar_senha(db_session, auth_settings, usuario_id=u.id, senha_atual=senha, senha_nova="nova-senha")
    assert u.versao_token == 1 and u.senha_alterada_em >= antes
    assert verificar_senha("nova-senha", u.senha_hash, auth_settings)
    assert not verificar_senha(senha, u.senha_hash, auth_settings)
    with pytest.raises(service.NaoAutenticado):
        service.resolver_jwt(db_session, auth_settings, jwt_antigo)
    service.resolver_token_api(db_session, token)


def test_trocar_senha_nao_aceita_o_email(db_session, auth_settings, criar_usuario_teste):
    u, senha = criar_usuario_teste(email="pessoa@example.com")
    with pytest.raises(service.SenhaInvalida):
        service.trocar_senha(db_session, auth_settings, usuario_id=u.id, senha_atual=senha, senha_nova="Pessoa@Example.com")
    assert u.versao_token == 0


# --- ativar e desativar ------------------------------------------------------------------------------------


def test_desativar_derruba_jwt_e_tokens_e_reativar_reabilita_tokens(db_session, auth_settings, admin, criar_usuario_teste):
    adm = admin()
    u, _ = criar_usuario_teste()
    _, token = _criar(db_session, auth_settings, u)
    jwt_antigo, _ = criar_jwt(u.id, u.versao_token, auth_settings)
    service.definir_ativo(db_session, ator_id=adm.id, usuario_id=u.id, ativo=False)
    assert u.ativo is False and u.versao_token == 1
    with pytest.raises(service.NaoAutenticado):
        service.resolver_jwt(db_session, auth_settings, jwt_antigo)
    with pytest.raises(service.NaoAutenticado):
        service.resolver_token_api(db_session, token)
    service.definir_ativo(db_session, ator_id=adm.id, usuario_id=u.id, ativo=True)
    assert u.ativo is True
    service.resolver_token_api(db_session, token)
    with pytest.raises(service.NaoAutenticado):  # o JWT antigo continua morto
        service.resolver_jwt(db_session, auth_settings, jwt_antigo)


def test_nao_desativa_a_si_mesmo_nem_o_ultimo_admin(db_session, auth_settings, admin, criar_usuario_teste):
    a1 = admin("um@example.com")
    a2 = admin("dois@example.com")
    with pytest.raises(service.OperacaoNegada):
        service.definir_ativo(db_session, ator_id=a1.id, usuario_id=a1.id, ativo=False)
    service.definir_ativo(db_session, ator_id=a1.id, usuario_id=a2.id, ativo=False)
    # a2 inativo: a1 e o unico admin ativo; um admin inativo (a2) nao o desativa por ser o ultimo
    with pytest.raises(service.OperacaoNegada):
        service.definir_ativo(db_session, ator_id=a2.id, usuario_id=a1.id, ativo=False)
    assert bool(a1.ativo) and a1.versao_token == 0


def test_definir_ativo_inexistente_ou_de_sistema(db_session, auth_settings, admin):
    adm = admin()
    legado = service.obter_ou_criar_usuario_legado(db_session)
    for alvo in (99999999, legado.id):
        for ativo in (True, False):
            with pytest.raises(service.UsuarioNaoEncontrado):
                service.definir_ativo(db_session, ator_id=adm.id, usuario_id=alvo, ativo=ativo)


# --- concorrencia (sessoes reais, commit de verdade) -------------------------------------------------------


def _em_threads(funcoes):
    barreira = threading.Barrier(len(funcoes))
    resultados: list = [None] * len(funcoes)

    def _rodar(i, f):
        barreira.wait()
        try:
            resultados[i] = f()
        except Exception as exc:  # noqa: BLE001
            resultados[i] = exc

    threads = [threading.Thread(target=_rodar, args=(i, f)) for i, f in enumerate(funcoes)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    return resultados


def _admin_commitado(mundo, nome):
    u = mundo.usuario(nome)
    mundo.db.execute(text("UPDATE usuarios SET papel = 'admin' WHERE id = :i"), {"i": u.id})
    mundo.db.commit()
    return u


def test_dois_admins_que_se_desativam_ao_mesmo_tempo_deixam_um_ativo(mundo, engine):
    a = _admin_commitado(mundo, "A")
    b = _admin_commitado(mundo, "B")

    def _desativar(ator, alvo):
        def _f():
            with Session(bind=engine) as s:
                service.definir_ativo(s, ator_id=ator.id, usuario_id=alvo.id, ativo=False)
                s.commit()

        return _f

    resultados = _em_threads([_desativar(a, b), _desativar(b, a)])
    sucessos = [r for r in resultados if r is None]
    falhas = [r for r in resultados if isinstance(r, service.OperacaoNegada)]
    assert len(sucessos) == 1 and len(falhas) == 1, resultados
    with engine.connect() as conn:
        ativos = conn.execute(
            text("SELECT COUNT(*) FROM usuarios WHERE id IN (:a, :b) AND ativo = 1 AND papel = 'admin'"),
            {"a": a.id, "b": b.id},
        ).scalar_one()
    assert ativos == 1


def test_criacoes_simultaneas_de_token_respeitam_o_limite(mundo, engine, monkeypatch):
    from knowledge_hub.core.config import AuthSettings

    monkeypatch.setenv("TOKENS_API_MAX_ATIVOS", "2")
    cfg = AuthSettings()
    u = mundo.usuario("Dono")

    def _criar_token():
        with Session(bind=engine) as s:
            service.criar_token_api(s, cfg, usuario_id=u.id, nome="x")
            s.commit()

    resultados = _em_threads([_criar_token for _ in range(5)])
    assert sum(r is None for r in resultados) == 2, resultados
    assert all(isinstance(r, service.LimiteDeTokens) for r in resultados if r is not None)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM tokens_api WHERE usuario_id = :i"), {"i": u.id}).scalar_one() == 2
