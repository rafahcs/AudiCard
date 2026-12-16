import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from knowledge_hub.modules.identidade import service as identidade
from knowledge_hub.modules.relatos import service
from knowledge_hub.modules.relatos.schemas import RelatoCriarIn

AGORA = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
FUNCOES = ("criar_importado", "atualizar_importado", "situacao_importado", "transferir_do_legado")


@pytest.fixture
def a(criar_usuario_teste):
    return criar_usuario_teste(nome="Ana")[0]


def _importado(db, autor_id):
    return service.criar_importado(db, autor_id, "T", "Conteudo", AGORA, {"arquivo": "x.json"}, instante=AGORA)


def test_criar_importado_grava_privado_e_migracao(db_session, a):
    r = _importado(db_session, a.id)
    assert r.visibilidade == "privado" and r.fonte == "migracao" and r.autor_id == a.id
    assert r.criado_em == AGORA and r.atualizado_em == AGORA and r.ocorrido_em == AGORA
    assert r.metadados == {"arquivo": "x.json"}


def test_atualizar_importado_usa_exatamente_o_instante(db_session, a):
    r = _importado(db_session, a.id)
    depois = AGORA + timedelta(hours=1)
    service.atualizar_importado(db_session, r.id, "T2", "Novo", None, None, instante=depois)
    db_session.expire_all()
    r = db_session.get(type(r), r.id)
    assert r.titulo == "T2" and r.conteudo == "Novo" and r.atualizado_em == depois
    assert service.situacao_importado(db_session, r.id) == (True, a.id, depois)


def test_situacao_de_relato_inexistente_e_none(db_session):
    assert service.situacao_importado(db_session, 999_999_999) is None


def test_funcoes_recusam_relato_que_nao_e_migracao(db_session, a):
    manual = service.criar(db_session, a.id, RelatoCriarIn(titulo="T", conteudo="C"))
    legado = identidade.obter_ou_criar_usuario_legado(db_session)
    with pytest.raises(service.RelatoNaoImportado):
        service.atualizar_importado(db_session, manual.id, "X", "Y", None, None, instante=AGORA)
    with pytest.raises(service.RelatoNaoImportado):
        service.situacao_importado(db_session, manual.id)
    with pytest.raises(service.RelatoNaoImportado):
        service.transferir_do_legado(db_session, manual.id, a.id, instante=AGORA)
    with pytest.raises(service.RelatoNaoImportado):
        service.atualizar_importado(db_session, 999_999_999, "X", "Y", None, None, instante=AGORA)
    assert legado.sistema


def test_instante_sem_fuso_e_recusado(db_session, a):
    with pytest.raises(ValueError):
        service.criar_importado(db_session, a.id, "T", "C", None, None, instante=datetime(2026, 1, 1))


def test_transferir_do_legado_ok_e_preserva_instante(db_session, a):
    legado = identidade.obter_ou_criar_usuario_legado(db_session)
    r = _importado(db_session, legado.id)
    depois = AGORA + timedelta(minutes=5)
    service.transferir_do_legado(db_session, r.id, a.id, instante=depois)
    assert r.autor_id == a.id and r.atualizado_em == depois


def test_transferir_recusa_autor_atual_que_nao_e_de_sistema(db_session, a, criar_usuario_teste):
    b, _ = criar_usuario_teste()
    r = _importado(db_session, a.id)
    with pytest.raises(service.TransferenciaNegada):
        service.transferir_do_legado(db_session, r.id, b.id, instante=AGORA)
    assert r.autor_id == a.id


def test_transferir_recusa_destino_de_sistema_ou_inativo(db_session, a):
    legado = identidade.obter_ou_criar_usuario_legado(db_session)
    r = _importado(db_session, legado.id)
    with pytest.raises(service.TransferenciaNegada):
        service.transferir_do_legado(db_session, r.id, legado.id, instante=AGORA)
    a.ativo = False
    db_session.flush()
    with pytest.raises(service.TransferenciaNegada):
        service.transferir_do_legado(db_session, r.id, a.id, instante=AGORA)


def test_nenhum_router_importa_as_funcoes_internas():
    raiz = Path(service.__file__).resolve().parents[2]
    for router in raiz.rglob("router.py"):
        texto = router.read_text(encoding="utf-8")
        for nome in FUNCOES:
            assert not re.search(rf"\b{nome}\b", texto), f"{router} usa {nome}"
    # e o unico chamador fora do servico de relatos e o modulo migracao
    for arq in raiz.rglob("*.py"):
        rel = arq.relative_to(raiz).as_posix()
        if rel.startswith(("modules/migracao/", "modules/relatos/service.py")):
            continue
        texto = arq.read_text(encoding="utf-8")
        for nome in FUNCOES:
            assert not re.search(rf"\b{nome}\b", texto), f"{rel} usa {nome}"


def test_nenhum_router_importa_as_outras_funcoes_de_sistema():
    outras = (
        "chaves_externas_existentes",
        "texto_para_indexacao",
        "ids_para_indexacao",
        "candidatos_para_sugestao",
    )
    raiz = Path(service.__file__).resolve().parents[2]
    for router in raiz.rglob("router.py"):
        texto = router.read_text(encoding="utf-8")
        for nome in outras:
            assert not re.search(rf"\b{nome}\b", texto), f"{router} usa {nome}"


def test_chaves_externas_existentes_devolve_so_as_que_existem_de_qualquer_autor(db_session, a):
    db_session.add(service.Relato(autor_id=a.id, titulo="T", conteudo="C", fonte="integracao", chave_externa="k:1"))
    db_session.flush()
    chaves = ["k:1", "k:2", "ç.json", "x" * 500, "k:1\n", ""]
    assert service.chaves_externas_existentes(db_session, chaves) == {"k:1"}
    assert service.chaves_externas_existentes(db_session, []) == set()
