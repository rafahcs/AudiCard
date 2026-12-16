import pytest
from pydantic import ValidationError
from sqlalchemy import select, text

from knowledge_hub.core import acesso
from knowledge_hub.modules.colecoes import service
from knowledge_hub.modules.colecoes.models import ColecaoMembro, ColecaoRelato
from knowledge_hub.modules.colecoes.schemas import ColecaoAlterarIn, ColecaoCriarIn, MembroIn, VinculoIn
from knowledge_hub.modules.identidade import service as identidade
from knowledge_hub.modules.relatos import service as relatos


def _ids_visiveis(db, usuario, **kw):
    linhas, _ = relatos.listar(db, usuario.id, limite=100, **kw)
    return {linha.id for linha in linhas}


# --- regra 1: dono ---------------------------------------------------------------------------------

def test_criar_define_dono_e_o_registra_como_membro(db_session, usuarios):
    a = usuarios["A"][0]
    c = service.criar(db_session, a.id, ColecaoCriarIn(nome="  Minha  ", tipo="pessoal"))
    assert c.dono_id == a.id and c.nome == "Minha" and c.tipo == "pessoal"
    membros = service.listar_membros(db_session, a.id, c.id)
    assert [(m.usuario_id, m.papel) for m in membros] == [(a.id, "dono")]


def test_dono_nao_pode_sair(db_session, usuarios, nova_colecao):
    a = usuarios["A"][0]
    c = nova_colecao(a)
    with pytest.raises(service.DonoNaoSai):
        service.remover_membro(db_session, a.id, c.id, a.id)


def test_dono_nao_e_removido_por_ninguem_e_membro_comum_nao_remove_o_dono(db_session, usuarios, nova_colecao):
    a, b = usuarios["A"][0], usuarios["B"][0]
    c = nova_colecao(a, membros=[b])
    with pytest.raises(service.SemPermissao):
        service.remover_membro(db_session, b.id, c.id, a.id)


def test_nome_repetido_do_mesmo_dono_409_e_em_donos_diferentes_ok(db_session, usuarios, nova_colecao):
    a, b = usuarios["A"][0], usuarios["B"][0]
    nova_colecao(a, "Projeto")
    with pytest.raises(service.NomeRepetido):
        nova_colecao(a, "PROJETO")
    nova_colecao(b, "Projeto")  # outro dono: aceito
    # a sessao continua utilizavel depois do erro
    assert len(service.listar(db_session, a.id)) == 1


def test_alterar_nome_repetido_e_so_dono(db_session, usuarios, nova_colecao):
    a, b = usuarios["A"][0], usuarios["B"][0]
    nova_colecao(a, "Um")
    c2 = nova_colecao(a, "Dois", membros=[b])
    with pytest.raises(service.NomeRepetido):
        service.alterar(db_session, a.id, c2.id, ColecaoAlterarIn(nome="um"))
    assert service.obter(db_session, a.id, c2.id)[0].nome == "Dois"
    with pytest.raises(service.SemPermissao):
        service.alterar(db_session, b.id, c2.id, ColecaoAlterarIn(nome="Novo"))
    alterada = service.alterar(db_session, a.id, c2.id, ColecaoAlterarIn(nome="Novo", descricao="d"))
    assert alterada.nome == "Novo" and alterada.descricao == "d" and alterada.tipo == "coletiva"


def test_schemas_nao_aceitam_tipo_dono_ou_extras():
    for extra in ({"dono_id": 1}, {"adicionado_por": 1}, {"x": 1}):
        with pytest.raises(ValidationError):
            ColecaoCriarIn(nome="n", tipo="pessoal", **extra)
    for extra in ({"tipo": "coletiva"}, {"dono_id": 1}):
        with pytest.raises(ValidationError):
            ColecaoAlterarIn(nome="n", **extra)
    with pytest.raises(ValidationError):
        ColecaoAlterarIn()
    with pytest.raises(ValidationError):
        ColecaoAlterarIn(nome=None)
    with pytest.raises(ValidationError):
        ColecaoCriarIn(nome="   ", tipo="pessoal")
    with pytest.raises(ValidationError):
        ColecaoCriarIn(nome="x" * 121, tipo="pessoal")
    with pytest.raises(ValidationError):
        ColecaoCriarIn(nome="n", tipo="outra")
    with pytest.raises(ValidationError):
        MembroIn(email="a@x.com", papel="dono")
    with pytest.raises(ValidationError):
        VinculoIn(relato_id=1, adicionado_por=2)


# --- regras 2 e 3: membros -------------------------------------------------------------------------

def test_pessoal_nao_aceita_membro(db_session, usuarios, nova_colecao):
    a, b = usuarios["A"][0], usuarios["B"][0]
    c = nova_colecao(a, tipo="pessoal")
    with pytest.raises(service.ColecaoPessoal):
        service.adicionar_membro(db_session, a.id, c.id, b.email)


def test_dono_adiciona_membro_por_email_sem_aceite_e_normaliza(db_session, usuarios, nova_colecao):
    a, b = usuarios["A"][0], usuarios["B"][0]
    c = nova_colecao(a)
    m = service.adicionar_membro(db_session, a.id, c.id, f"  {b.email.upper()} ")
    assert m.usuario_id == b.id and m.papel == "membro"
    assert service.obter(db_session, b.id, c.id)[1] == "membro"
    with pytest.raises(service.JaMembro):
        service.adicionar_membro(db_session, a.id, c.id, b.email)


def test_adicionar_membro_inexistente_inativo_ou_sistema(db_session, usuarios, nova_colecao, criar_usuario_teste):
    a = usuarios["A"][0]
    c = nova_colecao(a)
    with pytest.raises(service.UsuarioNaoEncontrado):
        service.adicionar_membro(db_session, a.id, c.id, "ninguem@example.com")
    inativo, _ = criar_usuario_teste()
    inativo.ativo = False
    sistema, _ = criar_usuario_teste()
    sistema.sistema = True
    db_session.flush()
    for u in (inativo, sistema):
        with pytest.raises(service.UsuarioNaoEncontrado):
            service.adicionar_membro(db_session, a.id, c.id, u.email)


def test_so_o_dono_adiciona_ou_remove_membros_e_nao_membro_recebe_404(db_session, usuarios, nova_colecao):
    a, b, c_, = usuarios["A"][0], usuarios["B"][0], usuarios["C"][0]
    col = nova_colecao(a, membros=[b])
    with pytest.raises(service.SemPermissao):
        service.adicionar_membro(db_session, b.id, col.id, c_.email)
    with pytest.raises(service.ColecaoNaoEncontrada):
        service.adicionar_membro(db_session, c_.id, col.id, c_.email)
    with pytest.raises(service.ColecaoNaoEncontrada):
        service.listar_membros(db_session, c_.id, col.id)
    with pytest.raises(service.ColecaoNaoEncontrada):
        service.remover_membro(db_session, c_.id, col.id, b.id)
    outro = nova_colecao(usuarios["D"][0], "Outra", membros=[usuarios["A"][0]])
    with pytest.raises(service.SemPermissao):
        service.remover_membro(db_session, a.id, outro.id, usuarios["D"][0].id)


def test_membro_sai_e_dono_remove(db_session, usuarios, nova_colecao):
    a, b, c_ = usuarios["A"][0], usuarios["B"][0], usuarios["C"][0]
    col = nova_colecao(a, membros=[b, c_])
    service.remover_membro(db_session, b.id, col.id, b.id)  # sair
    with pytest.raises(service.ColecaoNaoEncontrada):
        service.obter(db_session, b.id, col.id)
    service.remover_membro(db_session, a.id, col.id, c_.id)  # dono remove
    with pytest.raises(service.ColecaoNaoEncontrada):
        service.obter(db_session, c_.id, col.id)
    with pytest.raises(service.UsuarioNaoEncontrado):
        service.remover_membro(db_session, a.id, col.id, c_.id)  # ja nao e membro


def test_listar_so_colecoes_em_que_e_membro_ordenadas_por_nome(db_session, usuarios, nova_colecao):
    a, b = usuarios["A"][0], usuarios["B"][0]
    nova_colecao(a, "Zeta", membros=[b])
    nova_colecao(a, "Alfa", membros=[b])
    nova_colecao(a, "Privada", tipo="pessoal")
    assert [(c.nome, p) for c, p in service.listar(db_session, b.id)] == [("Alfa", "membro"), ("Zeta", "membro")]
    assert [c.nome for c, _ in service.listar(db_session, a.id)] == ["Alfa", "Privada", "Zeta"]


# --- regras 4, 5, 6, 9: relatos na colecao ----------------------------------------------------------

def test_adicionar_relato_nao_visivel_e_404(db_session, usuarios, nova_colecao, novo_relato):
    a, b = usuarios["A"][0], usuarios["B"][0]
    col = nova_colecao(b)
    priv = novo_relato(a, "privado")
    with pytest.raises(service.RelatoNaoEncontrado):
        service.adicionar_relato(db_session, b.id, col.id, priv.id)
    with pytest.raises(service.RelatoNaoEncontrado):
        service.adicionar_relato(db_session, b.id, col.id, 999_999_999)


def test_membro_adiciona_relato_publico_de_outro(db_session, usuarios, nova_colecao, novo_relato):
    a, b = usuarios["A"][0], usuarios["B"][0]
    col = nova_colecao(a, membros=[b])
    pub = novo_relato(a, "publico")
    service.adicionar_relato(db_session, b.id, col.id, pub.id)
    assert pub.id in _ids_visiveis(db_session, b)


def test_regra_5_so_o_autor_amplia_relato_colecao_numa_coletiva(db_session, usuarios, nova_colecao, novo_relato):
    a, b, c_ = usuarios["A"][0], usuarios["B"][0], usuarios["C"][0]
    x = nova_colecao(a, "X", membros=[b])
    col = novo_relato(a, "colecao")
    service.adicionar_relato(db_session, a.id, x.id, col.id)
    y = nova_colecao(b, "Y", membros=[c_])
    with pytest.raises(service.AmpliacaoNegada):
        service.adicionar_relato(db_session, b.id, y.id, col.id)
    assert col.id not in _ids_visiveis(db_session, c_)
    # numa colecao pessoal de B nao ha ampliacao: so B a ve
    p = nova_colecao(b, "P", tipo="pessoal")
    service.adicionar_relato(db_session, b.id, p.id, col.id)
    assert col.id not in _ids_visiveis(db_session, c_)


def test_adicionar_duas_vezes_e_idempotente_sem_duplicar(db_session, usuarios, nova_colecao, novo_relato):
    a = usuarios["A"][0]
    col = nova_colecao(a)
    r = novo_relato(a)
    service.adicionar_relato(db_session, a.id, col.id, r.id)
    service.adicionar_relato(db_session, a.id, col.id, r.id)
    assert db_session.scalar(select(text("COUNT(*)")).select_from(ColecaoRelato)) == 1
    assert db_session.scalar(select(text("COUNT(*)")).select_from(relatos.Relato)) == 1


def test_relato_em_varias_colecoes_sem_duplicar(db_session, usuarios, nova_colecao, novo_relato):
    a = usuarios["A"][0]
    r = novo_relato(a)
    c1, c2 = nova_colecao(a, "C1"), nova_colecao(a, "C2", tipo="pessoal")
    service.adicionar_relato(db_session, a.id, c1.id, r.id)
    service.adicionar_relato(db_session, a.id, c2.id, r.id)
    assert [x.nome for x in service.colecoes_do_relato(db_session, a.id, r.id)] == ["C1", "C2"]
    assert db_session.scalar(select(text("COUNT(*)")).select_from(relatos.Relato)) == 1


def test_remover_relato_dono_ou_quem_adicionou(db_session, usuarios, nova_colecao, novo_relato):
    a, b = usuarios["A"][0], usuarios["B"][0]
    col = nova_colecao(a, membros=[b])
    pub_a, pub_b = novo_relato(a, "publico"), novo_relato(b, "publico")
    service.adicionar_relato(db_session, a.id, col.id, pub_a.id)
    service.adicionar_relato(db_session, b.id, col.id, pub_b.id)
    with pytest.raises(service.SemPermissao):
        service.remover_relato(db_session, b.id, col.id, pub_a.id)  # membro nao remove o de outro
    service.remover_relato(db_session, a.id, col.id, pub_b.id)  # dono remove o de qualquer um
    service.remover_relato(db_session, a.id, col.id, pub_a.id)
    with pytest.raises(service.VinculoNaoEncontrado):
        service.remover_relato(db_session, a.id, col.id, pub_a.id)
    service.adicionar_relato(db_session, b.id, col.id, pub_b.id)
    service.remover_relato(db_session, b.id, col.id, pub_b.id)  # quem adicionou remove


def test_remover_relato_nao_visivel_e_404(db_session, usuarios, nova_colecao, novo_relato):
    a, b = usuarios["A"][0], usuarios["B"][0]
    col = nova_colecao(a, membros=[b])
    priv = novo_relato(a, "privado")
    service.adicionar_relato(db_session, a.id, col.id, priv.id)
    with pytest.raises(service.RelatoNaoEncontrado):
        service.remover_relato(db_session, b.id, col.id, priv.id)


def test_privado_na_colecao_so_o_autor_ve_e_publico_todos(db_session, usuarios, nova_colecao, novo_relato):
    a, b, c_ = usuarios["A"][0], usuarios["B"][0], usuarios["C"][0]
    col = nova_colecao(a, membros=[b])
    priv, pub = novo_relato(a, "privado"), novo_relato(a, "publico")
    for r in (priv, pub):
        service.adicionar_relato(db_session, a.id, col.id, r.id)
    assert priv.id not in _ids_visiveis(db_session, b) and pub.id in _ids_visiveis(db_session, b)
    assert pub.id in _ids_visiveis(db_session, c_) and priv.id not in _ids_visiveis(db_session, c_)


# --- regra 8: saida e remocao -----------------------------------------------------------------------

def test_regra_8_sair_apaga_os_vinculos_que_o_membro_adicionou(db_session, usuarios, nova_colecao, novo_relato):
    a, b, c_ = usuarios["A"][0], usuarios["B"][0], usuarios["C"][0]
    z = nova_colecao(c_, "Z", membros=[a, b])  # A e membro (nao dono) de Z
    col = novo_relato(a, "colecao")
    service.adicionar_relato(db_session, a.id, z.id, col.id)
    assert col.id in _ids_visiveis(db_session, b)
    service.remover_membro(db_session, a.id, z.id, a.id)  # A sai
    assert col.id not in _ids_visiveis(db_session, b)
    assert db_session.scalar(select(ColecaoRelato).where(ColecaoRelato.relato_id == col.id)) is None


def test_regra_8_remocao_pelo_dono_apaga_so_os_vinculos_do_removido(db_session, usuarios, nova_colecao, novo_relato):
    a, b = usuarios["A"][0], usuarios["B"][0]
    col = nova_colecao(a, membros=[b])
    do_a, do_b = novo_relato(a, "publico"), novo_relato(b, "publico")
    service.adicionar_relato(db_session, a.id, col.id, do_a.id)
    service.adicionar_relato(db_session, b.id, col.id, do_b.id)
    service.remover_membro(db_session, a.id, col.id, b.id)
    restantes = {v.relato_id for v in db_session.scalars(select(ColecaoRelato))}
    assert restantes == {do_a.id}


# --- regra 10 e 11 -----------------------------------------------------------------------------------

def test_excluir_colecao_apaga_membros_e_vinculos_nunca_relatos(db_session, usuarios, nova_colecao, novo_relato):
    a, b = usuarios["A"][0], usuarios["B"][0]
    col = nova_colecao(a, membros=[b])
    r = novo_relato(a)
    service.adicionar_relato(db_session, a.id, col.id, r.id)
    with pytest.raises(service.SemPermissao):
        service.excluir(db_session, b.id, col.id)
    service.excluir(db_session, a.id, col.id)
    assert db_session.scalar(select(ColecaoMembro).where(ColecaoMembro.colecao_id == col.id)) is None
    assert db_session.scalar(select(ColecaoRelato).where(ColecaoRelato.colecao_id == col.id)) is None
    assert relatos.obter(db_session, a.id, r.id).id == r.id
    with pytest.raises(service.ColecaoNaoEncontrada):
        service.obter(db_session, a.id, col.id)


def test_excluir_relato_apaga_vinculos(db_session, usuarios, nova_colecao, novo_relato):
    a = usuarios["A"][0]
    col = nova_colecao(a)
    r = novo_relato(a)
    service.adicionar_relato(db_session, a.id, col.id, r.id)
    relatos.excluir(db_session, a.id, r.id)
    db_session.expire_all()
    assert db_session.scalar(select(ColecaoRelato).where(ColecaoRelato.colecao_id == col.id)) is None


def test_lista_da_colecao_so_traz_visiveis_e_nao_membro_recebe_404(db_session, usuarios, nova_colecao, novo_relato):
    a, b, c_ = usuarios["A"][0], usuarios["B"][0], usuarios["C"][0]
    col = nova_colecao(a, membros=[b])
    priv, pc, pub = novo_relato(a, "privado"), novo_relato(a, "colecao"), novo_relato(a, "publico")
    for r in (priv, pc, pub):
        service.adicionar_relato(db_session, a.id, col.id, r.id)
    fora = novo_relato(a, "publico")  # publico, mas fora da colecao
    linhas, proximo = service.listar_relatos(db_session, b.id, col.id)
    assert {x.id for x in linhas} == {pc.id, pub.id} and proximo is None
    assert fora.id not in {x.id for x in linhas}
    linhas, _ = service.listar_relatos(db_session, a.id, col.id)
    assert {x.id for x in linhas} == {priv.id, pc.id, pub.id}
    with pytest.raises(service.ColecaoNaoEncontrada):
        service.listar_relatos(db_session, c_.id, col.id)


def test_colecoes_do_relato_so_as_do_usuario(db_session, usuarios, nova_colecao, novo_relato):
    a, b = usuarios["A"][0], usuarios["B"][0]
    x = nova_colecao(a, "X", membros=[b])
    pessoal = nova_colecao(a, "Pessoal", tipo="pessoal")
    r = novo_relato(a, "colecao")
    service.adicionar_relato(db_session, a.id, x.id, r.id)
    service.adicionar_relato(db_session, a.id, pessoal.id, r.id)
    assert [c.nome for c in service.colecoes_do_relato(db_session, b.id, r.id)] == ["X"]
    assert [c.nome for c in service.colecoes_do_relato(db_session, a.id, r.id)] == ["Pessoal", "X"]
    with pytest.raises(service.RelatoNaoEncontrado):
        service.colecoes_do_relato(db_session, usuarios["C"][0].id, r.id)


# --- restrito_a e id_por_email ------------------------------------------------------------------------

def test_restrito_a_combina_com_visibilidade_por_and(db_session, usuarios, novo_relato):
    a, b = usuarios["A"][0], usuarios["B"][0]
    priv, pub = novo_relato(a, "privado"), novo_relato(a, "publico")
    sub = select(relatos.Relato.id).where(relatos.Relato.id.in_([priv.id, pub.id]))
    linhas, _ = relatos.listar(db_session, b.id, restrito_a=sub)
    assert {x.id for x in linhas} == {pub.id}  # a restricao nao amplia a visibilidade
    linhas, _ = relatos.listar(db_session, a.id, restrito_a=sub)
    assert {x.id for x in linhas} == {priv.id, pub.id}
    vazio = select(relatos.Relato.id).where(relatos.Relato.id == -1)
    assert relatos.listar(db_session, a.id, restrito_a=vazio)[0] == []


def test_id_por_email_normaliza_e_ignora_inativo_e_sistema(db_session, usuarios):
    a = usuarios["A"][0]
    assert identidade.id_por_email(db_session, f" {a.email.upper()} ") == a.id
    assert identidade.id_por_email(db_session, "nao@existe.com") is None
    a.ativo = False
    db_session.flush()
    assert identidade.id_por_email(db_session, a.email) is None
    a.ativo, a.sistema = True, True
    db_session.flush()
    assert identidade.id_por_email(db_session, a.email) is None


# --- registro ------------------------------------------------------------------------------------------

def test_registro_unico_registrar_de_novo_levanta_erro(registro_colecoes):
    assert acesso.condicao_compartilhamento_registrada()
    with pytest.raises(RuntimeError):
        acesso.registrar_condicao_compartilhamento(service.condicao_compartilhado)


def test_sem_registro_a_falha_e_fechada(db_session, usuarios, nova_colecao, novo_relato, monkeypatch):
    a, b = usuarios["A"][0], usuarios["B"][0]
    col = nova_colecao(a, membros=[b])
    r = novo_relato(a, "colecao")
    service.adicionar_relato(db_session, a.id, col.id, r.id)
    assert r.id in _ids_visiveis(db_session, b)
    monkeypatch.setattr(acesso, "_condicao_compartilhamento", None)
    assert not acesso.condicao_compartilhamento_registrada()
    assert r.id not in _ids_visiveis(db_session, b)
    assert r.id in _ids_visiveis(db_session, a)
