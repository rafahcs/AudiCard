import hashlib
import json
import re
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select

from knowledge_hub.modules.identidade import service as identidade
from knowledge_hub.modules.migracao import cli, service
from knowledge_hub.modules.migracao.models import ImportacaoJson
from knowledge_hub.modules.relatos import service as relatos
from knowledge_hub.modules.relatos.models import Relato
from tests.migracao.conftest import RESPOSTA_SECRETA, TEXTO_SECRETO, URL_SECRETA, escrever, relato_json

BRT = timezone(timedelta(hours=-3))


def _executar(db, pasta, mapa=None, **kw):
    return service.executar(db, pasta, mapa, BRT, **kw)


def _snapshot(pasta: Path):
    return {p.name: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in pasta.iterdir()}


def _relato_de(db, arquivo):
    imp = db.scalar(select(ImportacaoJson).where(ImportacaoJson.arquivo == arquivo))
    return db.get(Relato, imp.relato_id), imp


def _cli(pasta, mapa, abrir, *extra):
    argv = ["importar", "--pasta", str(pasta), *extra]
    if mapa is not None:
        argv += ["--mapa", str(mapa)]
    return cli.main(argv, abrir_sessao=abrir)


# --- idempotencia, dry-run e checksums ------------------------------------------------------------------

def test_primeira_execucao_importa_e_segunda_nao_cria_nada(db_session, pasta, mapa_arq, maria, contar):
    for i in range(3):
        escrever(pasta, f"2026-03-1{i}_aaaa000{i}.json", relato_json(relato=f"Relato {i}"))
    mapa = mapa_arq({"Maria Silva": "maria@example.com"})
    r1 = _executar(db_session, pasta, mapa)
    assert r1["contagem"]["importar"] == 3 and contar() == (3, 3)
    r2 = _executar(db_session, pasta, mapa)
    assert r2["contagem"]["sem_mudanca"] == 3 and r2["contagem"]["importar"] == 0
    assert contar() == (3, 3)


def test_dry_run_mesmo_relatorio_e_nada_gravado(db_session, pasta, mapa_arq, maria, contar, abrir, tmp_path):
    escrever(pasta, "2026-03-10_aaaa0001.json")
    escrever(pasta, "2026-03-11_aaaa0002.json", relato_json(relator="Outro"))
    mapa = mapa_arq({"Maria Silva": "maria@example.com"})
    seco, real = tmp_path / "seco.json", tmp_path / "real.json"
    assert _cli(pasta, mapa, abrir, "--dry-run", "--relatorio-json", str(seco)) == 0
    assert contar() == (0, 0)
    assert identidade.id_legado(db_session) is None  # nem o legado sobra
    assert _cli(pasta, mapa, abrir, "--relatorio-json", str(real)) == 0
    assert contar() == (2, 2)
    a, b = json.loads(seco.read_text()), json.loads(real.read_text())
    assert a.pop("dry_run") is True and b.pop("dry_run") is False
    for rel in (a, b):  # ids de relato (auto-incremento) diferem entre simulacao e execucao real
        for itens in rel["acoes"].values():
            for it in itens:
                it.pop("relato_id", None)
    assert a == b


def test_pasta_de_origem_intacta(db_session, pasta, mapa_arq, maria, abrir, capsys):
    escrever(pasta, "2026-03-10_aaaa0001.json")
    escrever(pasta, "ruim.json", bruto=b"{nao e json")
    (pasta / "leia.txt").write_text("x")
    antes = _snapshot(pasta)
    mapa = mapa_arq({"Maria Silva": "maria@example.com"})
    assert _cli(pasta, mapa, abrir, "--dry-run") == 0
    assert _cli(pasta, mapa, abrir) == 0
    assert _cli(pasta, mapa, abrir) == 0
    assert _snapshot(pasta) == antes
    assert "iguais antes e depois" in capsys.readouterr().out


def test_arquivo_alterado_durante_a_execucao_da_codigo_3(db_session, pasta, maria, abrir, mapa_arq, monkeypatch, contar):
    alvo = escrever(pasta, "2026-03-10_aaaa0001.json")
    original = relatos.criar_importado

    def _criar_e_mudar_arquivo(*a, **kw):
        alvo.write_bytes(alvo.read_bytes() + b" ")  # simula o PUT do Audio-Transcriber
        return original(*a, **kw)

    monkeypatch.setattr(relatos, "criar_importado", _criar_e_mudar_arquivo)
    assert _cli(pasta, mapa_arq({"Maria Silva": "maria@example.com"}), abrir) == 3
    assert contar() == (0, 0)  # nada gravado


def test_relatorio_nao_pode_ficar_na_pasta_de_origem(pasta, abrir, capsys):
    escrever(pasta, "2026-03-10_aaaa0001.json")
    assert _cli(pasta, None, abrir, "--relatorio-json", str(pasta / "r.json")) == 1
    assert [p.name for p in pasta.iterdir()] == ["2026-03-10_aaaa0001.json"]


# --- mapeamento de campos ---------------------------------------------------------------------------------

def test_campos_mapeados_titulo_e_fuso(db_session, pasta, mapa_arq, maria):
    longo = ("palavra " * 30).strip()
    escrever(pasta, "2026-03-10_aaaa0001.json", relato_json(relato=f"  {longo}  ", extra_desconhecida=1))
    _executar(db_session, pasta, mapa_arq({"  MARIA silva ": "Maria@Example.com"}))
    r, imp = _relato_de(db_session, "2026-03-10_aaaa0001.json")
    assert r.autor_id == maria.id and r.visibilidade == "privado" and r.fonte == "migracao"
    assert r.conteudo == longo
    assert r.titulo == ("palavra " * 10).strip() + "…" and len(r.titulo) <= 81
    assert r.ocorrido_em == datetime(2026, 3, 10, 17, 30, tzinfo=UTC)  # 14:30 em -03:00
    assert r.metadados == {
        "relator": "Maria Silva", "arquivo": "2026-03-10_aaaa0001.json", "status": "Bruto",
        "prioridade": "alta", "origem": "frontend", "url": URL_SECRETA, "resposta_dev": RESPOSTA_SECRETA,
    }
    assert imp.sha256 == hashlib.sha256((pasta / imp.arquivo).read_bytes()).digest()


def test_titulo_curto_e_sem_espacos():
    assert service.titulo_de("curto  e\nbom") == "curto e bom"
    assert service.titulo_de("x" * 100) == "x" * 80 + "…"
    assert service.titulo_de("a" * 79 + " " + "b" * 20) == "a" * 79 + "…"


def test_parse_fuso():
    assert service.parse_fuso("-03:00").utcoffset(None) == timedelta(hours=-3)
    assert service.parse_fuso("+05:30").utcoffset(None) == timedelta(hours=5, minutes=30)
    for ruim in ("UTC", "-3", "+25:00", "-03:75", ""):
        with pytest.raises(service.FusoInvalido):
            service.parse_fuso(ruim)


def test_chaves_extras_ignoradas_e_contadas(db_session, pasta):
    escrever(pasta, "a.json", relato_json(x=1, y=2))
    r = _executar(db_session, pasta)
    assert r["chaves_extras_ignoradas"] == 2 and r["contagem"]["importar"] == 1


# --- legado e reatribuicao ----------------------------------------------------------------------------------

def test_nao_mapeado_vai_para_legado_e_mapa_completado_reatribui(db_session, pasta, mapa_arq, maria, contar):
    escrever(pasta, "a.json")
    r1 = _executar(db_session, pasta, None)
    assert r1["relatores_nao_mapeados"] == [{"relator": "Maria Silva", "arquivos": 1}]
    assert any("ausente" in a for a in r1["avisos"])
    rel, _ = _relato_de(db_session, "a.json")
    legado = identidade.obter_ou_criar_usuario_legado(db_session)
    assert rel.autor_id == legado.id
    antes = rel.atualizado_em
    r2 = _executar(db_session, pasta, mapa_arq({"Maria Silva": "maria@example.com"}))
    assert r2["contagem"]["reatribuir"] == 1 and contar() == (1, 1)
    db_session.refresh(rel)
    assert rel.autor_id == maria.id and rel.atualizado_em == antes
    r3 = _executar(db_session, pasta, mapa_arq({"Maria Silva": "maria@example.com"}))
    assert r3["contagem"]["sem_mudanca"] == 1


def test_relato_de_pessoa_nunca_troca_de_dono(db_session, pasta, mapa_arq, maria, criar_usuario_teste):
    joao, _ = criar_usuario_teste(email="joao@example.com", nome="Joao")
    escrever(pasta, "a.json")
    _executar(db_session, pasta, mapa_arq({"Maria Silva": "maria@example.com"}))
    r = _executar(db_session, pasta, mapa_arq({"Maria Silva": "joao@example.com"}))
    rel, _ = _relato_de(db_session, "a.json")
    assert rel.autor_id == maria.id and r["contagem"]["sem_mudanca"] == 1
    assert r["mapa_diverge_do_dono"] == ["a.json"] and r["avisos"]


def test_email_sem_conta_aborta_com_codigo_2_e_nada_gravado(db_session, pasta, mapa_arq, maria, abrir, contar, capsys):
    escrever(pasta, "a.json")
    mapa = mapa_arq({"Maria Silva": "maria@example.com", "Fantasma": "fantasma@example.com"})
    assert _cli(pasta, mapa, abrir) == 2
    assert contar() == (0, 0) and identidade.id_legado(db_session) is None
    err = capsys.readouterr().err
    assert "Fantasma" in err and "@" not in err


def test_mapa_invalido_codigo_2(db_session, pasta, mapa_arq, abrir, tmp_path, contar):
    escrever(pasta, "a.json")
    assert _cli(pasta, mapa_arq({"Ana": "a@example.com", " ANA ": "b@example.com"}), abrir) == 2
    ruim = tmp_path / "ruim.json"
    ruim.write_text("[1,2]")
    assert _cli(pasta, ruim, abrir) == 2
    assert contar() == (0, 0)


def test_conta_inativa_ou_de_sistema_no_mapa_aborta(db_session, pasta, mapa_arq, maria, abrir):
    escrever(pasta, "a.json")
    maria.ativo = False
    db_session.commit()
    assert _cli(pasta, mapa_arq({"Maria Silva": "maria@example.com"}), abrir) == 2


# --- sincronizacao, conflito e exclusao --------------------------------------------------------------------

def test_arquivo_alterado_sem_edicao_no_hub_atualiza(db_session, pasta, mapa_arq, maria, agora):
    mapa = mapa_arq({"Maria Silva": "maria@example.com"})
    arq = escrever(pasta, "a.json", relato_json(relato="Original", status="Bruto"))
    _executar(db_session, pasta, mapa, agora=agora)
    arq.write_text(json.dumps(relato_json(relato="Corrigido", status="Corrigido")))
    depois = agora + timedelta(days=1)
    r = _executar(db_session, pasta, mapa, agora=depois)
    assert r["contagem"]["atualizar"] == 1
    rel, imp = _relato_de(db_session, "a.json")
    assert rel.conteudo == "Corrigido" and rel.metadados["status"] == "Corrigido"
    assert rel.atualizado_em == depois == imp.sincronizado_em and imp.importado_em == agora
    assert _executar(db_session, pasta, mapa)["contagem"]["sem_mudanca"] == 1


def test_arquivo_alterado_com_edicao_no_hub_vira_conflito(db_session, pasta, mapa_arq, maria, agora):
    from knowledge_hub.modules.relatos.schemas import RelatoAlterarIn

    mapa = mapa_arq({"Maria Silva": "maria@example.com"})
    arq = escrever(pasta, "a.json", relato_json(relato="Original"))
    _executar(db_session, pasta, mapa, agora=agora)
    rel, imp = _relato_de(db_session, "a.json")
    relatos.alterar(db_session, maria.id, rel.id, RelatoAlterarIn(conteudo="Editado pela Maria"))
    arq.write_text(json.dumps(relato_json(relato="Mudou na origem")))
    r = _executar(db_session, pasta, mapa)
    assert r["contagem"]["conflito"] == 1 and r["contagem"]["atualizar"] == 0
    db_session.refresh(rel)
    assert rel.conteudo == "Editado pela Maria"


def test_relato_excluido_no_hub_nao_e_reimportado(db_session, pasta, mapa_arq, maria, contar):
    mapa = mapa_arq({"Maria Silva": "maria@example.com"})
    escrever(pasta, "a.json")
    _executar(db_session, pasta, mapa)
    rel, _ = _relato_de(db_session, "a.json")
    relatos.excluir(db_session, maria.id, rel.id)
    r = _executar(db_session, pasta, mapa)
    assert r["contagem"]["excluido_no_hub"] == 1 and r["contagem"]["importar"] == 0
    assert contar() == (0, 1)


# --- arquivos recusados -------------------------------------------------------------------------------------

def test_recusados_e_o_resto_segue(db_session, pasta, contar):
    escrever(pasta, "bom.json")
    escrever(pasta, "a_json_invalido.json", bruto=b"{oops")
    escrever(pasta, "b_nao_utf8.json", bruto=b"\xff\xfe\x00")
    escrever(pasta, "c_lista.json", bruto=b"[]")
    faltando = relato_json()
    del faltando["url"]
    escrever(pasta, "d_faltando.json", faltando)
    escrever(pasta, "e_tipo.json", relato_json(prioridade=3))
    escrever(pasta, "f_vazio.json", relato_json(relato="   "))
    escrever(pasta, "g_data.json", relato_json(data="ontem"))
    escrever(pasta, "h_grande.json", bruto=b'{"relato": "' + b"x" * 1_100_000 + b'"}')
    escrever(pasta, "i_resposta_longa.json", relato_json(resposta_dev="y" * 2000))
    r = _executar(db_session, pasta)
    assert r["contagem"]["importar"] == 1 and r["contagem"]["recusado"] == 9
    motivos = {i["arquivo"]: i["motivo"] for i in r["acoes"]["recusado"]}
    assert motivos["d_faltando.json"] == "chave ausente: url"
    assert motivos["f_vazio.json"] == "relato vazio"
    assert motivos["h_grande.json"] == "arquivo acima de 1 MB"
    assert contar() == (1, 1)
    assert "y" * 50 not in json.dumps(r)


def test_so_json_regulares_da_pasta(db_session, pasta):
    escrever(pasta, "a.json")
    (pasta / "sub").mkdir()
    escrever(pasta / "sub", "b.json")
    (pasta / "nota.txt").write_text("x")
    assert _executar(db_session, pasta)["arquivos_lidos"] == 1


# --- transacao unica ----------------------------------------------------------------------------------------

def test_erro_no_meio_da_gravacao_nao_grava_nada(db_session, pasta, mapa_arq, maria, abrir, contar, monkeypatch, capsys):
    for i in range(4):
        escrever(pasta, f"2026-03-1{i}_aaaa000{i}.json", relato_json(relato=f"R{i}"))
    original = relatos.criar_importado
    chamadas = []

    def _falha_na_terceira(*a, **kw):
        chamadas.append(1)
        if len(chamadas) == 3:
            raise RuntimeError("falha simulada com mysql+pymysql://u:p@h/db")
        return original(*a, **kw)

    monkeypatch.setattr(relatos, "criar_importado", _falha_na_terceira)
    assert _cli(pasta, mapa_arq({"Maria Silva": "maria@example.com"}), abrir) == 1
    assert contar() == (0, 0)
    saida = capsys.readouterr()
    assert "Traceback" not in saida.out + saida.err and "pymysql" not in saida.out + saida.err


# --- privacidade do relatorio e visibilidade ----------------------------------------------------------------

def test_relatorio_e_saida_nao_vazam_conteudo_url_resposta_nem_email(
    db_session, pasta, mapa_arq, maria, abrir, capsys, tmp_path
):
    escrever(pasta, "a.json")
    escrever(pasta, "b.json", relato_json(relator="Desconhecido"))
    destino = tmp_path / "rel.json"
    assert _cli(pasta, mapa_arq({"Maria Silva": "maria@example.com"}), abrir, "--relatorio-json", str(destino)) == 0
    saida = capsys.readouterr()
    tudo = saida.out + saida.err + destino.read_text(encoding="utf-8")
    for proibido in (TEXTO_SECRETO, "XYZZY", URL_SECRETA, RESPOSTA_SECRETA, "QWERTY", "@", "maria@example.com"):
        assert proibido not in tudo
    assert "Desconhecido" in tudo and "a.json" in tudo


def test_relatos_importados_so_aparecem_para_o_autor_mapeado(db_session, pasta, mapa_arq, maria, criar_usuario_teste, client, headers_de):
    outro, _ = criar_usuario_teste()
    escrever(pasta, "a.json")
    escrever(pasta, "b.json", relato_json(relator="Sem mapa"))
    _executar(db_session, pasta, mapa_arq({"Maria Silva": "maria@example.com"}))
    db_session.flush()
    a, _ = _relato_de(db_session, "a.json")
    b, _ = _relato_de(db_session, "b.json")
    url = "/api/v1/relatos"
    suas = client.get(url, params={"escopo": "meus"}, headers=headers_de(maria)).json()
    ids = {i["id"] for i in suas["itens"]}
    assert ids == {a.id}
    for quem in (outro, maria):
        for rel in (a, b):
            r = client.get(f"{url}/{rel.id}", headers=headers_de(quem))
            assert r.status_code == (200 if (quem is maria and rel is a) else 404)
    assert client.get(url, headers=headers_de(outro)).json()["itens"] == []
    from knowledge_hub.modules.relatos.models import Relato as R
    assert db_session.get(R, a.id).visibilidade == "privado"


# --- estatico: regra 10 ---------------------------------------------------------------------------------------

_PROIBIDOS = re.compile(
    r"\.write_text|\.write_bytes|\.unlink|\.rename|\.rmdir|\.touch\(|\.chmod|\.mkdir|\.truncate|\.symlink_to|\.hardlink_to"
    r"|os\.(remove|rename|replace|unlink|rmdir|mkdir|makedirs|chmod|utime|truncate)|shutil|tempfile|requests|httpx|urllib|socket"
)


def _fontes():
    raiz = Path(service.__file__).parent
    return {p.name: p.read_text(encoding="utf-8") for p in raiz.glob("*.py")}


def test_modulo_nao_escreve_remove_renomeia_nem_usa_rede():
    for nome, texto in _fontes().items():
        achado = _PROIBIDOS.search(texto)
        assert achado is None, f"{nome}: {achado and achado.group(0)}"


def test_open_so_leitura_binaria_e_unico_open_de_escrita_e_o_do_relatorio():
    for nome, texto in _fontes().items():
        for m in re.finditer(r"\bopen\(([^)]*)\)", texto):
            args = m.group(1)
            if nome == "cli.py" and "destino" in args and '"w"' in args:
                continue
            assert '"rb"' in args, f"{nome}: open({args})"
    assert len(re.findall(r'"w"', _fontes()["cli.py"])) == 1


# --- ja_integrado (fase 9): relato ja enviado pela API ----------------------------------------------------

def _enviado_pela_api(db, autor, nome_arquivo, texto="Texto revisado enviado pela API"):
    from knowledge_hub.modules.relatos.schemas import RelatoCriarIn

    rel, criado = relatos.criar_ou_obter(
        db, autor.id,
        RelatoCriarIn(titulo="T", conteudo=texto, chave_externa=f"{service.ORIGEM}:{nome_arquivo}"),
        fonte="integracao",
    )
    assert criado
    return rel


def test_ja_integrado_nao_importa_e_os_demais_sim(db_session, pasta, mapa_arq, maria, contar, criar_usuario_teste):
    outra, _ = criar_usuario_teste(nome="Outra")  # a chave vale de qualquer autor
    escrever(pasta, "2026-03-10_aaaa0001.json", relato_json(relato="Ja enviado"))
    escrever(pasta, "2026-03-11_aaaa0002.json", relato_json(relato="Novo"))
    _enviado_pela_api(db_session, outra, "2026-03-10_aaaa0001.json")
    antes = contar()
    mapa = mapa_arq({"Maria Silva": "maria@example.com"})
    r = _executar(db_session, pasta, mapa)
    assert r["contagem"]["ja_integrado"] == 1 and r["contagem"]["importar"] == 1
    assert r["acoes"]["ja_integrado"] == [{"arquivo": "2026-03-10_aaaa0001.json"}]
    assert contar() == (antes[0] + 1, antes[1] + 1)
    assert db_session.scalar(
        select(ImportacaoJson).where(ImportacaoJson.arquivo == "2026-03-10_aaaa0001.json")
    ) is None
    # reexecucao idempotente
    r2 = _executar(db_session, pasta, mapa)
    assert r2["contagem"]["ja_integrado"] == 1 and r2["contagem"]["sem_mudanca"] == 1
    assert r2["contagem"]["importar"] == 0 and contar() == (antes[0] + 1, antes[1] + 1)


def test_ja_integrado_nao_conta_como_relator_nao_mapeado(db_session, pasta, maria):
    escrever(pasta, "2026-03-10_aaaa0001.json", relato_json(relator="Desconhecido"))
    _enviado_pela_api(db_session, maria, "2026-03-10_aaaa0001.json")
    r = _executar(db_session, pasta)
    assert r["relatores_nao_mapeados"] == [] and r["contagem"]["ja_integrado"] == 1


def test_dry_run_mostra_ja_integrado_e_grava_nada(db_session, pasta, maria, abrir, contar, capsys):
    escrever(pasta, "2026-03-10_aaaa0001.json")
    _enviado_pela_api(db_session, maria, "2026-03-10_aaaa0001.json")
    assert _cli(pasta, None, abrir, "--dry-run") == 0
    saida = capsys.readouterr().out
    assert "ja_integrado: 1" in saida and "[ja_integrado]" in saida and "2026-03-10_aaaa0001.json" in saida
    assert TEXTO_SECRETO not in saida
    assert contar()[1] == 0  # o dry-run desfaz tudo (inclusive o relato de preparo); nada de importacao


def test_arquivo_ja_importado_segue_o_fluxo_atual_mesmo_com_chave_igual(db_session, pasta, mapa_arq, maria):
    escrever(pasta, "2026-03-10_aaaa0001.json")
    mapa = mapa_arq({"Maria Silva": "maria@example.com"})
    assert _executar(db_session, pasta, mapa)["contagem"]["importar"] == 1
    _enviado_pela_api(db_session, maria, "2026-03-10_aaaa0001.json")
    r = _executar(db_session, pasta, mapa)
    assert r["contagem"]["sem_mudanca"] == 1 and r["contagem"]["ja_integrado"] == 0


def test_nome_de_arquivo_fora_do_padrao_ou_longo_nao_quebra_a_importacao(db_session, pasta, contar):
    nomes = ["relato com espaço.json", "relação-ção.json", ("x" * 130) + ".json", "ok_1.json"]
    for n in nomes:
        escrever(pasta, n, relato_json(relato=f"Texto de {n}"))
    r = _executar(db_session, pasta)
    assert r["contagem"]["importar"] == 4 and r["contagem"]["ja_integrado"] == 0
    assert _executar(db_session, pasta)["contagem"]["sem_mudanca"] == 4


def test_so_a_chave_exata_conta_como_integrada(db_session, pasta, maria):
    escrever(pasta, "a.json")
    from knowledge_hub.modules.relatos.schemas import RelatoCriarIn

    relatos.criar_ou_obter(db_session, maria.id, RelatoCriarIn(titulo="T", conteudo="C", chave_externa="outra-origem:a.json"))
    relatos.criar_ou_obter(db_session, maria.id, RelatoCriarIn(titulo="T", conteudo="C", chave_externa="audio-transcriber:A.json"))
    r = _executar(db_session, pasta)
    assert r["contagem"]["ja_integrado"] == 0 and r["contagem"]["importar"] == 1
