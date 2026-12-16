"""Fase 8.3: rotas de sugestoes, relacionados e desfazer."""

import threading

import pytest
from sqlalchemy import func, select, text

from knowledge_hub.modules.relacionamentos.models import Relacionamento, SugestaoRelacionamento

SUG = "/api/v1/sugestoes"


@pytest.fixture
def trio(mundo):
    return mundo.usuario("Ana"), mundo.usuario("Beto"), mundo.usuario("Caio")


def _ids(resp):
    return [s["id"] for s in resp.json()]


def _estado(mundo, sugestao_id):
    with mundo.engine.connect() as conn:
        return conn.execute(text("SELECT estado FROM sugestoes_relacionamento WHERE id = :i"), {"i": sugestao_id}).scalar_one()


def _n_relacionamentos(mundo):
    with mundo.engine.connect() as conn:
        return conn.execute(text("SELECT COUNT(*) FROM relacionamentos")).scalar_one()


def _alterar(cliente, mundo, autor, relato_id, **dados):
    resp = cliente.patch(f"/api/v1/relatos/{relato_id}", json=dados, headers=mundo.headers(autor))
    assert resp.status_code == 200


# --- GET /sugestoes ----------------------------------------------------------------------------------------


def test_exige_login(cliente):
    assert cliente.get(SUG).status_code == 401
    assert cliente.post(f"{SUG}/1/confirmar").status_code == 401
    assert cliente.post(f"{SUG}/1/rejeitar").status_code == 401
    assert cliente.get("/api/v1/relatos/1/relacionados").status_code == 401
    assert cliente.delete("/api/v1/relacionamentos/1").status_code == 401


def test_autor_de_x_ve_a_sugestao_do_seu_ponto_de_vista(cliente, mundo, trio, sugerir):
    a, b, _ = trio
    x = mundo.relato(a, "Meu relato", visibilidade="publico")
    y = mundo.relato(b, "Relato de Beto", visibilidade="publico")
    sid = sugerir(x, y)
    corpo = cliente.get(SUG, headers=mundo.headers(a)).json()
    assert [s["id"] for s in corpo] == [sid]
    assert corpo[0]["meu_relato"]["id"] == x and corpo[0]["outro_relato"]["id"] == y
    assert corpo[0]["outro_relato"]["autor"]["nome"] == "Beto"
    corpo_b = cliente.get(SUG, headers=mundo.headers(b)).json()
    assert corpo_b[0]["meu_relato"]["id"] == y and corpo_b[0]["outro_relato"]["id"] == x


def test_autor_de_y_so_ve_se_ve_x(cliente, mundo, trio, sugerir):
    a, b, _ = trio
    x = mundo.relato(a, "X", visibilidade="privado")
    y = mundo.relato(b, "Y", visibilidade="publico")
    sugerir(x, y)
    assert cliente.get(SUG, headers=mundo.headers(b)).json() == []  # Beto nao ve X
    assert len(cliente.get(SUG, headers=mundo.headers(a)).json()) == 1  # Ana ve os dois


def test_terceiro_nao_ve(cliente, mundo, trio, sugerir):
    a, b, c = trio
    sugerir(mundo.relato(a, "X", visibilidade="publico"), mundo.relato(b, "Y", visibilidade="publico"))
    assert cliente.get(SUG, headers=mundo.headers(c)).json() == []


def test_some_quando_um_relato_fica_privado_e_reaparece(cliente, mundo, trio, sugerir):
    a, b, _ = trio
    x = mundo.relato(a, "X", visibilidade="publico")
    y = mundo.relato(b, "Y", visibilidade="publico")
    sid = sugerir(x, y)
    _alterar(cliente, mundo, b, y, visibilidade="privado")
    assert cliente.get(SUG, headers=mundo.headers(a)).json() == []  # Ana nao ve mais Y
    assert _ids(cliente.get(SUG, headers=mundo.headers(b))) == [sid]  # Beto ainda ve os dois (Y e dele)
    _alterar(cliente, mundo, b, y, visibilidade="publico")
    assert _ids(cliente.get(SUG, headers=mundo.headers(a))) == [sid]


def test_autor_de_y_continua_vendo_quando_ele_mesmo_deixa_y_privado(cliente, mundo, trio, sugerir):
    a, b, _ = trio
    x = mundo.relato(a, "X", visibilidade="publico")
    y = mundo.relato(b, "Y", visibilidade="publico")
    sid = sugerir(x, y)
    _alterar(cliente, mundo, b, y, visibilidade="privado")
    assert _ids(cliente.get(SUG, headers=mundo.headers(b))) == [sid]  # Beto ve X (publico) e Y (dele)


def test_so_pendentes_ordenadas_por_similaridade_e_limite(cliente, mundo, trio, sugerir):
    a, b, c = trio
    x = mundo.relato(a, "X", visibilidade="publico")
    y1, y2, y3 = (mundo.relato(u, "Y", visibilidade="publico") for u in (b, c, b))
    s1 = sugerir(x, y1, 0.70)
    s2 = sugerir(x, y2, 0.90)
    sugerir(x, y3, 0.99, estado="rejeitada")
    resp = cliente.get(SUG, headers=mundo.headers(a))
    assert _ids(resp) == [s2, s1]
    assert _ids(cliente.get(f"{SUG}?limite=1", headers=mundo.headers(a))) == [s2]


def test_par_com_os_dois_relatos_do_mesmo_usuario_fica_de_fora(cliente, mundo, trio, sugerir):
    a, _, _ = trio
    sugerir(mundo.relato(a, "X", visibilidade="publico"), mundo.relato(a, "Y", visibilidade="publico"))
    assert cliente.get(SUG, headers=mundo.headers(a)).json() == []


@pytest.mark.parametrize("limite", ["0", "51", "x"])
def test_limite_invalido_da_422_sem_eco(cliente, mundo, trio, limite):
    resp = cliente.get(f"{SUG}?limite={limite}", headers=mundo.headers(trio[0]))
    assert resp.status_code == 422 and resp.json()["detail"] == "Requisição inválida."
    assert resp.json()["campos"] == [{"campo": "limite", "erro": resp.json()["campos"][0]["erro"]}]
    assert f'"{limite}"' not in resp.text


def test_resposta_sem_email_similaridade_modelo_nem_ids_de_usuario(cliente, mundo, trio, sugerir):
    a, b, _ = trio
    sugerir(mundo.relato(a, "X", visibilidade="publico"), mundo.relato(b, "Y", visibilidade="publico"), 0.8123)
    texto = cliente.get(SUG, headers=mundo.headers(a)).text.lower()
    for proibido in ("@example.com", "similaridade", "0.8123", "bge-m3", "modelo", "decidida", "criado_por"):
        assert proibido not in texto


# --- confirmar / rejeitar ---------------------------------------------------------------------------------


def test_confirmar_cria_relacionamento_e_marca_a_sugestao(cliente, mundo, trio, sugerir):
    a, b, _ = trio
    x = mundo.relato(a, "X", visibilidade="publico")
    y = mundo.relato(b, "Y", visibilidade="publico")
    sid = sugerir(x, y)
    resp = cliente.post(f"{SUG}/{sid}/confirmar", headers=mundo.headers(b))  # o autor de Y confirma
    assert resp.status_code == 201
    corpo = resp.json()
    assert set(corpo) == {"relacionamento_id", "relato", "criado_em"} and corpo["relato"]["id"] == x
    assert _estado(mundo, sid) == "confirmada" and _n_relacionamentos(mundo) == 1
    with mundo.engine.connect() as conn:
        linha = conn.execute(text("SELECT sugestao_id, criado_por, origem FROM relacionamentos")).one()
        assert tuple(linha) == (sid, b.id, "sugestao")
        assert conn.execute(text("SELECT decidida_por FROM sugestoes_relacionamento WHERE id = :i"), {"i": sid}).scalar_one() == b.id
    # o outro autor recebe 409 depois, e a sugestao sai da lista dos dois
    assert cliente.post(f"{SUG}/{sid}/confirmar", headers=mundo.headers(a)).status_code == 409
    assert cliente.post(f"{SUG}/{sid}/rejeitar", headers=mundo.headers(a)).status_code == 409
    assert cliente.get(SUG, headers=mundo.headers(a)).json() == []
    assert _n_relacionamentos(mundo) == 1


def test_rejeitar_some_para_os_dois(cliente, mundo, trio, sugerir):
    a, b, _ = trio
    sid = sugerir(mundo.relato(a, "X", visibilidade="publico"), mundo.relato(b, "Y", visibilidade="publico"))
    assert cliente.post(f"{SUG}/{sid}/rejeitar", headers=mundo.headers(a)).status_code == 204
    assert _estado(mundo, sid) == "rejeitada" and _n_relacionamentos(mundo) == 0
    for u in (a, b):
        assert cliente.get(SUG, headers=mundo.headers(u)).json() == []
    assert cliente.post(f"{SUG}/{sid}/rejeitar", headers=mundo.headers(b)).status_code == 409


def test_404_igual_para_alheia_invisivel_e_inexistente(cliente, mundo, trio, sugerir):
    a, b, c = trio
    x = mundo.relato(a, "X", visibilidade="privado")
    y = mundo.relato(b, "Y", visibilidade="publico")
    sid = sugerir(x, y)
    respostas = [
        cliente.post(f"{SUG}/{sid}/confirmar", headers=mundo.headers(c)),  # alheia
        cliente.post(f"{SUG}/{sid}/confirmar", headers=mundo.headers(b)),  # invisivel (Beto nao ve X)
        cliente.post(f"{SUG}/999999999/confirmar", headers=mundo.headers(a)),  # inexistente
        cliente.post(f"{SUG}/{sid}/rejeitar", headers=mundo.headers(c)),
        cliente.post(f"{SUG}/{sid}/rejeitar", headers=mundo.headers(b)),
        cliente.post(f"{SUG}/999999999/rejeitar", headers=mundo.headers(a)),
    ]
    assert {r.status_code for r in respostas} == {404}
    assert len({r.text for r in respostas}) == 1
    assert _estado(mundo, sid) == "pendente"


def test_confirmar_apos_o_relato_ficar_invisivel_da_404(cliente, mundo, trio, sugerir):
    a, b, _ = trio
    x = mundo.relato(a, "X", visibilidade="publico")
    y = mundo.relato(b, "Y", visibilidade="publico")
    sid = sugerir(x, y)
    _alterar(cliente, mundo, b, y, visibilidade="privado")
    assert cliente.post(f"{SUG}/{sid}/confirmar", headers=mundo.headers(a)).status_code == 404


def test_confirmar_com_relacionamento_ja_existente_da_409(cliente, mundo, trio, sugerir):
    a, b, _ = trio
    x = mundo.relato(a, "X", visibilidade="publico")
    y = mundo.relato(b, "Y", visibilidade="publico")
    sid = sugerir(x, y)
    mundo.db.add(Relacionamento(relato_menor_id=min(x, y), relato_maior_id=max(x, y), origem="sugestao"))
    mundo.db.commit()
    assert cliente.post(f"{SUG}/{sid}/confirmar", headers=mundo.headers(a)).status_code == 409
    assert _estado(mundo, sid) == "pendente"


def test_corrida_de_duas_confirmacoes_da_um_201_e_um_409(cliente, mundo, trio, sugerir):
    a, b, _ = trio
    sid = sugerir(mundo.relato(a, "X", visibilidade="publico"), mundo.relato(b, "Y", visibilidade="publico"))
    barreira = threading.Barrier(2)
    codigos: list[int] = []

    def _confirmar(usuario):
        barreira.wait()
        codigos.append(cliente.post(f"{SUG}/{sid}/confirmar", headers=mundo.headers(usuario)).status_code)

    threads = [threading.Thread(target=_confirmar, args=(u,)) for u in (a, b)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert sorted(codigos) == [201, 409]
    assert _n_relacionamentos(mundo) == 1


@pytest.mark.parametrize("caminho", ["/sugestoes/0/confirmar", "/sugestoes/abc/rejeitar", "/relatos/0/relacionados", "/relacionamentos/x"])
def test_id_invalido_da_422_sem_eco(cliente, mundo, trio, caminho):
    metodo = cliente.delete if caminho.startswith("/relacionamentos") else (cliente.get if "relacionados" in caminho else cliente.post)
    resp = metodo(f"/api/v1{caminho}", headers=mundo.headers(trio[0]))
    assert resp.status_code == 422 and "abc" not in resp.text and resp.json()["detail"] == "Requisição inválida."


# --- relacionados do relato e desfazer --------------------------------------------------------------------


def _confirmada(cliente, mundo, sugerir, autor_que_confirma, x, y):
    sid = sugerir(x, y)
    resp = cliente.post(f"{SUG}/{sid}/confirmar", headers=mundo.headers(autor_que_confirma))
    assert resp.status_code == 201
    return resp.json()["relacionamento_id"]


def test_relacionados_visiveis_para_terceiro_que_ve_os_dois(cliente, mundo, trio, sugerir):
    a, b, c = trio
    x = mundo.relato(a, "X", visibilidade="publico")
    y = mundo.relato(b, "Y", visibilidade="publico")
    rid = _confirmada(cliente, mundo, sugerir, b, x, y)
    for u, outro in ((a, y), (b, x), (c, y)):
        resp = cliente.get(f"/api/v1/relatos/{x if outro == y else y}/relacionados", headers=mundo.headers(u))
        assert resp.status_code == 200
        item = resp.json()[0]
        assert item["relacionamento_id"] == rid and item["relato"]["id"] == outro
    texto = cliente.get(f"/api/v1/relatos/{x}/relacionados", headers=mundo.headers(c)).text.lower()
    assert "@example.com" not in texto and "similaridade" not in texto


def test_relacionados_omite_o_relato_que_quem_pede_nao_ve(cliente, mundo, trio, sugerir):
    a, b, c = trio
    x = mundo.relato(a, "X", visibilidade="publico")
    y = mundo.relato(b, "Y", visibilidade="publico")
    _confirmada(cliente, mundo, sugerir, a, x, y)
    _alterar(cliente, mundo, b, y, visibilidade="privado")
    assert cliente.get(f"/api/v1/relatos/{x}/relacionados", headers=mundo.headers(c)).json() == []
    assert len(cliente.get(f"/api/v1/relatos/{x}/relacionados", headers=mundo.headers(b)).json()) == 1
    assert cliente.get(f"/api/v1/relatos/{y}/relacionados", headers=mundo.headers(c)).status_code == 404


def test_relacionados_de_relato_invisivel_ou_inexistente_da_404(cliente, mundo, trio):
    a, b, _ = trio
    privado = mundo.relato(a, "X", visibilidade="privado")
    r1 = cliente.get(f"/api/v1/relatos/{privado}/relacionados", headers=mundo.headers(b))
    r2 = cliente.get("/api/v1/relatos/999999999/relacionados", headers=mundo.headers(b))
    assert r1.status_code == r2.status_code == 404 and r1.text == r2.text


def test_relacionados_ordenados_do_mais_recente(cliente, mundo, trio, sugerir):
    a, b, c = trio
    x = mundo.relato(a, "X", visibilidade="publico")
    y1 = mundo.relato(b, "Y1", visibilidade="publico")
    y2 = mundo.relato(c, "Y2", visibilidade="publico")
    r1 = _confirmada(cliente, mundo, sugerir, a, x, y1)
    r2 = _confirmada(cliente, mundo, sugerir, a, x, y2)
    ordem = [i["relacionamento_id"] for i in cliente.get(f"/api/v1/relatos/{x}/relacionados", headers=mundo.headers(a)).json()]
    assert ordem == [r2, r1]


def test_desfazer_matriz_e_o_par_nao_volta(cliente, mundo, trio, sugerir):
    a, b, c = trio
    x = mundo.relato(a, "X", visibilidade="publico")
    y = mundo.relato(b, "Y", visibilidade="publico")
    rid = _confirmada(cliente, mundo, sugerir, a, x, y)
    url = f"/api/v1/relacionamentos/{rid}"
    assert cliente.delete(url, headers=mundo.headers(c)).status_code == 403  # ve os dois, nao e autor
    _alterar(cliente, mundo, b, y, visibilidade="privado")
    assert cliente.delete(url, headers=mundo.headers(c)).status_code == 404  # nao ve mais Y
    assert cliente.delete("/api/v1/relacionamentos/999999999", headers=mundo.headers(c)).status_code == 404
    assert cliente.delete(url, headers=mundo.headers(b)).status_code == 204  # autor de Y que ve os dois
    assert _n_relacionamentos(mundo) == 0
    assert cliente.delete(url, headers=mundo.headers(b)).status_code == 404
    _alterar(cliente, mundo, b, y, visibilidade="publico")
    # a sugestao de origem segue confirmada: o par nao volta como pendente
    assert cliente.get(SUG, headers=mundo.headers(a)).json() == []
    with mundo.engine.connect() as conn:
        assert conn.execute(text("SELECT estado FROM sugestoes_relacionamento")).scalar_one() == "confirmada"


def test_modulo_nao_importa_modelos_de_outros_modulos():
    from pathlib import Path

    raiz = Path(__file__).resolve().parents[2] / "knowledge_hub" / "modules" / "relacionamentos"
    for arquivo in raiz.glob("*.py"):
        fonte = arquivo.read_text(encoding="utf-8")
        for proibido in ("relatos.models", "colecoes.models", "embeddings.models", "identidade.models"):
            assert proibido not in fonte, (arquivo.name, proibido)
