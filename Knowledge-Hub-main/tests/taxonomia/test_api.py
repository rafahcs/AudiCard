import json

import pytest

from knowledge_hub.modules.colecoes import service as colecoes
from knowledge_hub.modules.colecoes.schemas import ColecaoCriarIn
from knowledge_hub.modules.taxonomia import service

C = "/api/v1/conceitos"
T = "/api/v1/termos/relatos"
R = "/api/v1/relatos"


def _h(usuarios, chave):
    return usuarios[chave][1]


def _criar(client, usuarios, chave="A", preferido="Lentidão", sinonimos=("demora", "travando"), **extra):
    r = client.post(
        C,
        json={"termo_preferido": preferido, "sinonimos": list(sinonimos), **extra},
        headers=_h(usuarios, chave),
    )
    assert r.status_code == 201, r.text
    return r.json()


def _ligar(client, usuarios, chave, relato_id, conceito_id):
    return client.post(f"{R}/{relato_id}/conceitos", json={"conceito_id": conceito_id}, headers=_h(usuarios, chave))


def _ids(pagina):
    return {i["id"] for i in pagina["itens"]}


# --- autenticacao -----------------------------------------------------------------------------

@pytest.mark.parametrize(
    "metodo,url,corpo",
    [
        ("post", C, {"termo_preferido": "x"}),
        ("get", C, None),
        ("get", f"{C}/1", None),
        ("patch", f"{C}/1", {"descricao": "x"}),
        ("delete", f"{C}/1", None),
        ("post", f"{C}/1/termos", {"termo": "x"}),
        ("delete", f"{C}/1/termos/1", None),
        ("put", f"{C}/1/termos/1/preferido", None),
        ("get", f"{C}/1/relatos", None),
        ("get", f"{T}?termo=x", None),
        ("get", f"{R}/1/conceitos", None),
        ("post", f"{R}/1/conceitos", {"conceito_id": 1}),
        ("delete", f"{R}/1/conceitos/1", None),
    ],
)
def test_sem_autenticacao_401(client, metodo, url, corpo):
    r = getattr(client, metodo)(url, **({"json": corpo} if corpo is not None else {}))
    assert r.status_code == 401


# --- rotas 1 a 8 ------------------------------------------------------------------------------

def test_criar_obter_e_listar(client, usuarios):
    c = _criar(client, usuarios, descricao="para lentidão de tela")
    assert c["termo_preferido"] == "Lentidão"
    assert [(t["termo"], t["preferido"]) for t in c["termos"]] == [
        ("Lentidão", True), ("demora", False), ("travando", False),
    ]
    assert c["criado_por"]["nome"] == "Ana" and c["pode_editar"] is True and c["descricao"]
    visto_por_b = client.get(f"{C}/{c['id']}", headers=_h(usuarios, "B"))
    assert visto_por_b.status_code == 200 and visto_por_b.json()["pode_editar"] is False
    admin = client.get(f"{C}/{c['id']}", headers=_h(usuarios, "D")).json()
    assert admin["pode_editar"] is True
    lista = client.get(C, headers=_h(usuarios, "B")).json()
    assert _ids(lista) == {c["id"]}


def test_criar_validacoes_422(client, usuarios):
    h = _h(usuarios, "A")
    for corpo in (
        {"termo_preferido": ""},
        {"termo_preferido": "x" * 101},
        {"termo_preferido": "x", "sinonimos": ["a", "A"]},
        {"termo_preferido": "Lentidão", "sinonimos": ["lentidao"]},
        {"termo_preferido": "x", "sinonimos": [f"s{i}" for i in range(50)]},
        {"termo_preferido": "x", "descricao": "d" * 501},
        {"termo_preferido": "x", "criado_por": 2},
        {"termo_preferido": "x", "autor_id": 2},
        {},
    ):
        assert client.post(C, json=corpo, headers=h).status_code == 422, corpo


def test_criar_termo_de_outro_conceito_409_com_conceito_id(client, usuarios):
    c = _criar(client, usuarios)
    r = client.post(C, json={"termo_preferido": "Outro", "sinonimos": ["Demora"]}, headers=_h(usuarios, "B"))
    assert r.status_code == 409
    assert r.json() == {"detail": "Termo já pertence a outro conceito.", "conceito_id": c["id"]}
    assert client.get(f"{C}?q=Outro", headers=_h(usuarios, "B")).json()["itens"] == []


def test_listar_com_q_e_paginacao(client, usuarios):
    c1 = _criar(client, usuarios)
    c2 = _criar(client, usuarios, preferido="Login", sinonimos=["entrar"])
    h = _h(usuarios, "B")
    assert _ids(client.get(f"{C}?q=DEMO", headers=h).json()) == {c1["id"]}
    assert _ids(client.get(f"{C}?q=lentidao", headers=h).json()) == {c1["id"]}
    assert client.get(f"{C}?q=%25", headers=h).json()["itens"] == []
    p1 = client.get(f"{C}?limite=1", headers=h).json()
    assert [i["id"] for i in p1["itens"]] == [c2["id"]] and p1["proximo_antes_de_id"] == c2["id"]
    p2 = client.get(f"{C}?limite=1&antes_de_id={p1['proximo_antes_de_id']}", headers=h).json()
    assert [i["id"] for i in p2["itens"]] == [c1["id"]] and p2["proximo_antes_de_id"] is None
    for qs in ("limite=0", "limite=101", "antes_de_id=0"):
        assert client.get(f"{C}?{qs}", headers=h).status_code == 422


def test_obter_inexistente_404(client, usuarios):
    assert client.get(f"{C}/999999", headers=_h(usuarios, "A")).status_code == 404
    assert client.get(f"{C}/0", headers=_h(usuarios, "A")).status_code == 422


def test_patch_descricao_e_permissoes(client, usuarios):
    c = _criar(client, usuarios)
    url = f"{C}/{c['id']}"
    r = client.patch(url, json={"descricao": "nova"}, headers=_h(usuarios, "A"))
    assert r.status_code == 200 and r.json()["descricao"] == "nova"
    assert client.patch(url, json={"descricao": None}, headers=_h(usuarios, "D")).json()["descricao"] is None
    assert client.patch(url, json={"descricao": "x"}, headers=_h(usuarios, "B")).status_code == 403
    assert client.patch(f"{C}/999999", json={"descricao": "x"}, headers=_h(usuarios, "A")).status_code == 404
    assert client.patch(url, json={}, headers=_h(usuarios, "A")).status_code == 422
    assert client.patch(url, json={"descricao": "x", "criado_por": 3}, headers=_h(usuarios, "A")).status_code == 422
    assert client.patch(url, json={"descricao": "d" * 501}, headers=_h(usuarios, "A")).status_code == 422


def test_adicionar_termo(client, usuarios):
    c = _criar(client, usuarios)
    url = f"{C}/{c['id']}/termos"
    r = client.post(url, json={"termo": "  lerdeza  "}, headers=_h(usuarios, "A"))
    assert r.status_code == 201
    assert "lerdeza" in [t["termo"] for t in r.json()["termos"]]
    assert client.post(url, json={"termo": "x"}, headers=_h(usuarios, "B")).status_code == 403
    assert client.post(f"{C}/999999/termos", json={"termo": "x"}, headers=_h(usuarios, "A")).status_code == 404
    assert client.post(url, json={"termo": "  "}, headers=_h(usuarios, "A")).status_code == 422
    assert client.post(url, json={"termo": "y", "preferido": True}, headers=_h(usuarios, "A")).status_code == 422
    neste = client.post(url, json={"termo": "DEMORA"}, headers=_h(usuarios, "A"))
    assert neste.status_code == 409 and neste.json()["conceito_id"] == c["id"]
    outro = _criar(client, usuarios, preferido="Login", sinonimos=[])
    de_outro = client.post(f"{C}/{outro['id']}/termos", json={"termo": "travando"}, headers=_h(usuarios, "A"))
    assert de_outro.status_code == 409
    assert de_outro.json() == {"detail": "Termo já pertence a outro conceito.", "conceito_id": c["id"]}


def test_adicionar_termo_limite_409(client, usuarios, monkeypatch):
    monkeypatch.setattr(service, "MAX_TERMOS_POR_CONCEITO", 3)
    c = _criar(client, usuarios)
    r = client.post(f"{C}/{c['id']}/termos", json={"termo": "mais"}, headers=_h(usuarios, "A"))
    assert r.status_code == 409 and "conceito_id" not in r.json()


def test_remover_termo(client, usuarios):
    c = _criar(client, usuarios)
    pref, sin = c["termos"][0], c["termos"][1]
    h = _h(usuarios, "A")
    assert client.delete(f"{C}/{c['id']}/termos/{sin['id']}", headers=_h(usuarios, "B")).status_code == 403
    r = client.delete(f"{C}/{c['id']}/termos/{pref['id']}", headers=h)
    assert r.status_code == 409
    assert r.json()["detail"] == "O termo preferido não pode ser removido; escolha outro antes."
    assert client.delete(f"{C}/{c['id']}/termos/{sin['id']}", headers=h).status_code == 204
    assert client.delete(f"{C}/{c['id']}/termos/{sin['id']}", headers=h).status_code == 404
    assert client.delete(f"{C}/999999/termos/{sin['id']}", headers=h).status_code == 404
    atual = client.get(f"{C}/{c['id']}", headers=h).json()
    assert len(atual["termos"]) == 2


def test_tornar_preferido(client, usuarios):
    c = _criar(client, usuarios)
    alvo = c["termos"][1]
    url = f"{C}/{c['id']}/termos/{alvo['id']}/preferido"
    assert client.put(url, headers=_h(usuarios, "B")).status_code == 403
    r = client.put(url, headers=_h(usuarios, "D"))
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["termo_preferido"] == "demora"
    assert [t["termo"] for t in corpo["termos"] if t["preferido"]] == ["demora"]
    assert client.put(f"{C}/{c['id']}/termos/999999/preferido", headers=_h(usuarios, "A")).status_code == 404
    assert client.put(f"{C}/999999/termos/{alvo['id']}/preferido", headers=_h(usuarios, "A")).status_code == 404


def test_excluir_conceito(client, usuarios, novo_relato):
    livre = _criar(client, usuarios, preferido="Livre", sinonimos=["a1"])
    em_uso = _criar(client, usuarios)
    r = novo_relato(usuarios["A"][0], "privado")
    assert _ligar(client, usuarios, "A", r.id, em_uso["id"]).status_code == 204
    assert client.delete(f"{C}/{livre['id']}", headers=_h(usuarios, "B")).status_code == 403
    assert client.delete(f"{C}/{livre['id']}", headers=_h(usuarios, "A")).status_code == 204
    assert client.get(f"{C}/{livre['id']}", headers=_h(usuarios, "A")).status_code == 404
    assert client.delete(f"{C}/{livre['id']}", headers=_h(usuarios, "A")).status_code == 404
    em = client.delete(f"{C}/{em_uso['id']}", headers=_h(usuarios, "D"))
    assert em.status_code == 409 and em.json() == {"detail": "Conceito em uso por relatos."}
    assert client.delete(f"{R}/{r.id}/conceitos/{em_uso['id']}", headers=_h(usuarios, "A")).status_code == 204
    assert client.delete(f"{C}/{em_uso['id']}", headers=_h(usuarios, "D")).status_code == 204


# --- rotas 9 a 13, busca por sinonimo e vazamento ---------------------------------------------

@pytest.fixture
def cenario(client, usuarios, novo_relato):
    """Conceito 'Lentidao' ligado a um relato publico e a um privado de A."""
    a = usuarios["A"][0]
    c = _criar(client, usuarios)
    publico = novo_relato(a, "publico", "Publico")
    privado = novo_relato(a, "privado", "Privado")
    for rel in (publico, privado):
        assert _ligar(client, usuarios, "A", rel.id, c["id"]).status_code == 204
    return c, publico, privado


def test_busca_por_sinonimo_igual_a_rota_do_conceito(client, usuarios, cenario):
    c, publico, privado = cenario
    h = _h(usuarios, "B")
    esperado = client.get(f"{C}/{c['id']}/relatos", headers=h).json()
    assert _ids(esperado) == {publico.id}
    for termo in ("demora", "Demora", "demóra", "DEMORA", "  demora "):
        r = client.get(T, params={"termo": termo}, headers=h)
        assert r.status_code == 200, termo
        corpo = r.json()
        assert corpo["conceito"]["id"] == c["id"]
        assert corpo["relatos"] == esperado
    autor = client.get(T, params={"termo": "demora"}, headers=_h(usuarios, "A")).json()
    assert _ids(autor["relatos"]) == {publico.id, privado.id}


def test_rota_10_termo_desconhecido_e_invalido(client, usuarios, cenario):
    h = _h(usuarios, "B")
    r = client.get(T, params={"termo": "nao existe"}, headers=h)
    assert r.status_code == 200
    assert r.json() == {"conceito": None, "relatos": {"itens": [], "proximo_antes_de_id": None}}
    assert client.get(T, params={"termo": "lent"}, headers=h).json()["conceito"] is None  # termo exato, nao trecho
    assert client.get(T, params={"termo": "   "}, headers=h).status_code == 422
    assert client.get(T, headers=h).status_code == 422
    assert client.get(T, params={"termo": "x", "limite": 0}, headers=h).status_code == 422


def test_rota_9_e_10_paginam(client, usuarios, novo_relato):
    a = usuarios["A"][0]
    c = _criar(client, usuarios)
    rels = [novo_relato(a, "publico", f"R{i}") for i in range(3)]
    for rel in rels:
        _ligar(client, usuarios, "A", rel.id, c["id"])
    h = _h(usuarios, "B")
    p1 = client.get(f"{C}/{c['id']}/relatos?limite=2", headers=h).json()
    assert [i["id"] for i in p1["itens"]] == [rels[2].id, rels[1].id] and p1["proximo_antes_de_id"] == rels[1].id
    p2 = client.get(T, params={"termo": "travando", "limite": 2, "antes_de_id": rels[1].id}, headers=h).json()
    assert [i["id"] for i in p2["relatos"]["itens"]] == [rels[0].id]
    assert client.get(f"{C}/999999/relatos", headers=h).status_code == 404


def test_vazamento_relato_privado_alheio(client, usuarios, cenario):
    c, publico, privado = cenario
    h = _h(usuarios, "B")
    assert privado.id not in _ids(client.get(f"{C}/{c['id']}/relatos", headers=h).json())
    por_termo = client.get(T, params={"termo": "demora"}, headers=h).json()
    assert privado.id not in _ids(por_termo["relatos"])
    assert client.get(f"{R}/{privado.id}/conceitos", headers=h).status_code == 404
    assert client.get(f"{R}/{publico.id}/conceitos", headers=h).status_code == 200
    # nenhum titulo/trecho do privado em qualquer resposta
    assert "Privado" not in json.dumps(por_termo)


def test_relato_colecao_so_para_membro(client, db_session, usuarios, novo_relato):
    a, b, cc = usuarios["A"][0], usuarios["B"][0], usuarios["C"][0]
    colecao = colecoes.criar(db_session, a.id, ColecaoCriarIn(nome="Equipe", tipo="coletiva"))
    colecoes.adicionar_membro(db_session, a.id, colecao.id, b.email)
    rel = novo_relato(a, "colecao", "Da colecao")
    colecoes.adicionar_relato(db_session, a.id, colecao.id, rel.id)
    c = _criar(client, usuarios)
    assert _ligar(client, usuarios, "A", rel.id, c["id"]).status_code == 204
    membro = client.get(T, params={"termo": "demora"}, headers=_h(usuarios, "B")).json()
    assert _ids(membro["relatos"]) == {rel.id}
    assert client.get(f"{R}/{rel.id}/conceitos", headers=_h(usuarios, "B")).status_code == 200
    nao_membro = client.get(T, params={"termo": "demora"}, headers=_h(usuarios, "C")).json()
    assert nao_membro["relatos"]["itens"] == []
    assert _ids(client.get(f"{C}/{c['id']}/relatos", headers=_h(usuarios, "C")).json()) == set()
    assert client.get(f"{R}/{rel.id}/conceitos", headers=_h(usuarios, "C")).status_code == 404


def test_rota_11_ordenada_e_visivel_ao_autor(client, usuarios, novo_relato):
    a = usuarios["A"][0]
    rel = novo_relato(a, "privado")
    z = _criar(client, usuarios, preferido="Zebra", sinonimos=[])
    al = _criar(client, usuarios, preferido="Alfa", sinonimos=[])
    for c in (z, al):
        _ligar(client, usuarios, "A", rel.id, c["id"])
    r = client.get(f"{R}/{rel.id}/conceitos", headers=_h(usuarios, "A"))
    assert [c["termo_preferido"] for c in r.json()] == ["Alfa", "Zebra"]
    assert client.get(f"{R}/999999/conceitos", headers=_h(usuarios, "A")).status_code == 404


def test_ligar_so_o_autor(client, usuarios, novo_relato):
    a = usuarios["A"][0]
    c = _criar(client, usuarios)
    publico = novo_relato(a, "publico")
    privado = novo_relato(a, "privado")
    assert _ligar(client, usuarios, "B", publico.id, c["id"]).status_code == 403
    assert _ligar(client, usuarios, "D", publico.id, c["id"]).status_code == 403
    assert _ligar(client, usuarios, "B", privado.id, c["id"]).status_code == 404
    assert _ligar(client, usuarios, "A", publico.id, 999999).status_code == 404
    assert _ligar(client, usuarios, "A", 999999, c["id"]).status_code == 404
    assert _ligar(client, usuarios, "A", publico.id, 2**63).status_code == 404
    assert _ligar(client, usuarios, "A", publico.id, c["id"]).status_code == 204
    assert _ligar(client, usuarios, "A", publico.id, c["id"]).status_code == 204  # idempotente
    assert len(client.get(f"{R}/{publico.id}/conceitos", headers=_h(usuarios, "A")).json()) == 1
    assert client.post(
        f"{R}/{publico.id}/conceitos", json={"conceito_id": c["id"], "autor_id": 2}, headers=_h(usuarios, "A")
    ).status_code == 422


def test_ligar_limite_409(client, usuarios, novo_relato, monkeypatch):
    monkeypatch.setattr(service, "MAX_CONCEITOS_POR_RELATO", 1)
    rel = novo_relato(usuarios["A"][0], "privado")
    c1 = _criar(client, usuarios, preferido="C1", sinonimos=[])
    c2 = _criar(client, usuarios, preferido="C2", sinonimos=[])
    assert _ligar(client, usuarios, "A", rel.id, c1["id"]).status_code == 204
    assert _ligar(client, usuarios, "A", rel.id, c2["id"]).status_code == 409


def test_desligar(client, usuarios, novo_relato):
    a = usuarios["A"][0]
    c = _criar(client, usuarios)
    publico = novo_relato(a, "publico")
    privado = novo_relato(a, "privado")
    _ligar(client, usuarios, "A", publico.id, c["id"])
    url = f"{R}/{publico.id}/conceitos/{c['id']}"
    assert client.delete(url, headers=_h(usuarios, "B")).status_code == 403
    assert client.delete(f"{R}/{privado.id}/conceitos/{c['id']}", headers=_h(usuarios, "B")).status_code == 404
    assert client.delete(url, headers=_h(usuarios, "A")).status_code == 204
    assert client.delete(url, headers=_h(usuarios, "A")).status_code == 204  # idempotente
    assert client.get(f"{R}/{publico.id}/conceitos", headers=_h(usuarios, "A")).json() == []


def test_excluir_relato_apaga_ligacoes_e_libera_conceito(client, usuarios, novo_relato):
    a = usuarios["A"][0]
    c = _criar(client, usuarios)
    rel = novo_relato(a, "publico")
    _ligar(client, usuarios, "A", rel.id, c["id"])
    assert client.delete(f"{R}/{rel.id}", headers=_h(usuarios, "A")).status_code == 204
    assert client.delete(f"{C}/{c['id']}", headers=_h(usuarios, "A")).status_code == 204


# --- privacidade das respostas ----------------------------------------------------------------

def test_nenhuma_resposta_tem_contagem_nem_email(client, usuarios, cenario):
    c, publico, _ = cenario
    h = _h(usuarios, "B")
    respostas = [
        client.get(C, headers=h),
        client.get(f"{C}/{c['id']}", headers=h),
        client.get(f"{C}/{c['id']}/relatos", headers=h),
        client.get(T, params={"termo": "demora"}, headers=h),
        client.get(f"{R}/{publico.id}/conceitos", headers=h),
    ]
    for r in respostas:
        assert r.status_code == 200
        texto = r.text.lower()
        assert "@" not in texto and "email" not in texto
        for chave in ("total", "count", "contagem", "quantidade", "relatos_count", "n_relatos"):
            assert chave not in texto


# --- corrida de termo -------------------------------------------------------------------------

def test_corrida_de_termo_vira_409_sem_detalhes_do_banco(client, usuarios, monkeypatch):
    c = _criar(client, usuarios)
    outro = _criar(client, usuarios, preferido="Login", sinonimos=[])
    # a pre-checagem nao ve o termo (como se o outro pedido ainda nao tivesse commitado): o indice unico decide
    monkeypatch.setattr(service, "_dono_previo", lambda db, termo: None)
    r = client.post(f"{C}/{outro['id']}/termos", json={"termo": "demora"}, headers=_h(usuarios, "A"))
    assert r.status_code == 409
    assert r.json() == {"detail": "Termo já pertence a outro conceito.", "conceito_id": c["id"]}
    r2 = client.post(C, json={"termo_preferido": "Novo", "sinonimos": ["travando"]}, headers=_h(usuarios, "B"))
    assert r2.status_code == 409 and r2.json()["conceito_id"] == c["id"]
    for texto in (r.text, r2.text):
        for proibido in ("IntegrityError", "Duplicate", "uq_termos", "SQL", "pymysql"):
            assert proibido not in texto
    assert client.get(f"{C}?q=Novo", headers=_h(usuarios, "B")).json()["itens"] == []
