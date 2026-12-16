import pytest
from sqlalchemy import event, text

URL = "/api/v1/relatos"

# (visibilidade do relato de A, quem, lista, detalhe, alterar, excluir)
MATRIZ = [
    ("privado", "A", True, 200, 200, 204),
    ("privado", "B", False, 404, 404, 404),
    ("privado", "D", False, 404, 404, 404),
    ("colecao", "A", True, 200, 200, 204),
    ("colecao", "B", False, 404, 404, 404),
    ("colecao", "D", False, 404, 404, 404),
    ("publico", "A", True, 200, 200, 204),
    ("publico", "B", True, 200, 403, 403),
    ("publico", "D", True, 200, 403, 403),
]


def _criar(client, headers, visibilidade, titulo="Relato de A"):
    r = client.post(URL, json={"titulo": titulo, "conteudo": "c", "visibilidade": visibilidade}, headers=headers)
    assert r.status_code == 201
    return r.json()["id"]


def _ids_lista(client, headers, **params):
    itens = client.get(URL, params={"limite": 100, **params}, headers=headers).json()["itens"]
    return {i["id"] for i in itens}


@pytest.mark.parametrize(("vis", "quem", "lista", "detalhe", "alterar", "excluir"), MATRIZ)
def test_matriz(client, usuarios, vis, quem, lista, detalhe, alterar, excluir):
    _, ha = usuarios["A"]
    _, h = usuarios[quem]
    rid = _criar(client, ha, vis)
    assert (rid in _ids_lista(client, h)) is lista
    assert client.get(f"{URL}/{rid}", headers=h).status_code == detalhe
    assert client.patch(f"{URL}/{rid}", json={"titulo": "Alterado"}, headers=h).status_code == alterar
    # a alteracao negada nao muda nada; a permitida muda
    esperado = "Alterado" if alterar == 200 else "Relato de A"
    assert client.get(f"{URL}/{rid}", headers=ha).json()["titulo"] == esperado
    assert client.delete(f"{URL}/{rid}", headers=h).status_code == excluir
    existe = client.get(f"{URL}/{rid}", headers=ha).status_code == 200
    assert existe is (excluir != 204)


@pytest.mark.parametrize("vis", ["privado", "colecao", "publico"])
def test_sem_token_401(client, usuarios, vis):
    _, ha = usuarios["A"]
    rid = _criar(client, ha, vis)
    for metodo, caminho, corpo in (
        ("GET", URL, None),
        ("POST", URL, {"titulo": "t", "conteudo": "c"}),
        ("GET", f"{URL}/{rid}", None),
        ("PATCH", f"{URL}/{rid}", {"titulo": "x"}),
        ("DELETE", f"{URL}/{rid}", None),
    ):
        r = client.request(metodo, caminho, json=corpo)
        assert r.status_code == 401 and r.json() == {"detail": "Não autenticado."}


def test_filtro_privado_de_b_nao_devolve_relatos_de_a(client, usuarios):
    _, ha = usuarios["A"]
    _, hb = usuarios["B"]
    _criar(client, ha, "privado")
    _criar(client, ha, "colecao")
    pub = _criar(client, ha, "publico")
    assert _ids_lista(client, hb, visibilidade="privado") == set()
    assert _ids_lista(client, hb, visibilidade="colecao") == set()
    assert _ids_lista(client, hb, visibilidade="publico") == {pub}


def test_escopo_meus_nunca_traz_relato_de_outro(client, usuarios):
    a, ha = usuarios["A"]
    _, hb = usuarios["B"]
    _criar(client, ha, "publico")
    mine_b = _criar(client, hb, "publico")
    r = client.get(URL, params={"escopo": "meus"}, headers=hb).json()["itens"]
    assert {i["id"] for i in r} == {mine_b}
    assert all(i["autor"]["id"] != a.id for i in r)


def test_publico_para_privado_some_da_lista_de_b(client, usuarios):
    _, ha = usuarios["A"]
    _, hb = usuarios["B"]
    rid = _criar(client, ha, "publico")
    assert rid in _ids_lista(client, hb)
    assert client.patch(f"{URL}/{rid}", json={"visibilidade": "privado"}, headers=ha).status_code == 200
    assert rid not in _ids_lista(client, hb)
    assert client.get(f"{URL}/{rid}", headers=hb).status_code == 404


def test_filtro_esta_no_sql_e_nenhuma_linha_de_a_sai_do_banco(client, usuarios, db_session):
    """Captura o SQL da listagem de B e o reexecuta: nenhuma linha privada de A volta do banco."""
    a, ha = usuarios["A"]
    b, hb = usuarios["B"]
    privados = {_criar(client, ha, "privado", f"p{i}") for i in range(3)} | {_criar(client, ha, "colecao")}
    publico = _criar(client, ha, "publico")
    proprio = _criar(client, hb, "privado")

    capturadas: list[tuple[str, object]] = []

    def _ao_executar(conn, cursor, statement, parameters, context, executemany):
        if "FROM relatos" in statement:
            capturadas.append((statement, parameters))

    conexao = db_session.get_bind()
    event.listen(conexao, "before_cursor_execute", _ao_executar)
    try:
        r = client.get(URL, headers=hb)
    finally:
        event.remove(conexao, "before_cursor_execute", _ao_executar)

    assert r.status_code == 200
    assert {i["id"] for i in r.json()["itens"]} == {publico, proprio}
    listagens = [c for c in capturadas if c[0].lstrip().upper().startswith("SELECT")]
    assert len(listagens) == 1  # uma unica consulta de relatos, com a condicao embutida
    statement, parametros = listagens[0]
    assert "autor_id" in statement and "visibilidade" in statement and "WHERE" in statement
    # reexecuta exatamente a consulta capturada: o proprio banco nao devolve linha de A que B nao veja
    linhas = db_session.connection().exec_driver_sql(statement, parametros).all()
    ids_do_banco = {linha[0] for linha in linhas}
    assert ids_do_banco == {publico, proprio}
    assert not (ids_do_banco & privados)
    # contraprova: sem a condicao, o banco teria 3+ linhas privadas de A
    total = db_session.execute(text("SELECT COUNT(*) FROM relatos WHERE autor_id = :a"), {"a": a.id}).scalar_one()
    assert total >= 5
