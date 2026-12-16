import pytest
from sqlalchemy import event, text

from tests.colecoes.conftest import URL

RELATOS = "/api/v1/relatos"


class Cenario:
    """A (autor) e dono da coletiva X, com B como membro; P e a pessoal de A. C e D de fora."""

    def __init__(self, client, usuarios, db_session):
        self.client, self.db = client, db_session
        self.u = {k: v[0] for k, v in usuarios.items()}
        self.h = {k: v[1] for k, v in usuarios.items()}
        self.x = self.criar_colecao("A", "X", "coletiva")
        self.p = self.criar_colecao("A", "P", "pessoal")
        self.membro(self.x, "A", "B")

    def criar_colecao(self, quem, nome, tipo):
        r = self.client.post(URL, json={"nome": nome, "tipo": tipo}, headers=self.h[quem])
        assert r.status_code == 201
        return r.json()["id"]

    def membro(self, cid, dono, quem):
        r = self.client.post(f"{URL}/{cid}/membros", json={"email": self.u[quem].email}, headers=self.h[dono])
        assert r.status_code == 201

    def relato(self, quem, vis):
        r = self.client.post(
            RELATOS, json={"titulo": vis, "conteudo": "c", "visibilidade": vis}, headers=self.h[quem]
        )
        assert r.status_code == 201
        return r.json()["id"]

    def vincular(self, quem, cid, rid, esperado=204):
        r = self.client.post(f"{URL}/{cid}/relatos", json={"relato_id": rid}, headers=self.h[quem])
        assert r.status_code == esperado
        return r

    def ve(self, quem, rid) -> bool:
        """Visivel pelo detalhe E pela lista geral (a politica e central: os dois concordam)."""
        detalhe = self.client.get(f"{RELATOS}/{rid}", headers=self.h[quem]).status_code == 200
        lista = self.client.get(RELATOS, params={"limite": 100}, headers=self.h[quem]).json()["itens"]
        assert detalhe == (rid in {i["id"] for i in lista})
        return detalhe

    def vistos(self, rid):
        return tuple(self.ve(q, rid) for q in "ABCD")

    def vinculos(self, rid) -> int:
        return self.db.execute(text("SELECT COUNT(*) FROM colecao_relatos WHERE relato_id = :r"), {"r": rid}).scalar_one()


@pytest.fixture
def cen(client, usuarios, db_session):
    return Cenario(client, usuarios, db_session)


# A, B, C, D
def test_col_em_x_adicionado_por_a(cen):
    r = cen.relato("A", "colecao")
    cen.vincular("A", cen.x, r)
    assert cen.vistos(r) == (True, True, False, False)


def test_priv_em_x(cen):
    r = cen.relato("A", "privado")
    cen.vincular("A", cen.x, r)
    assert cen.vistos(r) == (True, False, False, False)


def test_pub_em_x(cen):
    r = cen.relato("A", "publico")
    cen.vincular("A", cen.x, r)
    assert cen.vistos(r) == (True, True, True, True)


def test_col_so_em_p_pessoal(cen):
    r = cen.relato("A", "colecao")
    cen.vincular("A", cen.p, r)
    assert cen.vistos(r) == (True, False, False, False)


def test_col_em_x_depois_a_muda_para_privado(cen):
    r = cen.relato("A", "colecao")
    cen.vincular("A", cen.x, r)
    assert cen.ve("B", r)
    assert cen.client.patch(f"{RELATOS}/{r}", json={"visibilidade": "privado"}, headers=cen.h["A"]).status_code == 200
    assert cen.vistos(r) == (True, False, False, False)


def test_col_em_x_depois_b_e_removido(cen):
    r = cen.relato("A", "colecao")
    cen.vincular("A", cen.x, r)
    assert cen.ve("B", r)
    resp = cen.client.delete(f"{URL}/{cen.x}/membros/{cen.u['B'].id}", headers=cen.h["A"])
    assert resp.status_code == 204
    assert cen.vistos(r) == (True, False, False, False)


def test_col_em_x_depois_x_e_excluida(cen):
    r = cen.relato("A", "colecao")
    cen.vincular("A", cen.x, r)
    assert cen.client.delete(f"{URL}/{cen.x}", headers=cen.h["A"]).status_code == 204
    assert cen.vistos(r) == (True, False, False, False)
    assert cen.vinculos(r) == 0


def test_col_em_x_depois_o_relato_e_excluido(cen):
    r = cen.relato("A", "colecao")
    cen.vincular("A", cen.x, r)
    assert cen.vinculos(r) == 1
    assert cen.client.delete(f"{RELATOS}/{r}", headers=cen.h["A"]).status_code == 204
    assert cen.vinculos(r) == 0
    assert cen.client.get(f"{URL}/{cen.x}", headers=cen.h["A"]).status_code == 200  # a colecao fica


def test_detalhe_e_lista_geral_de_b_incluem_col(cen):
    r = cen.relato("A", "colecao")
    cen.vincular("A", cen.x, r)
    assert cen.client.get(f"{RELATOS}/{r}", headers=cen.h["B"]).json()["id"] == r
    geral = cen.client.get(RELATOS, params={"escopo": "todos"}, headers=cen.h["B"]).json()["itens"]
    assert r in {i["id"] for i in geral}
    meus = cen.client.get(RELATOS, params={"escopo": "meus"}, headers=cen.h["B"]).json()["itens"]
    assert r not in {i["id"] for i in meus}
    filtrado = cen.client.get(RELATOS, params={"visibilidade": "colecao"}, headers=cen.h["B"]).json()["itens"]
    assert r in {i["id"] for i in filtrado}


def test_b_nao_altera_nem_exclui_o_col_de_a(cen):
    r = cen.relato("A", "colecao")
    cen.vincular("A", cen.x, r)
    assert cen.client.patch(f"{RELATOS}/{r}", json={"titulo": "z"}, headers=cen.h["B"]).status_code == 403
    assert cen.client.delete(f"{RELATOS}/{r}", headers=cen.h["B"]).status_code == 403


# --- regra 5 -------------------------------------------------------------------------------------

def test_regra_5_membro_nao_expoe_col_de_outro_a_outra_colecao(cen):
    r = cen.relato("A", "colecao")
    cen.vincular("A", cen.x, r)
    y = cen.criar_colecao("B", "Y", "coletiva")
    cen.membro(y, "B", "C")
    assert cen.ve("B", r)
    resp = cen.vincular("B", y, r, esperado=403)
    assert "colecao" not in resp.text.lower() or "autor" in resp.text.lower()
    assert cen.vistos(r) == (True, True, False, False)
    assert cen.vinculos(r) == 1


# --- defesa em profundidade (insercao direta, sem passar pelo servico) -------------------------------

def test_vinculo_com_adicionado_por_b_nao_expoe_col_a_ninguem(cen):
    r = cen.relato("A", "colecao")
    y = cen.criar_colecao("B", "Y", "coletiva")
    cen.membro(y, "B", "C")
    cen.membro(y, "B", "A")  # A e membro de Y, mas o vinculo foi feito por B
    cen.db.execute(
        text("INSERT INTO colecao_relatos (colecao_id, relato_id, adicionado_por, adicionado_em) VALUES (:c, :r, :p, NOW(6))"),
        {"c": y, "r": r, "p": cen.u["B"].id},
    )
    assert cen.vistos(r) == (True, False, False, False)  # nem B, que adicionou, nem C, membro de Y


def test_autor_removido_de_x_por_insercao_direta_nao_expoe_col(cen):
    r = cen.relato("A", "colecao")
    z = cen.criar_colecao("C", "Z", "coletiva")
    cen.membro(z, "C", "A")
    cen.membro(z, "C", "B")
    cen.vincular("A", z, r)
    assert cen.ve("B", r)
    cen.db.execute(
        text("DELETE FROM colecao_membros WHERE colecao_id = :c AND usuario_id = :u"),
        {"c": z, "u": cen.u["A"].id},
    )
    assert cen.vinculos(r) == 1  # o vinculo ficou: so a condicao do SQL protege
    assert cen.vistos(r) == (True, False, False, False)


def test_vinculo_em_colecao_pessoal_inserido_direto_nao_expoe(cen):
    r = cen.relato("A", "colecao")
    cen.db.execute(
        text("INSERT INTO colecao_membros (colecao_id, usuario_id, papel, adicionado_em) VALUES (:c, :u, 'membro', NOW(6))"),
        {"c": cen.p, "u": cen.u["B"].id},
    )
    cen.db.execute(
        text("INSERT INTO colecao_relatos (colecao_id, relato_id, adicionado_por, adicionado_em) VALUES (:c, :r, :p, NOW(6))"),
        {"c": cen.p, "r": r, "p": cen.u["A"].id},
    )
    assert cen.vistos(r) == (True, False, False, False)


# --- regra 8 ------------------------------------------------------------------------------------------

def test_regra_8_a_sai_de_z_e_os_membros_deixam_de_ver_col(cen):
    z = cen.criar_colecao("C", "Z", "coletiva")
    cen.membro(z, "C", "A")
    cen.membro(z, "C", "B")
    r = cen.relato("A", "colecao")
    cen.vincular("A", z, r)
    assert cen.ve("B", r) and cen.ve("C", r)
    sair = cen.client.delete(f"{URL}/{z}/membros/{cen.u['A'].id}", headers=cen.h["A"])
    assert sair.status_code == 204
    assert cen.vistos(r) == (True, False, False, False)
    assert cen.vinculos(r) == 0


# --- sem duplicacao -----------------------------------------------------------------------------------

def test_sem_duplicacao(cen):
    r = cen.relato("A", "colecao")
    cen.vincular("A", cen.x, r)
    cen.vincular("A", cen.x, r)
    assert cen.vinculos(r) == 1
    total = cen.db.execute(text("SELECT COUNT(*) FROM relatos WHERE titulo = 'colecao'")).scalar_one()
    assert total == 1


# --- lista de X para B --------------------------------------------------------------------------------

def test_lista_de_x_para_b_sem_priv_e_sem_pista_de_itens_ocultos(cen):
    priv, col, pub = cen.relato("A", "privado"), cen.relato("A", "colecao"), cen.relato("A", "publico")
    for r in (priv, col, pub):
        cen.vincular("A", cen.x, r)
    corpo = cen.client.get(f"{URL}/{cen.x}/relatos", headers=cen.h["B"]).json()
    assert {i["id"] for i in corpo["itens"]} == {col, pub}
    assert set(corpo) == {"itens", "proximo_antes_de_id"}  # sem total
    assert corpo["proximo_antes_de_id"] is None
    # com limite 1, o cursor so aparece se houver mais itens VISIVEIS
    um = cen.client.get(f"{URL}/{cen.x}/relatos", params={"limite": 2}, headers=cen.h["B"]).json()
    assert um["proximo_antes_de_id"] is None
    do_a = cen.client.get(f"{URL}/{cen.x}/relatos", headers=cen.h["A"]).json()
    assert {i["id"] for i in do_a["itens"]} == {priv, col, pub}


# --- C e D: 404 identico ------------------------------------------------------------------------------

def test_c_e_d_recebem_404_identico_ao_de_colecao_inexistente_em_todas_as_rotas(cen):
    r = cen.relato("A", "colecao")
    cen.vincular("A", cen.x, r)
    inexistente = 999_999_999
    uid = cen.u["B"].id

    def rotas(cid):
        return [
            ("GET", f"{URL}/{cid}", None),
            ("PATCH", f"{URL}/{cid}", {"nome": "n"}),
            ("DELETE", f"{URL}/{cid}", None),
            ("GET", f"{URL}/{cid}/membros", None),
            ("POST", f"{URL}/{cid}/membros", {"email": cen.u["C"].email}),
            ("DELETE", f"{URL}/{cid}/membros/{uid}", None),
            ("GET", f"{URL}/{cid}/relatos", None),
            ("POST", f"{URL}/{cid}/relatos", {"relato_id": r}),
            ("DELETE", f"{URL}/{cid}/relatos/{r}", None),
        ]

    for quem in ("C", "D"):
        h = cen.h[quem]
        for (metodo, caminho, corpo), (_, falso, _) in zip(rotas(cen.x), rotas(inexistente), strict=True):
            real = cen.client.request(metodo, caminho, json=corpo, headers=h)
            ausente = cen.client.request(metodo, falso, json=corpo, headers=h)
            assert real.status_code == ausente.status_code == 404, (quem, metodo, caminho)
            assert real.json() == ausente.json()
    # nada mudou
    assert cen.client.get(f"{URL}/{cen.x}", headers=cen.h["A"]).json()["nome"] == "X"
    assert len(cen.client.get(f"{URL}/{cen.x}/membros", headers=cen.h["A"]).json()) == 2


# --- teste de consulta ----------------------------------------------------------------------------------

def test_lista_de_x_por_b_nao_traz_do_banco_a_linha_privada(cen):
    priv, col, pub = cen.relato("A", "privado"), cen.relato("A", "colecao"), cen.relato("A", "publico")
    for r in (priv, col, pub):
        cen.vincular("A", cen.x, r)
    capturadas: list[tuple[str, object]] = []

    def _ao_executar(conn, cursor, statement, parameters, context, executemany):
        if "FROM relatos" in statement:
            capturadas.append((statement, parameters))

    bind = cen.db.get_bind()
    event.listen(bind, "before_cursor_execute", _ao_executar)
    try:
        resp = cen.client.get(f"{URL}/{cen.x}/relatos", headers=cen.h["B"])
    finally:
        event.remove(bind, "before_cursor_execute", _ao_executar)
    assert resp.status_code == 200
    assert {i["id"] for i in resp.json()["itens"]} == {col, pub}
    assert len(capturadas) == 1  # uma unica consulta de relatos
    statement, parametros = capturadas[0]
    assert "EXISTS" in statement and "colecao_relatos" in statement and "WHERE" in statement
    ids_do_banco = {linha[0] for linha in cen.db.connection().exec_driver_sql(statement, parametros).all()}
    assert ids_do_banco == {col, pub}
    assert priv not in ids_do_banco


# --- registro ----------------------------------------------------------------------------------------------

def test_create_app_registra_a_condicao_e_sem_registro_col_so_para_o_autor(cen, monkeypatch):
    from knowledge_hub.core import acesso

    assert acesso.condicao_compartilhamento_registrada()
    r = cen.relato("A", "colecao")
    cen.vincular("A", cen.x, r)
    assert cen.ve("B", r)
    monkeypatch.setattr(acesso, "_condicao_compartilhamento", None)
    assert cen.vistos(r) == (True, False, False, False)
