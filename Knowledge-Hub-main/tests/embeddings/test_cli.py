import pytest
from sqlalchemy import func, select, text

from knowledge_hub.core import fila
from knowledge_hub.modules.embeddings import cli
from knowledge_hub.modules.relatos.service import EVENTO_TEXTO_ALTERADO
from tests.embeddings.conftest import SEGREDO, inserir_relato


@pytest.fixture(autouse=True)
def _env_limpo(monkeypatch):
    for nome in ("OLLAMA_BASE_URL", "EMBEDDING_MODEL", "EMBEDDING_DIMENSAO", "EMBEDDING_CONTEXTO", "OLLAMA_TIMEOUT"):
        monkeypatch.delenv(nome, raising=False)


def _rodar(abrir_sessao, *argv) -> int:
    return cli.main(list(argv), abrir_sessao=abrir_sessao)


def _jobs(db):
    db.expire_all()
    return list(db.scalars(select(fila.Job).where(fila.Job.tipo == EVENTO_TEXTO_ALTERADO)))


def _indexar(db, relato_id, modelo="bge-m3", texto_hash="a" * 64):
    db.execute(
        text(
            "INSERT INTO relato_embeddings (relato_id, modelo, dimensao, vetor, texto_hash, truncado, gerado_em) "
            "VALUES (:r, :m, 1024, :v, :h, 0, NOW(6))"
        ),
        {"r": relato_id, "m": modelo, "v": b"\x00" * 4096, "h": texto_hash},
    )


def test_situacao_so_tem_numeros_e_ids(db_session, abrir_sessao, autor, capsys):
    a = inserir_relato(db_session, autor.id, "Titulo confidencial QWERTY", SEGREDO)
    b = inserir_relato(db_session, autor.id)
    inserir_relato(db_session, autor.id)
    _indexar(db_session, a)
    _indexar(db_session, b, modelo="outro")
    fila.enfileirar(db_session, EVENTO_TEXTO_ALTERADO, a)
    job = fila.pegar_proximo(db_session)
    fila.falhar(db_session, job.id, "OllamaRespostaInvalida: dimensao")
    assert _rodar(abrir_sessao, "situacao") == 0
    saida = capsys.readouterr().out
    assert "com embedding do modelo atual: 1" in saida
    assert "com embedding de outro modelo: 1" in saida
    assert "sem embedding: 1" in saida
    assert "falhou: 1" in saida
    assert f"job={job.id} relato={a} erro=OllamaRespostaInvalida: dimensao" in saida
    for proibido in ("QWERTY", "confidencial", "ZXCVB", "Titulo"):
        assert proibido not in saida


def test_reindexar_sem_opcao(db_session, abrir_sessao, autor, capsys):
    a = inserir_relato(db_session, autor.id)  # com embedding atual
    b = inserir_relato(db_session, autor.id)  # outro modelo
    c = inserir_relato(db_session, autor.id)  # sem embedding
    _indexar(db_session, a)
    _indexar(db_session, b, modelo="outro")
    assert _rodar(abrir_sessao, "reindexar") == 0
    assert {j.alvo_id for j in _jobs(db_session)} == {b, c}
    assert all(j.parametros is None for j in _jobs(db_session))
    assert "Jobs enfileirados: 2" in capsys.readouterr().out


def test_reindexar_todos(db_session, abrir_sessao, autor):
    ids = [inserir_relato(db_session, autor.id) for _ in range(3)]
    _indexar(db_session, ids[0])
    assert _rodar(abrir_sessao, "reindexar", "--todos") == 0
    assert {j.alvo_id for j in _jobs(db_session)} == set(ids)
    assert all(j.parametros is None for j in _jobs(db_session))


def test_reindexar_todos_forcar(db_session, abrir_sessao, autor):
    ids = [inserir_relato(db_session, autor.id) for _ in range(2)]
    assert _rodar(abrir_sessao, "reindexar", "--todos", "--forcar") == 0
    jobs = _jobs(db_session)
    assert {j.alvo_id for j in jobs} == set(ids)
    assert all(j.parametros == {"forcar": True} for j in jobs)


def test_reindexar_forcar_sem_todos_e_uso_incorreto(abrir_sessao):
    with pytest.raises(SystemExit) as exc:
        _rodar(abrir_sessao, "reindexar", "--forcar")
    assert exc.value.code == 2


def test_reindexar_dry_run_nao_grava_nada(db_session, abrir_sessao, autor, capsys):
    inserir_relato(db_session, autor.id)
    inserir_relato(db_session, autor.id)
    antes = db_session.scalar(select(func.count()).select_from(fila.Job))
    assert _rodar(abrir_sessao, "reindexar", "--todos", "--dry-run") == 0
    assert db_session.scalar(select(func.count()).select_from(fila.Job)) == antes
    saida = capsys.readouterr().out
    assert "SIMULACAO" in saida and "Enfileiraria: " in saida


def test_reindexar_nao_duplica_job_pendente(db_session, abrir_sessao, autor):
    a = inserir_relato(db_session, autor.id)
    fila.enfileirar(db_session, EVENTO_TEXTO_ALTERADO, a)
    assert _rodar(abrir_sessao, "reindexar", "--todos") == 0
    assert len([j for j in _jobs(db_session) if j.alvo_id == a]) == 1


def test_reprocessar_falhas(db_session, abrir_sessao, autor, capsys):
    a = inserir_relato(db_session, autor.id)
    fila.enfileirar(db_session, EVENTO_TEXTO_ALTERADO, a)
    job = fila.pegar_proximo(db_session)
    fila.falhar(db_session, job.id, "ValueError")
    db_session.execute(text("UPDATE jobs SET tentativas = 5 WHERE id = :i"), {"i": job.id})
    assert _rodar(abrir_sessao, "reprocessar-falhas") == 0
    assert "Jobs devolvidos a pendente: 1" in capsys.readouterr().out
    db_session.expire_all()
    atual = db_session.get(fila.Job, job.id)
    assert (atual.estado, atual.tentativas, atual.ultimo_erro) == ("pendente", 0, None)


def test_configuracao_invalida_retorna_2_sem_a_url(abrir_sessao, monkeypatch, capsys):
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://externo.example.com")
    assert _rodar(abrir_sessao, "situacao") == 2
    err = capsys.readouterr().err
    assert "ollama_base_url" in err and "externo" not in err


def test_erro_de_execucao_retorna_1_sem_detalhes(capsys):
    def sessao_quebrada():
        raise RuntimeError("segredo-do-banco")

    assert cli.main(["situacao"], abrir_sessao=sessao_quebrada) == 1
    captured = capsys.readouterr()
    assert "segredo" not in captured.out + captured.err
