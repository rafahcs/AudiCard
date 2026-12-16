import secrets

import pytest

from knowledge_hub.core.security import criar_jwt

URL = "/api/v1/relatos"
PROIBIDOS = ("Traceback", "sqlalchemy", "pymysql", "mysql+pymysql://", "senha_hash", "argon2")
CAMPOS_RELATO = {
    "id", "autor", "titulo", "conteudo", "visibilidade", "fonte", "ocorrido_em",
    "metadados", "criado_em", "atualizado_em", "pode_alterar",
}


def _corpo(**kw):
    return {"titulo": "Meu relato", "conteudo": "Texto do relato."} | kw


def test_criar_define_autor_fonte_e_privado_por_padrao(client, usuarios):
    a, ha = usuarios["A"]
    r = client.post(URL, json=_corpo(), headers=ha)
    assert r.status_code == 201
    c = r.json()
    assert set(c) == CAMPOS_RELATO
    assert c["autor"] == {"id": a.id, "nome": "Ana"}
    assert c["fonte"] == "manual" and c["visibilidade"] == "privado" and c["pode_alterar"] is True
    assert c["metadados"] is None and c["ocorrido_em"] is None


def test_criar_com_todos_os_campos(client, usuarios):
    _, ha = usuarios["A"]
    corpo = _corpo(visibilidade="publico", ocorrido_em="2026-03-01T10:00:00-03:00", metadados={"origem": "x", "n": 2})
    c = client.post(URL, json=corpo, headers=ha).json()
    assert c["metadados"] == {"origem": "x", "n": 2}
    assert c["ocorrido_em"].startswith("2026-03-01T13:00:00")


@pytest.mark.parametrize(
    "extra", [{"autor_id": 1}, {"fonte": "migracao"}, {"criado_em": "2026-01-01T00:00:00Z"}, {"desconhecido": 1}]
)
@pytest.mark.parametrize("metodo", ["post", "patch"])
def test_campos_proibidos_422_sem_eco(client, usuarios, extra, metodo):
    _, ha = usuarios["A"]
    segredo = f"valor-{secrets.token_hex(6)}"
    extra = {k: (segredo if isinstance(v, str) else v) for k, v in extra.items()}
    if metodo == "post":
        r = client.post(URL, json=_corpo(**extra), headers=ha)
    else:
        rid = client.post(URL, json=_corpo(), headers=ha).json()["id"]
        r = client.patch(f"{URL}/{rid}", json={"titulo": "x", **extra}, headers=ha)
    assert r.status_code == 422
    assert "campos" in r.json() and "input" not in r.text and segredo not in r.text


@pytest.mark.parametrize(
    "mudanca",
    [
        {"titulo": ""},
        {"titulo": "x" * 201},
        {"conteudo": ""},
        {"visibilidade": "outro"},
        {"ocorrido_em": "2026-03-01T10:00:00"},
        {"metadados": {"a-b": 1}},
        {"metadados": {"k": [1, 2]}},
    ],
)
def test_criar_validacoes_422(client, usuarios, mudanca):
    _, ha = usuarios["A"]
    assert client.post(URL, json=_corpo(**mudanca), headers=ha).status_code == 422


def test_corpo_ausente_ou_invalido_422(client, usuarios):
    _, ha = usuarios["A"]
    assert client.post(URL, headers=ha).status_code == 422
    assert client.post(URL, content="nao json", headers={**ha, "Content-Type": "application/json"}).status_code == 422


def test_alterar_parcial_limpar_e_corpo_vazio(client, usuarios):
    _, ha = usuarios["A"]
    rid = client.post(
        URL, json=_corpo(ocorrido_em="2026-03-01T10:00:00Z", metadados={"k": 1}), headers=ha
    ).json()["id"]
    r = client.patch(f"{URL}/{rid}", json={"titulo": "Novo"}, headers=ha)
    assert r.status_code == 200
    c = r.json()
    assert c["titulo"] == "Novo" and c["conteudo"] == "Texto do relato." and c["metadados"] == {"k": 1}
    assert c["atualizado_em"] >= c["criado_em"]
    c = client.patch(f"{URL}/{rid}", json={"ocorrido_em": None, "metadados": None}, headers=ha).json()
    assert c["ocorrido_em"] is None and c["metadados"] is None
    for corpo in ({}, {"titulo": None}, {"visibilidade": None}):
        assert client.patch(f"{URL}/{rid}", json=corpo, headers=ha).status_code == 422


def test_excluir_204_e_depois_404(client, usuarios):
    _, ha = usuarios["A"]
    rid = client.post(URL, json=_corpo(), headers=ha).json()["id"]
    r = client.delete(f"{URL}/{rid}", headers=ha)
    assert r.status_code == 204 and r.content == b""
    assert client.get(f"{URL}/{rid}", headers=ha).status_code == 404


def test_listar_paginacao_e_filtros(client, usuarios):
    _, ha = usuarios["A"]
    ids = [
        client.post(URL, json=_corpo(titulo=f"r{i}", visibilidade="publico" if i % 2 else "privado"), headers=ha).json()["id"]
        for i in range(7)
    ]
    r = client.get(URL, params={"escopo": "meus", "limite": 3}, headers=ha).json()
    assert [i["id"] for i in r["itens"]] == sorted(ids, reverse=True)[:3]
    assert r["proximo_antes_de_id"] == r["itens"][-1]["id"]
    r2 = client.get(URL, params={"escopo": "meus", "limite": 3, "antes_de_id": r["proximo_antes_de_id"]}, headers=ha).json()
    assert [i["id"] for i in r2["itens"]] == sorted(ids, reverse=True)[3:6]
    r3 = client.get(URL, params={"escopo": "meus", "limite": 3, "antes_de_id": r2["proximo_antes_de_id"]}, headers=ha).json()
    assert len(r3["itens"]) == 1 and r3["proximo_antes_de_id"] is None
    so_pub = client.get(URL, params={"escopo": "meus", "visibilidade": "publico"}, headers=ha).json()["itens"]
    assert len(so_pub) == 3 and all(i["visibilidade"] == "publico" for i in so_pub)
    item = r["itens"][0]
    assert set(item) == {"id", "autor", "titulo", "trecho", "visibilidade", "criado_em", "atualizado_em"}


def test_trecho_ate_280_caracteres(client, usuarios):
    _, ha = usuarios["A"]
    client.post(URL, json=_corpo(conteudo="x" * 1000), headers=ha)
    item = client.get(URL, headers=ha).json()["itens"][0]
    assert len(item["trecho"]) == 280


@pytest.mark.parametrize(
    "params",
    [{"limite": 0}, {"limite": 101}, {"escopo": "outro"}, {"visibilidade": "x"}, {"antes_de_id": 0}, {"antes_de_id": "a"}],
)
def test_listar_parametros_invalidos_422(client, usuarios, params):
    _, ha = usuarios["A"]
    assert client.get(URL, params=params, headers=ha).status_code == 422


@pytest.mark.parametrize("rid", ["0", "abc", "-1", str(2**70)])
def test_id_invalido_422(client, usuarios, rid):
    _, ha = usuarios["A"]
    assert client.get(f"{URL}/{rid}", headers=ha).status_code == 422


def test_resposta_nao_traz_email(client, usuarios):
    a, ha = usuarios["A"]
    b, hb = usuarios["B"]
    rid = client.post(URL, json=_corpo(visibilidade="publico"), headers=ha).json()["id"]
    respostas = [
        client.get(URL, headers=hb),
        client.get(f"{URL}/{rid}", headers=hb),
        client.get(URL, headers=ha),
        client.get(f"{URL}/{rid}", headers=ha),
    ]
    for r in respostas:
        assert r.status_code == 200
        assert a.email not in r.text and b.email not in r.text and "@" not in r.text
    assert "email" not in respostas[1].json()["autor"]


def test_pode_alterar_conforme_o_usuario(client, usuarios):
    _, ha = usuarios["A"]
    _, hb = usuarios["B"]
    rid = client.post(URL, json=_corpo(visibilidade="publico"), headers=ha).json()["id"]
    assert client.get(f"{URL}/{rid}", headers=ha).json()["pode_alterar"] is True
    assert client.get(f"{URL}/{rid}", headers=hb).json()["pode_alterar"] is False


def test_404_inexistente_e_privado_alheio_identicos(client, usuarios):
    _, ha = usuarios["A"]
    _, hb = usuarios["B"]
    rid = client.post(URL, json=_corpo(), headers=ha).json()["id"]
    for metodo, corpo in (("get", None), ("patch", {"titulo": "x"}), ("delete", None)):
        existente = client.request(metodo.upper(), f"{URL}/{rid}", json=corpo, headers=hb)
        inexistente = client.request(metodo.upper(), f"{URL}/999999999", json=corpo, headers=hb)
        assert existente.status_code == inexistente.status_code == 404
        assert existente.text == inexistente.text


def test_403_corpo_fixo(client, usuarios):
    _, ha = usuarios["A"]
    _, hb = usuarios["B"]
    rid = client.post(URL, json=_corpo(visibilidade="publico"), headers=ha).json()["id"]
    for r in (client.patch(f"{URL}/{rid}", json={"titulo": "x"}, headers=hb), client.delete(f"{URL}/{rid}", headers=hb)):
        assert r.status_code == 403 and r.json() == {"detail": "Acesso negado."}


def test_erros_nao_vazam(client, usuarios):
    _, ha = usuarios["A"]
    respostas = [
        client.get(f"{URL}/999999999", headers=ha),
        client.post(URL, json={"autor_id": 1}, headers=ha),
        client.get(URL),
        client.get(URL, headers={"Authorization": "Bearer lixo"}),
    ]
    for r in respostas:
        for p in PROIBIDOS:
            assert p not in r.text


def test_token_de_usuario_desativado_ou_versao_antiga_401(client, db_session, usuarios, auth_settings):
    a, ha = usuarios["A"]
    a.versao_token += 1
    db_session.flush()
    assert client.get(URL, headers=ha).status_code == 401
    token, _ = criar_jwt(a.id, a.versao_token, auth_settings)
    a.ativo = False
    db_session.flush()
    assert client.get(URL, headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_openapi_nao_expoe_autor_na_entrada(client):
    esquema = client.get("/openapi.json").json()["components"]["schemas"]
    for nome in ("RelatoCriarIn", "RelatoAlterarIn"):
        props = esquema[nome]["properties"]
        assert not ({"autor_id", "fonte", "criado_em", "atualizado_em"} & set(props))
        assert esquema[nome]["additionalProperties"] is False
