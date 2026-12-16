import pytest

from tests.colecoes.conftest import URL

RELATOS = "/api/v1/relatos"


def _criar_colecao(client, headers, nome="Col", tipo="coletiva", **extra):
    return client.post(URL, json={"nome": nome, "tipo": tipo, **extra}, headers=headers)


def _relato(client, headers, visibilidade="publico", titulo="Rel"):
    r = client.post(RELATOS, json={"titulo": titulo, "conteudo": "c", "visibilidade": visibilidade}, headers=headers)
    assert r.status_code == 201
    return r.json()["id"]


def _add_membro(client, headers, cid, email):
    return client.post(f"{URL}/{cid}/membros", json={"email": email}, headers=headers)


def _vincular(client, headers, cid, rid):
    return client.post(f"{URL}/{cid}/relatos", json={"relato_id": rid}, headers=headers)


def test_criar_define_dono_pelo_token_e_devolve_colecao_out(client, usuarios):
    a, ha = usuarios["A"]
    r = _criar_colecao(client, ha, " Estudos ", descricao="d")
    assert r.status_code == 201
    corpo = r.json()
    assert set(corpo) == {"id", "nome", "descricao", "tipo", "dono", "meu_papel", "criado_em", "atualizado_em"}
    assert corpo["nome"] == "Estudos" and corpo["tipo"] == "coletiva" and corpo["meu_papel"] == "dono"
    assert corpo["dono"] == {"id": a.id, "nome": "Ana"}


def test_criar_nome_repetido_409_e_validacao_422(client, usuarios):
    _, ha = usuarios["A"]
    _, hb = usuarios["B"]
    assert _criar_colecao(client, ha, "X").status_code == 201
    assert _criar_colecao(client, ha, "x").status_code == 409
    assert _criar_colecao(client, hb, "X").status_code == 201
    for corpo in ({"nome": "", "tipo": "pessoal"}, {"nome": "n"}, {"nome": "n", "tipo": "outra"}, {"nome": "x" * 121, "tipo": "pessoal"}):
        assert client.post(URL, json=corpo, headers=ha).status_code == 422


@pytest.mark.parametrize("campo", ["dono_id", "adicionado_por", "meu_papel", "id"])
def test_campo_extra_na_criacao_422_sem_eco(client, usuarios, campo):
    _, ha = usuarios["A"]
    r = client.post(URL, json={"nome": "n", "tipo": "pessoal", campo: "SEGREDO-ECO"}, headers=ha)
    assert r.status_code == 422 and "SEGREDO-ECO" not in r.text


def test_patch_parcial_tipo_e_dono_nao_alteraveis_e_corpo_vazio(client, usuarios):
    _, ha = usuarios["A"]
    cid = _criar_colecao(client, ha, "Um", descricao="velha").json()["id"]
    r = client.patch(f"{URL}/{cid}", json={"nome": "Dois"}, headers=ha)
    assert r.status_code == 200 and r.json()["nome"] == "Dois" and r.json()["descricao"] == "velha"
    r = client.patch(f"{URL}/{cid}", json={"descricao": None}, headers=ha)
    assert r.status_code == 200 and r.json()["descricao"] is None
    for corpo in ({}, {"nome": None}, {"tipo": "pessoal"}, {"dono_id": 9}, {"nome": "ok", "adicionado_por": 1}):
        r = client.patch(f"{URL}/{cid}", json=corpo, headers=ha)
        assert r.status_code == 422 and "pessoal" not in r.text.replace("tipo", "")
    assert client.get(f"{URL}/{cid}", headers=ha).json()["tipo"] == "coletiva"


def test_patch_409_nome_e_403_membro(client, usuarios):
    _, ha = usuarios["A"]
    b, hb = usuarios["B"]
    _criar_colecao(client, ha, "Um")
    cid = _criar_colecao(client, ha, "Dois").json()["id"]
    assert _add_membro(client, ha, cid, b.email).status_code == 201
    assert client.patch(f"{URL}/{cid}", json={"nome": "um"}, headers=ha).status_code == 409
    assert client.patch(f"{URL}/{cid}", json={"nome": "Novo"}, headers=hb).status_code == 403
    assert client.get(f"{URL}/{cid}", headers=hb).json()["nome"] == "Dois"


def test_listar_minhas_ordenadas_por_nome_com_papel(client, usuarios):
    _, ha = usuarios["A"]
    b, hb = usuarios["B"]
    z = _criar_colecao(client, ha, "Zeta").json()["id"]
    _criar_colecao(client, ha, "Alfa", "pessoal")
    _add_membro(client, ha, z, b.email)
    r = client.get(URL, headers=ha).json()
    assert [(c["nome"], c["meu_papel"]) for c in r] == [("Alfa", "dono"), ("Zeta", "dono")]
    r = client.get(URL, headers=hb).json()
    assert [(c["nome"], c["meu_papel"], c["dono"]["nome"]) for c in r] == [("Zeta", "membro", "Ana")]


def test_obter_membro_200_nao_membro_e_inexistente_404_identicos(client, usuarios):
    _, ha = usuarios["A"]
    _, hc = usuarios["C"]
    cid = _criar_colecao(client, ha).json()["id"]
    assert client.get(f"{URL}/{cid}", headers=ha).status_code == 200
    real = client.get(f"{URL}/{cid}", headers=hc)
    falso = client.get(f"{URL}/999999999", headers=hc)
    assert real.status_code == falso.status_code == 404 and real.json() == falso.json()


def test_excluir_so_dono_e_mantem_relatos(client, usuarios):
    _, ha = usuarios["A"]
    b, hb = usuarios["B"]
    cid = _criar_colecao(client, ha).json()["id"]
    _add_membro(client, ha, cid, b.email)
    rid = _relato(client, ha)
    _vincular(client, ha, cid, rid)
    assert client.delete(f"{URL}/{cid}", headers=hb).status_code == 403
    assert client.delete(f"{URL}/{cid}", headers=ha).status_code == 204
    assert client.get(f"{URL}/{cid}", headers=ha).status_code == 404
    assert client.get(f"{RELATOS}/{rid}", headers=ha).status_code == 200


def test_membros_adicionar_listar_erros(client, usuarios):
    a, ha = usuarios["A"]
    b, hb = usuarios["B"]
    c, hc = usuarios["C"]
    cid = _criar_colecao(client, ha).json()["id"]
    r = _add_membro(client, ha, cid, f" {b.email.upper()} ")
    assert r.status_code == 201
    assert r.json()["usuario"] == {"id": b.id, "nome": "Beto"} and r.json()["papel"] == "membro"
    assert set(r.json()) == {"usuario", "papel", "adicionado_em"}
    assert _add_membro(client, ha, cid, b.email).status_code == 409
    r = _add_membro(client, ha, cid, "ninguem@example.com")
    assert r.status_code == 404 and r.json() == {"detail": "Usuário não encontrado."}
    assert _add_membro(client, hb, cid, c.email).status_code == 403
    assert _add_membro(client, hc, cid, c.email).status_code == 404
    pessoal = _criar_colecao(client, ha, "P", "pessoal").json()["id"]
    assert _add_membro(client, ha, pessoal, b.email).status_code == 409
    lista = client.get(f"{URL}/{cid}/membros", headers=hb).json()
    assert [(m["usuario"]["nome"], m["papel"]) for m in lista] == [("Ana", "dono"), ("Beto", "membro")]
    assert client.get(f"{URL}/{cid}/membros", headers=hc).status_code == 404


@pytest.mark.parametrize("campo", ["papel", "usuario_id", "x"])
def test_membro_campo_extra_422(client, usuarios, campo):
    b, _ = usuarios["B"]
    _, ha = usuarios["A"]
    cid = _criar_colecao(client, ha).json()["id"]
    r = client.post(f"{URL}/{cid}/membros", json={"email": b.email, campo: "ECO-X"}, headers=ha)
    assert r.status_code == 422 and "ECO-X" not in r.text


def test_remover_membro_sair_dono_remove_e_erros(client, usuarios):
    a, ha = usuarios["A"]
    b, hb = usuarios["B"]
    c, hc = usuarios["C"]
    cid = _criar_colecao(client, ha).json()["id"]
    _add_membro(client, ha, cid, b.email)
    _add_membro(client, ha, cid, c.email)
    assert client.delete(f"{URL}/{cid}/membros/{a.id}", headers=ha).status_code == 409  # dono nao sai
    assert client.delete(f"{URL}/{cid}/membros/{a.id}", headers=hb).status_code == 403  # nem e removido
    assert client.delete(f"{URL}/{cid}/membros/{c.id}", headers=hb).status_code == 403  # membro nao remove outro
    assert client.delete(f"{URL}/{cid}/membros/{b.id}", headers=hb).status_code == 204  # sair
    assert client.get(f"{URL}/{cid}", headers=hb).status_code == 404
    assert client.delete(f"{URL}/{cid}/membros/{c.id}", headers=ha).status_code == 204  # dono remove
    assert client.delete(f"{URL}/{cid}/membros/{c.id}", headers=ha).status_code == 404  # ja nao e membro
    assert client.delete(f"{URL}/{cid}/membros/{b.id}", headers=hc).status_code == 404  # nao membro


def test_vinculos_adicionar_idempotente_listar_remover(client, usuarios):
    a, ha = usuarios["A"]
    b, hb = usuarios["B"]
    cid = _criar_colecao(client, ha).json()["id"]
    _add_membro(client, ha, cid, b.email)
    r1, r2 = _relato(client, ha, "publico", "R1"), _relato(client, ha, "colecao", "R2")
    for rid in (r1, r2):
        assert _vincular(client, ha, cid, rid).status_code == 204
    assert _vincular(client, ha, cid, r1).status_code == 204  # idempotente
    pagina = client.get(f"{URL}/{cid}/relatos", headers=hb).json()
    assert set(pagina) == {"itens", "proximo_antes_de_id"}
    assert [i["id"] for i in pagina["itens"]] == [r2, r1]
    pagina = client.get(f"{URL}/{cid}/relatos", params={"limite": 1}, headers=hb).json()
    assert [i["id"] for i in pagina["itens"]] == [r2] and pagina["proximo_antes_de_id"] == r2
    pagina = client.get(f"{URL}/{cid}/relatos", params={"limite": 1, "antes_de_id": r2}, headers=hb).json()
    assert [i["id"] for i in pagina["itens"]] == [r1] and pagina["proximo_antes_de_id"] is None
    assert client.get(f"{URL}/{cid}/relatos", params={"limite": 0}, headers=hb).status_code == 422
    assert client.delete(f"{URL}/{cid}/relatos/{r1}", headers=hb).status_code == 403  # B nao adicionou
    assert client.delete(f"{URL}/{cid}/relatos/{r1}", headers=ha).status_code == 204
    assert client.delete(f"{URL}/{cid}/relatos/{r1}", headers=ha).status_code == 404  # vinculo inexistente
    assert client.get(f"{RELATOS}/{r1}", headers=ha).status_code == 200  # o relato continua


def test_vincular_relato_invisivel_ou_inexistente_404_e_corpo_invalido(client, usuarios):
    a, ha = usuarios["A"]
    _, hb = usuarios["B"]
    cid = _criar_colecao(client, hb, "DeB").json()["id"]
    priv = _relato(client, ha, "privado")
    assert _vincular(client, hb, cid, priv).status_code == 404
    assert _vincular(client, hb, cid, 999_999_999).status_code == 404
    assert _vincular(client, hb, cid, 0).status_code == 404
    assert _vincular(client, hb, cid, 2**70).status_code == 404
    r = client.post(f"{URL}/{cid}/relatos", json={"relato_id": priv, "adicionado_por": 1}, headers=hb)
    assert r.status_code == 422
    assert client.post(f"{URL}/{cid}/relatos", json={}, headers=hb).status_code == 422


def test_relato_colecoes_so_as_do_usuario_e_404_se_invisivel(client, usuarios):
    a, ha = usuarios["A"]
    b, hb = usuarios["B"]
    _, hc = usuarios["C"]
    x = _criar_colecao(client, ha, "X").json()["id"]
    p = _criar_colecao(client, ha, "P", "pessoal").json()["id"]
    _add_membro(client, ha, x, b.email)
    rid = _relato(client, ha, "colecao")
    _vincular(client, ha, x, rid)
    _vincular(client, ha, p, rid)
    assert client.get(f"{RELATOS}/{rid}/colecoes", headers=ha).json() == [
        {"id": p, "nome": "P"},
        {"id": x, "nome": "X"},
    ]
    assert client.get(f"{RELATOS}/{rid}/colecoes", headers=hb).json() == [{"id": x, "nome": "X"}]
    r = client.get(f"{RELATOS}/{rid}/colecoes", headers=hc)
    assert r.status_code == 404 and r.json() == client.get(f"{RELATOS}/999999999/colecoes", headers=hc).json()


def _rotas(cid, rid=1, uid=1):
    return [
        ("GET", URL, None),
        ("POST", URL, {"nome": "n", "tipo": "pessoal"}),
        ("GET", f"{URL}/{cid}", None),
        ("PATCH", f"{URL}/{cid}", {"nome": "n"}),
        ("DELETE", f"{URL}/{cid}", None),
        ("GET", f"{URL}/{cid}/membros", None),
        ("POST", f"{URL}/{cid}/membros", {"email": "a@x.com"}),
        ("DELETE", f"{URL}/{cid}/membros/{uid}", None),
        ("GET", f"{URL}/{cid}/relatos", None),
        ("POST", f"{URL}/{cid}/relatos", {"relato_id": rid}),
        ("DELETE", f"{URL}/{cid}/relatos/{rid}", None),
        ("GET", f"{RELATOS}/{rid}/colecoes", None),
    ]


def test_sem_token_401_em_todas_as_rotas(client, usuarios):
    _, ha = usuarios["A"]
    cid = _criar_colecao(client, ha).json()["id"]
    for metodo, caminho, corpo in _rotas(cid):
        r = client.request(metodo, caminho, json=corpo)
        assert r.status_code == 401 and r.json() == {"detail": "Não autenticado."}, (metodo, caminho)


def test_ids_invalidos_422(client, usuarios):
    _, ha = usuarios["A"]
    for caminho in (f"{URL}/0", f"{URL}/abc", f"{URL}/{2**70}"):
        assert client.get(caminho, headers=ha).status_code == 422, caminho
    for caminho in (f"{URL}/1/membros/0", f"{URL}/1/relatos/0"):
        assert client.delete(caminho, headers=ha).status_code == 422, caminho


def test_nenhuma_resposta_traz_email_de_outro_usuario(client, usuarios):
    a, ha = usuarios["A"]
    b, hb = usuarios["B"]
    c, hc = usuarios["C"]
    cid = _criar_colecao(client, ha).json()["id"]
    _add_membro(client, ha, cid, b.email)
    _add_membro(client, ha, cid, c.email)
    rid = _relato(client, ha, "colecao")
    _vincular(client, ha, cid, rid)
    emails = [a.email, b.email, c.email]
    for headers in (hb, hc):
        respostas = [
            client.get(URL, headers=headers),
            client.get(f"{URL}/{cid}", headers=headers),
            client.get(f"{URL}/{cid}/membros", headers=headers),
            client.get(f"{URL}/{cid}/relatos", headers=headers),
            client.get(f"{RELATOS}/{rid}/colecoes", headers=headers),
        ]
        for r in respostas:
            assert r.status_code == 200
            assert "email" not in r.text
            for e in emails:
                assert e not in r.text
