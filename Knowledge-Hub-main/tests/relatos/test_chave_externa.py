"""Fase 9.1: `chave_externa`, `fonte` pela credencial e criacao idempotente."""

import secrets
import threading
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from knowledge_hub.core.db import get_db
from knowledge_hub.core.fila import Job
from knowledge_hub.main import create_app
from knowledge_hub.modules.identidade import service as identidade
from knowledge_hub.modules.relatos import service
from knowledge_hub.modules.relatos.models import Relato
from knowledge_hub.modules.relatos.schemas import RelatoCriarIn

URL = "/api/v1/relatos"
CHAVE = "audio-transcriber:2026-03-10_ab12cd34.json"


def _corpo(**kw):
    return {"titulo": "Meu relato", "conteudo": "Texto original."} | kw


def _header_token(db, settings, usuario):
    _, token = identidade.criar_token_api(db, settings, usuario_id=usuario.id, nome="t")
    return {"Authorization": f"Bearer {token}"}


def _n_relatos(db, autor_id, chave=None):
    stmt = select(func.count()).select_from(Relato).where(Relato.autor_id == autor_id)
    if chave is not None:
        stmt = stmt.where(Relato.chave_externa == chave)
    return db.scalar(stmt)


def _n_jobs(db, relato_id):
    return db.scalar(select(func.count()).select_from(Job).where(Job.alvo_id == relato_id))


# --- fonte pela credencial -------------------------------------------------------------------------------

def test_token_api_grava_fonte_integracao_e_autor_do_token(client, db_session, auth_settings, usuarios):
    a, _ = usuarios["A"]
    r = client.post(URL, json=_corpo(), headers=_header_token(db_session, auth_settings, a))
    assert r.status_code == 201
    assert r.json()["fonte"] == "integracao" and r.json()["autor"]["id"] == a.id


def test_jwt_grava_fonte_manual(client, usuarios):
    _, ha = usuarios["A"]
    assert client.post(URL, json=_corpo(), headers=ha).json()["fonte"] == "manual"


@pytest.mark.parametrize("extra", [{"fonte": "integracao"}, {"autor_id": 1}])
def test_fonte_e_autor_no_corpo_422_mesmo_com_token(client, db_session, auth_settings, usuarios, extra):
    a, _ = usuarios["A"]
    r = client.post(URL, json=_corpo(**extra), headers=_header_token(db_session, auth_settings, a))
    assert r.status_code == 422


# --- idempotencia ----------------------------------------------------------------------------------------

def test_mesma_chave_201_depois_200_intacto_um_relato_um_job(client, db_session, auth_settings, usuarios):
    a, _ = usuarios["A"]
    h = _header_token(db_session, auth_settings, a)
    r1 = client.post(URL, json=_corpo(chave_externa=CHAVE), headers=h)
    r2 = client.post(
        URL, json=_corpo(titulo="Outro", conteudo="Corpo diferente", visibilidade="publico", chave_externa=CHAVE), headers=h
    )
    assert (r1.status_code, r2.status_code) == (201, 200)
    assert r1.json()["id"] == r2.json()["id"]
    assert r2.json()["titulo"] == "Meu relato" and r2.json()["conteudo"] == "Texto original."
    assert r2.json()["visibilidade"] == "privado"
    assert _n_relatos(db_session, a.id, CHAVE) == 1
    assert _n_jobs(db_session, r1.json()["id"]) == 1


def test_mesma_chave_em_contas_diferentes_cria_dois_relatos_sem_revelar(client, usuarios):
    _, ha = usuarios["A"]
    _, hb = usuarios["B"]
    ra = client.post(URL, json=_corpo(conteudo="da Ana", chave_externa=CHAVE), headers=ha)
    rb = client.post(URL, json=_corpo(conteudo="do Beto", chave_externa=CHAVE), headers=hb)
    assert (ra.status_code, rb.status_code) == (201, 201)
    assert ra.json()["id"] != rb.json()["id"]
    assert rb.json()["conteudo"] == "do Beto" and rb.json()["autor"]["nome"] == "Beto"


def test_relato_excluido_e_enviado_de_novo_e_criado(client, usuarios):
    _, ha = usuarios["A"]
    r1 = client.post(URL, json=_corpo(chave_externa=CHAVE), headers=ha)
    assert client.delete(f"{URL}/{r1.json()['id']}", headers=ha).status_code == 204
    r2 = client.post(URL, json=_corpo(chave_externa=CHAVE), headers=ha)
    assert r2.status_code == 201 and r2.json()["id"] != r1.json()["id"]


def test_sem_chave_dois_relatos_iguais_continuam_permitidos(client, db_session, usuarios):
    a, ha = usuarios["A"]
    assert client.post(URL, json=_corpo(), headers=ha).status_code == 201
    assert client.post(URL, json=_corpo(), headers=ha).status_code == 201
    assert client.post(URL, json=_corpo(chave_externa=None), headers=ha).status_code == 201
    assert _n_relatos(db_session, a.id) == 3


# --- validacao -------------------------------------------------------------------------------------------

@pytest.mark.parametrize(
    "chave",
    ["", "a b", "x" * 121, CHAVE + "\n", "\n", "ñö", "audio-transcriber:é.json", "a/b", "a\\b", "a;b", 5, ["a"]],
)
def test_chave_invalida_422_sem_eco(client, usuarios, chave):
    _, ha = usuarios["A"]
    r = client.post(URL, json=_corpo(chave_externa=chave), headers=ha)
    assert r.status_code == 422
    assert "input" not in r.text
    if isinstance(chave, str) and len(chave) > 1:
        assert chave not in r.text


@pytest.mark.parametrize("chave", ["a", "x" * 120, "A.b_c:d-e", "0"])
def test_chave_valida_nos_limites(client, usuarios, chave):
    _, ha = usuarios["A"]
    assert client.post(URL, json=_corpo(chave_externa=chave), headers=ha).status_code == 201


def test_chaves_com_caixa_diferente_sao_distintas(client, usuarios):
    _, ha = usuarios["A"]
    assert client.post(URL, json=_corpo(chave_externa="Abc"), headers=ha).status_code == 201
    assert client.post(URL, json=_corpo(chave_externa="abc"), headers=ha).status_code == 201  # ascii_bin


def test_patch_com_chave_422_e_nenhuma_resposta_devolve_a_chave(client, usuarios):
    _, ha = usuarios["A"]
    segredo = f"chave-{secrets.token_hex(6)}"
    r = client.post(URL, json=_corpo(chave_externa=segredo), headers=ha)
    rid = r.json()["id"]
    textos = [r.text, client.post(URL, json=_corpo(chave_externa=segredo), headers=ha).text]
    p = client.patch(f"{URL}/{rid}", json={"chave_externa": "outra"}, headers=ha)
    assert p.status_code == 422 and "outra" not in p.text
    textos += [client.get(f"{URL}/{rid}", headers=ha).text, client.get(URL, headers=ha).text]
    textos.append(client.patch(f"{URL}/{rid}", json={"titulo": "novo"}, headers=ha).text)
    for t in textos:
        assert "chave_externa" not in t and segredo not in t


# --- servico: erros e releitura --------------------------------------------------------------------------

def _erro_mysql(codigo, mensagem, classe):
    class _Orig(Exception):
        pass

    return classe("INSERT", {}, _Orig(codigo, mensagem))


def test_outro_integrity_error_continua_subindo(db_session, usuarios, monkeypatch):
    a, _ = usuarios["A"]

    def _falha(self):
        if not any(isinstance(o, Relato) for o in self.new):
            return None
        raise _erro_mysql(1452, "Cannot add or update a child row", IntegrityError)

    monkeypatch.setattr(Session, "flush", _falha)
    with pytest.raises(IntegrityError):
        service.criar_ou_obter(db_session, a.id, RelatoCriarIn(titulo="T", conteudo="C", chave_externa=CHAVE))


def test_1062_de_outro_indice_continua_subindo(db_session, usuarios, monkeypatch):
    a, _ = usuarios["A"]

    def _falha(self):
        if not any(isinstance(o, Relato) for o in self.new):
            return None
        raise _erro_mysql(1062, "Duplicate entry 'x' for key 'relatos.PRIMARY'", IntegrityError)

    monkeypatch.setattr(Session, "flush", _falha)
    with pytest.raises(IntegrityError):
        service.criar_ou_obter(db_session, a.id, RelatoCriarIn(titulo="T", conteudo="C", chave_externa=CHAVE))


def test_deadlock_vira_conflito_de_chave(db_session, usuarios, monkeypatch):
    a, _ = usuarios["A"]

    def _falha(self):
        if not any(isinstance(o, Relato) for o in self.new):
            return None
        raise _erro_mysql(1213, "Deadlock found", OperationalError)

    monkeypatch.setattr(Session, "flush", _falha)
    with pytest.raises(service.ConflitoDeChave):
        service.criar_ou_obter(db_session, a.id, RelatoCriarIn(titulo="T", conteudo="C", chave_externa=CHAVE))


def test_rota_responde_503_sem_vazar_no_conflito(client, usuarios, monkeypatch):
    _, ha = usuarios["A"]

    def _conflito(*args, **kw):
        raise service.ConflitoDeChave

    monkeypatch.setattr(service, "criar_ou_obter", _conflito)
    r = client.post(URL, json=_corpo(chave_externa=CHAVE), headers=ha)
    assert r.status_code == 503 and "Traceback" not in r.text


def test_linha_some_entre_o_erro_e_a_releitura_nao_gera_laco_infinito(db_session, usuarios, monkeypatch):
    """1062 sempre, releitura nunca acha a linha: no maximo TENTATIVAS_CHAVE e depois ConflitoDeChave."""
    a, _ = usuarios["A"]
    chamadas = []

    def _falha(self):
        if not any(isinstance(o, Relato) for o in self.new):
            return None
        chamadas.append(1)
        raise _erro_mysql(
            1062, f"Duplicate entry '1-x' for key 'relatos.{service.UQ_CHAVE_EXTERNA}'", IntegrityError
        )

    monkeypatch.setattr(Session, "flush", _falha)
    with pytest.raises(service.ConflitoDeChave):
        service.criar_ou_obter(db_session, a.id, RelatoCriarIn(titulo="T", conteudo="C", chave_externa=CHAVE))
    assert len(chamadas) == service.TENTATIVAS_CHAVE


def test_indice_unico_barra_a_chave_repetida_no_banco(db_session, usuarios):
    a, _ = usuarios["A"]
    service.criar_ou_obter(db_session, a.id, RelatoCriarIn(titulo="T", conteudo="C", chave_externa=CHAVE))
    db_session.add(Relato(autor_id=a.id, titulo="X", conteudo="Y", fonte="manual", chave_externa=CHAVE))
    with pytest.raises(IntegrityError) as exc:
        db_session.flush()
    assert service._violou_chave_externa(exc.value)


# --- corrida real ----------------------------------------------------------------------------------------

@pytest.fixture
def cliente_real(mundo, auth_env):
    """App com uma sessao nova por requisicao, sobre o banco de testes (commit de verdade)."""
    app = create_app()

    def _db():
        sessao = Session(bind=mundo.engine)
        try:
            yield sessao
        finally:
            sessao.close()

    app.dependency_overrides[get_db] = _db
    return TestClient(app)


def test_duas_requisicoes_simultaneas_com_a_mesma_chave_criam_um_relato(
    cliente_real, mundo, auth_settings, monkeypatch
):
    autor = mundo.usuario("Ana")
    header = _header_token(mundo.db, auth_settings, autor)
    mundo.db.commit()

    # As duas passam pela leitura previa antes de qualquer INSERT: o caminho do IntegrityError
    # (1062 + releitura com trava) e exercitado de verdade, nao so o SELECT previo.
    barreira = threading.Barrier(2, timeout=15)
    original = service._por_chave
    releituras: list[bool] = []

    def _por_chave(db, autor_id, chave, *, travar=False):
        achado = original(db, autor_id, chave, travar=travar)
        if travar:
            releituras.append(achado is not None)
        else:
            barreira.wait()
        return achado

    monkeypatch.setattr(service, "_por_chave", _por_chave)
    respostas: list = [None, None]

    def _enviar(i):
        respostas[i] = cliente_real.post(URL, json=_corpo(chave_externa=CHAVE), headers=header)

    threads = [threading.Thread(target=_enviar, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    try:
        assert all(r is not None for r in respostas)
        assert sorted(r.status_code for r in respostas) == [200, 201]
        ids = {r.json()["id"] for r in respostas}
        assert len(ids) == 1
        mundo.relato_ids.extend(ids)
        assert _n_relatos(mundo.db, autor.id, CHAVE) == 1
        assert _n_jobs(mundo.db, next(iter(ids))) == 1
        assert releituras == [True]  # exatamente uma releitura com trava, e achou a linha
    finally:
        for r in respostas:
            if r is not None and r.status_code in (200, 201):
                mundo.relato_ids.append(r.json()["id"])


def test_deadlock_real_entre_insercoes_responde_503_e_o_reenvio_funciona(
    cliente_real, mundo, auth_settings, monkeypatch
):
    """Duas requisicoes esperam pela mesma chave de uma terceira transacao, que desiste: deadlock do InnoDB.

    O MySQL desfaz a transacao da vitima inteira, inclusive o savepoint; o erro do ROLLBACK TO SAVEPOINT
    (1305) nao pode esconder o 1213 e virar 500.
    """
    autor = mundo.usuario("Ana")
    header = _header_token(mundo.db, auth_settings, autor)
    mundo.db.commit()
    corpo = _corpo(chave_externa=CHAVE)
    # No teste, toda resposta inesperada vira status em vez de excecao na thread.
    cliente = TestClient(cliente_real.app, raise_server_exceptions=False)

    leram = threading.Barrier(3, timeout=15)
    original = service._por_chave

    def _por_chave(db, autor_id, chave, *, travar=False):
        achado = original(db, autor_id, chave, travar=travar)
        if not travar:
            leram.wait()
        return achado

    monkeypatch.setattr(service, "_por_chave", _por_chave)
    respostas: list = [None, None]

    def _enviar(i):
        respostas[i] = cliente.post(URL, json=corpo, headers=header)

    threads = [threading.Thread(target=_enviar, args=(i,)) for i in range(2)]
    with Session(mundo.db.get_bind()) as terceira:
        terceira.add(Relato(autor_id=autor.id, titulo="T", conteudo="C", fonte="manual", chave_externa=CHAVE))
        terceira.flush()
        for t in threads:
            t.start()
        leram.wait()
        time.sleep(1.5)  # os dois INSERT ja esperam pela trava da terceira transacao
        terceira.rollback()
    for t in threads:
        t.join(timeout=30)
    for r in respostas:
        if r is not None and r.status_code in (200, 201):
            mundo.relato_ids.append(r.json()["id"])

    assert sorted(r.status_code for r in respostas) == [201, 503]
    assert _n_relatos(mundo.db, autor.id, CHAVE) == 1
    monkeypatch.setattr(service, "_por_chave", original)
    assert cliente.post(URL, json=corpo, headers=header).status_code == 200
