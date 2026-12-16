"""Fase 10.4: `GET /api/v1/colecoes-dos-relatos?ids=...` (coleções de vários relatos de uma vez)."""

import pytest
from sqlalchemy import event

from knowledge_hub.modules.colecoes import service
from knowledge_hub.modules.identidade import service as identidade

ROTA = "/api/v1/colecoes-dos-relatos"


@pytest.fixture(autouse=True)
def _registro(registro_colecoes):
    """Visibilidade `colecao` depende da condição registrada."""


@pytest.fixture
def usuarios(db_session, criar_usuario_teste, headers_de):
    resultado = {}
    for chave, nome in (("A", "Ana"), ("B", "Beto"), ("C", "Caio")):
        u, _ = criar_usuario_teste(nome=nome, email=f"{nome.lower()}-{chave}@example.com")
        resultado[chave] = (u, headers_de(u))
    db_session.flush()
    return resultado


@pytest.fixture
def vincular(db_session):
    def _vincular(usuario, colecao, relato):
        service.adicionar_relato(db_session, usuario.id, colecao.id, relato.id)
        db_session.flush()

    return _vincular


def _get(client, headers, ids):
    return client.get(ROTA, params={"ids": ids}, headers=headers)


def _lista(ids):
    return ",".join(str(i) for i in ids)


def test_devolve_so_relatos_com_colecao_ordenado_com_colecoes_por_nome_e_id(
    client, db_session, usuarios, novo_relato, nova_colecao, vincular
):
    a, ha = usuarios["A"]
    r1, r2, r3 = (novo_relato(a, "publico", f"R{i}") for i in range(3))
    zeta = nova_colecao(a, "Zeta", "coletiva")
    alfa = nova_colecao(a, "Alfa", "pessoal")
    for c in (zeta, alfa):
        vincular(a, c, r2)
    vincular(a, zeta, r1)
    db_session.flush()
    r = _get(client, ha, _lista([r3.id, r2.id, r1.id]))
    assert r.status_code == 200
    assert r.json() == [
        {"relato_id": r1.id, "colecoes": [{"id": zeta.id, "nome": "Zeta", "tipo": "coletiva"}]},
        {
            "relato_id": r2.id,
            "colecoes": [
                {"id": alfa.id, "nome": "Alfa", "tipo": "pessoal"},
                {"id": zeta.id, "nome": "Zeta", "tipo": "coletiva"},
            ],
        },
    ]


def test_so_colecoes_de_que_o_usuario_e_membro_e_pessoal_alheia_nunca_aparece(
    client, usuarios, novo_relato, nova_colecao, vincular
):
    a, ha = usuarios["A"]
    _, hb = usuarios["B"]
    r = novo_relato(a, "publico")
    pessoal = nova_colecao(a, "Segredo de A", "pessoal")
    vincular(a, pessoal, r)
    assert _get(client, ha, r.id).json()[0]["colecoes"][0]["nome"] == "Segredo de A"
    resp = _get(client, hb, r.id)
    assert resp.status_code == 200 and resp.json() == []
    assert "Segredo" not in resp.text


def test_colecao_coletiva_da_qual_o_usuario_saiu_deixa_de_aparecer(
    client, db_session, usuarios, novo_relato, nova_colecao, vincular
):
    a, ha = usuarios["A"]
    b, hb = usuarios["B"]
    r = novo_relato(a, "publico")
    c = nova_colecao(a, "Equipe", "coletiva", membros=[b])
    vincular(a, c, r)
    assert _get(client, hb, r.id).json() == [
        {"relato_id": r.id, "colecoes": [{"id": c.id, "nome": "Equipe", "tipo": "coletiva"}]}
    ]
    service.remover_membro(db_session, b.id, c.id, b.id)
    db_session.flush()
    assert _get(client, hb, r.id).json() == []
    assert _get(client, ha, r.id).json()[0]["colecoes"][0]["id"] == c.id


def test_relato_invisivel_inexistente_ou_sem_colecao_e_omitido_e_as_respostas_sao_iguais(
    client, usuarios, novo_relato, nova_colecao, vincular
):
    a, ha = usuarios["A"]
    _, hb = usuarios["B"]
    privado = novo_relato(a, "privado")
    sem_colecao = novo_relato(a, "publico")
    visivel = novo_relato(a, "publico")
    pessoal = nova_colecao(a, "Minha", "pessoal")
    vincular(a, pessoal, privado)
    vincular(a, pessoal, visivel)
    inexistente = 2**62
    coletiva = nova_colecao(a, "Aberta", "coletiva")
    vincular(a, coletiva, visivel)
    # B nao e membro de nada e nao ve o privado: tudo omitido, igual ao id inexistente
    r_invisivel = _get(client, hb, privado.id)
    r_inexistente = _get(client, hb, inexistente)
    assert r_invisivel.status_code == r_inexistente.status_code == 200
    assert r_invisivel.json() == r_inexistente.json() == []
    assert r_invisivel.text == r_inexistente.text
    # para A, so o privado e o visivel (ele e membro das duas colecoes); sem colecao e inexistente somem
    r = _get(client, ha, _lista([privado.id, sem_colecao.id, visivel.id, inexistente]))
    assert [e["relato_id"] for e in r.json()] == [privado.id, visivel.id]


def test_relato_privado_de_outro_nao_vaza_mesmo_em_colecao_coletiva_do_usuario(
    client, db_session, usuarios, novo_relato, nova_colecao, vincular
):
    a, _ = usuarios["A"]
    b, hb = usuarios["B"]
    r = novo_relato(a, "privado")
    c = nova_colecao(a, "Equipe", "coletiva", membros=[b])
    vincular(a, c, r)
    assert _get(client, hb, r.id).json() == []


def test_ids_repetidos_contam_uma_vez_e_100_ids_sao_aceitos(client, usuarios, novo_relato, nova_colecao, vincular):
    a, ha = usuarios["A"]
    r = novo_relato(a, "publico")
    vincular(a, nova_colecao(a, "Col", "pessoal"), r)
    resp = _get(client, ha, _lista([r.id] * 150))
    assert resp.status_code == 200 and len(resp.json()) == 1
    assert _get(client, ha, _lista(range(1, 101))).status_code == 200
    assert _get(client, ha, _lista([*range(1, 101), 1])).status_code == 200  # repetido nao conta


@pytest.mark.parametrize(
    "ids",
    [
        "",
        ",",
        "1,,2",
        "1,2,",
        "0",
        "-1",
        "-5,3",
        "abc",
        "1,SEGREDO-ECO",
        "1.5",
        " 1",
        "1 ",
        "+1",
        "1e3",
        "٣",
        "99999999999999999999",
        str(2**63),
        ",".join(str(i) for i in range(1, 102)),
    ],
)
def test_ids_invalidos_422_sem_eco(client, usuarios, ids):
    _, ha = usuarios["A"]
    resp = _get(client, ha, ids)
    assert resp.status_code == 422
    assert resp.json()["detail"] == "Requisição inválida." and "SEGREDO-ECO" not in resp.text


def test_ids_ausente_422(client, usuarios):
    _, ha = usuarios["A"]
    assert client.get(ROTA, headers=ha).status_code == 422


def test_422_nao_ecoa_o_valor(client, usuarios):
    _, ha = usuarios["A"]
    resp = _get(client, ha, "1,SEGREDO-ECO,3")
    assert resp.status_code == 422 and "SEGREDO" not in resp.text


def test_sem_autenticacao_401(client):
    assert client.get(ROTA, params={"ids": "1"}).status_code == 401
    assert client.get(ROTA, params={"ids": "1"}, headers={"Authorization": "Bearer lixo"}).status_code == 401
    assert client.get(ROTA, params={"ids": "SEGREDO-ECO"}).status_code == 401  # a autenticacao vem antes dos ids


def test_token_de_api_funciona(client, db_session, auth_settings, usuarios, novo_relato, nova_colecao, vincular):
    a, _ = usuarios["A"]
    r = novo_relato(a, "publico")
    c = nova_colecao(a, "Col", "pessoal")
    vincular(a, c, r)
    _, token = identidade.criar_token_api(db_session, auth_settings, usuario_id=a.id, nome="t")
    db_session.flush()
    resp = _get(client, {"Authorization": f"Bearer {token}"}, r.id)
    assert resp.status_code == 200
    assert resp.json() == [{"relato_id": r.id, "colecoes": [{"id": c.id, "nome": "Col", "tipo": "pessoal"}]}]


def test_uma_unica_consulta_de_leitura_e_sem_embedding_nem_conteudo(
    client, db_session, usuarios, novo_relato, nova_colecao, vincular
):
    a, ha = usuarios["A"]
    b, hb = usuarios["B"]
    relatos = [novo_relato(a, "colecao", f"R{i}") for i in range(5)]
    c1 = nova_colecao(a, "Um", "coletiva", membros=[b])
    c2 = nova_colecao(a, "Dois", "pessoal")
    for rel in relatos:
        vincular(a, c1, rel)
        vincular(a, c2, rel)
    capturadas: list[str] = []

    def _ao_executar(conn, cursor, statement, parameters, context, executemany):
        capturadas.append(statement)

    bind = db_session.get_bind()
    event.listen(bind, "before_cursor_execute", _ao_executar)
    try:
        resp = _get(client, hb, _lista(r.id for r in relatos))
    finally:
        event.remove(bind, "before_cursor_execute", _ao_executar)
    assert resp.status_code == 200 and len(resp.json()) == 5
    assert all([c["id"] for c in e["colecoes"]] == [c1.id] for e in resp.json())  # B so e membro de "Um"
    leituras = [s for s in capturadas if "colecao_relatos" in s]
    assert len(leituras) == 1  # uma consulta para todos os ids
    consulta = leituras[0]
    assert consulta.lstrip().upper().startswith("SELECT")
    assert "relato_embeddings" not in consulta and "embedding" not in consulta.lower()
    assert not any("relato_embeddings" in s for s in capturadas)
    assert "conteudo" not in consulta.lower() and "titulo" not in consulta.lower()
    # a visibilidade e filtrada dentro do proprio SQL (subconsulta de relatos visiveis)
    assert "FROM relatos" in consulta and "autor_id" in consulta and "EXISTS" in consulta
    # nenhuma outra instrucao toca relatos ou embeddings (so a autenticacao em usuarios)
    assert not [s for s in capturadas if s is not consulta and ("FROM relatos" in s or "relato_embeddings" in s)]


def test_o_filtro_de_visibilidade_esta_no_sql_e_nao_so_na_resposta(
    client, db_session, usuarios, novo_relato, nova_colecao, vincular
):
    """A consulta capturada, executada direto no banco, ja nao devolve a linha do relato privado de A."""
    a, _ = usuarios["A"]
    b, hb = usuarios["B"]
    privado = novo_relato(a, "privado")
    publico = novo_relato(a, "publico")
    c = nova_colecao(a, "Equipe", "coletiva", membros=[b])
    vincular(a, c, privado)
    vincular(a, c, publico)
    capturadas: list[tuple[str, object]] = []

    def _ao_executar(conn, cursor, statement, parameters, context, executemany):
        if "colecao_relatos" in statement:
            capturadas.append((statement, parameters))

    bind = db_session.get_bind()
    event.listen(bind, "before_cursor_execute", _ao_executar)
    try:
        resp = _get(client, hb, _lista([privado.id, publico.id]))
    finally:
        event.remove(bind, "before_cursor_execute", _ao_executar)
    assert [e["relato_id"] for e in resp.json()] == [publico.id]
    (statement, parametros), = capturadas
    do_banco = {linha[0] for linha in db_session.connection().exec_driver_sql(statement, parametros).all()}
    assert do_banco == {publico.id}
