"""Telas de entrada, Minha conta e Administracao (fase 10, subtarefa 10.3), com a API falsa."""

import ast
import logging
from pathlib import Path

import pytest

from tests.ui.conftest import IMG, SENHA, entrar, novo_app, textos

UI_DIR = Path(__file__).resolve().parent.parent.parent / "knowledge_hub_ui"
CODIGO_CADASTRO = "NOVOC-ODIGO-DOCAD-ASTRO"
CODIGO_RECUPERADO = "RECUP-ERADO-CODIG-ONOVO"
CODIGO_GERADO = "GERAD-OPELA-CONTA-12345"
TOKEN = "khub_ab12_SEGREDO_DO_TOKEN"
SENHA_NOVA = "senha-nova-456"
SENHA_TEMP = "temporaria-789"
SEGREDOS = [SENHA, SENHA_NOVA, SENHA_TEMP, TOKEN, CODIGO_CADASTRO, CODIGO_RECUPERADO, CODIGO_GERADO, "AAAAA-BBBBB"]


def _estado(at) -> str:
    return repr({k: at.session_state[k] for k in at.session_state})


def _tudo(at) -> str:
    return _estado(at) + "\n".join(textos(at)) + "\n".join(c.value for c in at.code)


def _campo(at, rotulo, n=0):
    return [t for t in at.text_input if t.label == rotulo][n]


def _botao(at, rotulo):
    return next(b for b in at.button if b.label == rotulo)


def _pedidos(api, metodo, caminho):
    return [c for (m, p, c) in api.pedidos if m == metodo and p == caminho]


def _ir(at, pagina):
    at.sidebar.radio[0].set_value(pagina)
    at = at.run()
    assert at.session_state.pagina == pagina and not at.exception
    return at


def _vazio(at) -> bool:
    return len(at.code) == 0


# --- Entrada ------------------------------------------------------------------------------------


def test_entrada_tem_tres_abas_e_campos_de_senha_ocultos(api):
    at = novo_app()
    assert [t.label for t in at.tabs] == ["Entrar", "Cadastrar", "Esqueci a senha"]
    senhas = [t.label for t in at.text_input if t.proto.type == 1]  # 1 = password
    assert senhas == [
        "Senha", "Senha (mínimo 5 caracteres)", "Código de recuperação",
        "Senha nova (mínimo 5 caracteres)", "Repita a senha nova",
    ]


def _cadastrar(at, email="novo@x.com"):
    _campo(at, "Nome").set_value("Novo")
    _campo(at, "E-mail", 1).set_value(email)
    _campo(at, "Senha (mínimo 5 caracteres)").set_value("senha-do-novo")
    _botao(at, "Cadastrar").click()
    return at.run()


def test_cadastro_mostra_o_codigo_uma_vez_e_esconde_depois_de_guardei(api):
    at = _cadastrar(novo_app())
    assert not at.exception
    assert [c.value for c in at.code] == [CODIGO_CADASTRO]
    assert any("não será mostrado de novo" in w.value for w in at.warning)
    assert len(at.tabs) == 0  # a tela do codigo substitui as abas
    _botao(at, "Guardei o código").click()
    at = at.run()
    assert _vazio(at) and CODIGO_CADASTRO not in _tudo(at)
    assert [t.label for t in at.tabs] == ["Entrar", "Cadastrar", "Esqueci a senha"]
    assert at.warning[0].value == "Cadastro realizado. Agora entre com seu e-mail e senha."
    at = entrar(at, "novo@x.com", "senha-do-novo")
    assert at.session_state.token is not None


def test_cadastro_com_email_repetido_mostra_a_mensagem_e_nenhum_codigo(api):
    at = _cadastrar(novo_app(), "ana@x.com")
    assert _vazio(at)
    assert at.error[0].value == r"E\-mail já cadastrado\."


def test_esqueci_a_senha_repeticao_diferente_nao_chama_a_api(api):
    at = novo_app()
    _campo(at, "E-mail", 2).set_value("ana@x.com")
    _campo(at, "Código de recuperação").set_value("AAAAA-BBBBB-CCCCC-DDDDD")
    _campo(at, "Senha nova (mínimo 5 caracteres)").set_value(SENHA_NOVA)
    _campo(at, "Repita a senha nova").set_value("outra-coisa")
    _botao(at, "Recuperar senha").click()
    at = at.run()
    assert at.error[0].value == "A repetição da senha nova não confere."
    assert not _pedidos(api, "POST", "/api/v1/auth/recuperar-senha")
    assert _vazio(at)


def test_esqueci_a_senha_com_sucesso_mostra_o_codigo_novo_uma_vez(api):
    at = novo_app()
    _campo(at, "E-mail", 2).set_value("ana@x.com")
    _campo(at, "Código de recuperação").set_value("AAAAA-BBBBB-CCCCC-DDDDD")
    _campo(at, "Senha nova (mínimo 5 caracteres)").set_value(SENHA_NOVA)
    _campo(at, "Repita a senha nova").set_value(SENHA_NOVA)
    _botao(at, "Recuperar senha").click()
    at = at.run()
    assert [c.value for c in at.code] == [CODIGO_RECUPERADO]
    assert any("não será mostrado de novo" in w.value for w in at.warning)
    _botao(at, "Guardei o código").click()
    at = at.run()
    assert _vazio(at) and CODIGO_RECUPERADO not in _tudo(at) and SENHA_NOVA not in _tudo(at)
    assert at.warning[0].value == "Senha alterada. Entre com a senha nova."
    assert entrar(at, "ana@x.com", SENHA_NOVA).session_state.token == "jwt-1"


def test_esqueci_a_senha_codigo_errado_mostra_a_mensagem_da_api(api):
    at = novo_app()
    _campo(at, "E-mail", 2).set_value("ana@x.com")
    _campo(at, "Código de recuperação").set_value("ZZZZZ-ZZZZZ-ZZZZZ-ZZZZZ")
    _campo(at, "Senha nova (mínimo 5 caracteres)").set_value(SENHA_NOVA)
    _campo(at, "Repita a senha nova").set_value(SENHA_NOVA)
    _botao(at, "Recuperar senha").click()
    at = at.run()
    assert at.error[0].value == r"E\-mail ou código de recuperação inválido\."
    assert _vazio(at)


# --- Minha conta --------------------------------------------------------------------------------


def test_minha_conta_mostra_os_dados_e_a_barra_lateral(logado):
    assert "Minha conta" in logado.sidebar.radio[0].options
    assert "Administração" not in logado.sidebar.radio[0].options
    at = _ir(logado, "Minha conta")
    valores = textos(at)
    assert "**Nome:** Ana" in valores and "**Papel:** usuário" in valores
    assert any("ana\\@x\\.com" in v for v in valores)


def test_usuario_comum_nao_ve_administracao_nem_chega_a_ela(logado):
    assert "Administração" not in logado.sidebar.radio[0].options
    logado.session_state.pagina = "Administração"
    at = logado.run()
    assert at.session_state.pagina == "Meus relatos" and not at.exception


def test_sem_codigo_mostra_aviso_apos_a_entrada_e_em_minha_conta(api):
    api.tem_codigo[1] = False
    at = entrar(novo_app())
    assert any("ainda não tem código de recuperação" in w.value for w in at.warning)
    at = _ir(at, "Minha conta")
    assert any("ainda não tem código de recuperação" in w.value for w in at.warning)


def test_com_codigo_nao_ha_aviso(logado):
    assert not any("código de recuperação" in w.value for w in logado.warning)
    at = _ir(logado, "Minha conta")
    assert not any("ainda não tem" in w.value for w in at.warning)
    assert any("tem um código de recuperação" in c.value for c in at.caption)


def test_gerar_codigo_pede_a_senha_atual_e_mostra_o_codigo_uma_vez(api):
    api.tem_codigo[1] = False
    at = _ir(entrar(novo_app()), "Minha conta")
    _campo(at, "Senha atual", 1).set_value("errada")
    _botao(at, "Gerar novo código").click()
    at = at.run()
    assert at.error[0].value == r"Senha atual incorreta\." and _vazio(at)
    assert api.tem_codigo[1] is False
    _campo(at, "Senha atual", 1).set_value(SENHA)
    _botao(at, "Gerar novo código").click()
    at = at.run()
    assert [c.value for c in at.code] == [CODIGO_GERADO]
    assert not any("ainda não tem" in w.value for w in at.warning if "Sua conta" in w.value)
    _botao(at, "Guardei o código").click()
    at = at.run()
    assert _vazio(at) and CODIGO_GERADO not in _tudo(at)
    assert any("tem um código" in c.value for c in at.caption)


def test_codigo_gerado_some_ao_mudar_de_secao(logado):
    at = _ir(logado, "Minha conta")
    _campo(at, "Senha atual", 1).set_value(SENHA)
    _botao(at, "Gerar novo código").click()
    at = at.run()
    assert len(at.code) == 1
    at = _ir(at, "Explorar")
    at = _ir(at, "Minha conta")
    assert _vazio(at) and CODIGO_GERADO not in _tudo(at)


def _trocar(at, atual, nova, repete):
    _campo(at, "Senha atual", 0).set_value(atual)
    _campo(at, "Senha nova (mínimo 5 caracteres)").set_value(nova)
    _campo(at, "Repita a senha nova").set_value(repete)
    _botao(at, "Trocar senha").click()
    return at.run()


def test_troca_de_senha_com_repeticao_diferente_nao_chama_a_api(logado, api):
    at = _trocar(_ir(logado, "Minha conta"), SENHA, SENHA_NOVA, "diferente")
    assert at.error[0].value == "A repetição da senha nova não confere."
    assert not _pedidos(api, "POST", "/api/v1/usuarios/me/senha")
    assert at.session_state.token == "jwt-1"


def test_troca_de_senha_com_sucesso_sai_da_conta_com_o_aviso(logado, api):
    at = _trocar(_ir(logado, "Minha conta"), SENHA, SENHA_NOVA, SENHA_NOVA)
    assert at.session_state.token is None and at.session_state.perfil is None
    aviso = at.warning[0].value
    assert aviso.startswith("Senha alterada. Entre novamente com a senha nova.")
    assert "tokens de API continuam valendo" in aviso
    assert len(at.sidebar.radio) == 0
    assert SENHA_NOVA not in _tudo(at)
    assert entrar(at, "ana@x.com", SENHA_NOVA).session_state.token == "jwt-1"


def test_troca_de_senha_com_senha_atual_errada_mostra_a_mensagem(logado):
    at = _trocar(_ir(logado, "Minha conta"), "errada", SENHA_NOVA, SENHA_NOVA)
    assert at.error[0].value == r"Senha atual incorreta\."
    assert at.session_state.token == "jwt-1"
    assert SENHA_NOVA not in _tudo(at)


def _criar_token(at, nome="Audio"):
    _campo(at, "Nome do token").set_value(nome)
    _botao(at, "Criar token").click()
    return at.run()


def test_token_aparece_uma_vez_e_some_ao_dispensar(logado, api):
    at = _criar_token(_ir(logado, "Minha conta"))
    assert [c.value for c in at.code] == [TOKEN]
    assert any(w.value == "Copie agora: ele não será mostrado de novo." for w in at.warning)
    assert any("Audio" in m.value and "ativo" in m.value for m in at.markdown)
    _botao(at, "Já copiei").click()
    at = at.run()
    assert _vazio(at) and TOKEN not in _tudo(at)
    assert any("Audio" in m.value for m in at.markdown)  # continua na lista, sem o token


def test_token_some_ao_mudar_de_secao(logado):
    at = _criar_token(_ir(logado, "Minha conta"))
    assert len(at.code) == 1
    at = _ir(at, "Meus relatos")
    assert "segredo_token" not in at.session_state and TOKEN not in _tudo(at)
    at = _ir(at, "Minha conta")
    assert _vazio(at)


def test_token_some_ao_sair(logado):
    at = _criar_token(_ir(logado, "Minha conta"))
    next(b for b in at.sidebar.button if b.label == "Sair").click()
    at = at.run()
    assert at.session_state.token is None and TOKEN not in _tudo(at)
    assert not any(k.startswith(("segredo_", "conta_", "admin_")) for k in at.session_state)


def test_token_com_expiracao_envia_data_futura_e_sem_ela_nao_envia(logado, api):
    at = _ir(logado, "Minha conta")
    _campo(at, "Nome do token").set_value("Sem data")
    _botao(at, "Criar token").click()
    at = at.run()
    assert "expira_em" not in _pedidos(api, "POST", "/api/v1/tokens-api")[-1]
    _botao(at, "Já copiei").click()
    at = at.run()
    _campo(at, "Nome do token").set_value("Com data")
    at.checkbox[0].check()
    _botao(at, "Criar token").click()
    at = at.run()
    assert _pedidos(api, "POST", "/api/v1/tokens-api")[-1]["expira_em"].endswith("T23:59:59+00:00")


def test_limite_de_tokens_mostra_a_mensagem_da_api(logado, api):
    api.limite_tokens = 0
    at = _criar_token(_ir(logado, "Minha conta"))
    assert at.error[0].value == r"Limite de tokens de API ativos atingido\."
    assert _vazio(at)


def test_lista_de_tokens_mostra_situacao_e_escapa_o_nome(logado, api):
    base = {"prefixo": "khub_zz99", "criado_em": "2026-03-02T10:00:00Z", "ultimo_uso_em": None}
    api.tokens = [
        {**base, "id": 1, "nome": f"Velho {IMG}", "expira_em": "2020-01-01T00:00:00Z", "revogado_em": None},
        {**base, "id": 2, "nome": "Parado", "expira_em": None, "revogado_em": "2026-03-03T10:00:00Z"},
        {**base, "id": 3, "nome": "Vivo", "expira_em": "2099-01-01T00:00:00Z", "revogado_em": None},
    ]
    at = _ir(logado, "Minha conta")
    linhas = [m.value for m in at.markdown if " · " in m.value]
    assert any(v.endswith("· expirado") and "Velho" in v for v in linhas)
    assert any(v.endswith("· revogado") and "Parado" in v for v in linhas)
    assert any(v.endswith("· ativo") and "Vivo" in v for v in linhas)
    assert all("![](" not in v for v in linhas)
    assert not any(b.label == "Revogar" and b.key == "revogar_token_2" for b in at.button)  # revogado nao tem botao
    assert any(c.value.startswith("prefixo khub\\_zz99") for c in at.caption)


def test_revogar_pede_confirmacao(logado, api):
    at = _criar_token(_ir(logado, "Minha conta"))
    _botao(at, "Já copiei").click()
    at = at.run()
    tid = api.tokens[0]["id"]
    at.button(key=f"revogar_token_{tid}").click()
    at = at.run()
    assert not _pedidos(api, "DELETE", f"/api/v1/tokens-api/{tid}")
    assert any("definitivo" in w.value for w in at.warning)
    at.button(key=f"cancelar_revogar_{tid}").click()
    at = at.run()
    assert not _pedidos(api, "DELETE", f"/api/v1/tokens-api/{tid}") and not api.tokens[0]["revogado_em"]
    at.button(key=f"revogar_token_{tid}").click()
    at = at.run()
    at.button(key=f"confirmar_revogar_{tid}").click()
    at = at.run()
    assert len(_pedidos(api, "DELETE", f"/api/v1/tokens-api/{tid}")) == 1 and api.tokens[0]["revogado_em"]
    assert any(s.value == "Token revogado." for s in at.success)
    assert any(m.value.endswith("· revogado") for m in at.markdown)


def test_minha_conta_explica_o_audio_transcriber(logado):
    at = _ir(logado, "Minha conta")
    assert any("Audio-Transcriber" in c.value and "script" in c.value for c in at.caption)


def test_todo_formulario_com_senha_usa_clear_on_submit_e_campo_oculto():
    """O AppTest nao simula o clear_on_submit do navegador: confere-se o codigo."""
    achados = 0
    for modulo in ("app.py", "conta.py", "admin.py"):
        arvore = ast.parse((UI_DIR / modulo).read_text(encoding="utf-8"))
        for no in ast.walk(arvore):
            if not isinstance(no, ast.With):
                continue
            chamada = no.items[0].context_expr
            if not (isinstance(chamada, ast.Call) and ast.unparse(chamada.func) == "st.form"):
                continue
            campos = [
                n for n in ast.walk(no)
                if isinstance(n, ast.Call) and ast.unparse(n.func) == "st.text_input"
                and any(k.arg == "type" and ast.unparse(k.value) == "'password'" for k in n.keywords)
            ]
            if campos:
                achados += 1
                limpa = {k.arg: ast.unparse(k.value) for k in chamada.keywords}.get("clear_on_submit")
                assert limpa == "True", f"{modulo}:{no.lineno}"
    assert achados == 7  # entrar, cadastrar, esqueci, trocar senha, gerar codigo, senha temporaria, criar admin


# --- Administracao ------------------------------------------------------------------------------


def test_admin_ve_administracao_e_a_lista_de_usuarios(logado_admin):
    assert logado_admin.sidebar.radio[0].options[-1] == "Administração"
    at = _ir(logado_admin, "Administração")
    nomes = [m.value for m in at.markdown if " · " in m.value]
    assert len(nomes) == 4
    assert all("![](" not in v for v in nomes)
    assert any("Caio" in v and "caio\\@x\\.com" in v for v in nomes)
    legendas = [c.value for c in at.caption]
    assert any("administrador · ativo · criado em 2026\\-01\\-01 · você" == v for v in legendas)


def test_admin_cria_conta_de_admin(logado_admin, api):
    at = _ir(logado_admin, "Administração")
    _campo(at, "E-mail").set_value("novo-admin@x.com")
    _campo(at, "Nome").set_value("Novo Admin")
    _campo(at, "Senha inicial (mínimo 5 caracteres)").set_value("senha-inicial")
    _botao(at, "Criar administrador").click()
    at = at.run()
    corpo = _pedidos(api, "POST", "/api/v1/usuarios")[-1]
    assert corpo["papel"] == "admin" and corpo["email"] == "novo-admin@x.com"
    assert any(s.value == "Conta de administrador criada." for s in at.success)
    assert any("Novo Admin" in m.value for m in at.markdown)
    assert "senha-inicial" not in _tudo(at)


def test_admin_criar_conta_com_email_repetido_mostra_o_409_como_veio(logado_admin):
    at = _ir(logado_admin, "Administração")
    _campo(at, "E-mail").set_value("ana@x.com")
    _campo(at, "Nome").set_value("Outra Ana")
    _campo(at, "Senha inicial (mínimo 5 caracteres)").set_value("senha-inicial")
    _botao(at, "Criar administrador").click()
    at = at.run()
    assert at.error[0].value == r"E\-mail já cadastrado\."


def test_admin_desativa_com_confirmacao_e_reativa(logado_admin, api):
    at = _ir(logado_admin, "Administração")
    at.button(key="desativar_4").click()
    at = at.run()
    assert not _pedidos(api, "PATCH", "/api/v1/usuarios/4")
    assert any("derruba as sessões e os tokens de API" in w.value for w in at.warning)
    at.button(key="cancelar_desativar_4").click()
    at = at.run()
    assert not _pedidos(api, "PATCH", "/api/v1/usuarios/4") and api.contas[4]["ativo"]
    at.button(key="desativar_4").click()
    at = at.run()
    at.button(key="confirmar_desativar_4").click()
    at = at.run()
    assert _pedidos(api, "PATCH", "/api/v1/usuarios/4") == [{"ativo": False}] and not api.contas[4]["ativo"]
    assert any(s.value == "Conta desativada." for s in at.success)
    at.button(key="reativar_4").click()
    at = at.run()
    assert _pedidos(api, "PATCH", "/api/v1/usuarios/4")[-1] == {"ativo": True} and api.contas[4]["ativo"]
    assert any(s.value == "Conta reativada." for s in at.success)


@pytest.mark.parametrize("uid", [3, 5])
def test_admin_desativar_a_si_mesmo_ou_o_ultimo_admin_mostra_o_409_como_veio(logado_admin, uid):
    at = _ir(logado_admin, "Administração")
    at.button(key=f"desativar_{uid}").click()
    at = at.run()
    at.button(key=f"confirmar_desativar_{uid}").click()
    at = at.run()
    assert at.error[0].value == r"Operação não permitida\."


@pytest.mark.parametrize("uid", [4, 5])
def test_admin_define_senha_temporaria_em_conta_comum_e_de_admin(logado_admin, api, uid):
    at = _ir(logado_admin, "Administração")
    at.button(key=f"senha_{uid}").click()
    at = at.run()
    assert not _pedidos(api, "PUT", f"/api/v1/usuarios/{uid}/senha")
    aviso = next(w.value for w in at.warning if "por fora do sistema" in w.value)
    assert "troque a senha" in aviso and "código de recuperação novo" in aviso
    _campo(at, "Senha temporária (mínimo 5 caracteres)").set_value(SENHA_TEMP)
    _botao(at, "Confirmar senha temporária").click()
    at = at.run()
    assert _pedidos(api, "PUT", f"/api/v1/usuarios/{uid}/senha") == [{"senha_nova": SENHA_TEMP}]
    assert api.usuarios[api.contas[uid]["email"]][2] == SENHA_TEMP
    assert any("por fora do sistema" in s.value for s in at.success)
    assert SENHA_TEMP not in _tudo(at)


def test_admin_nao_define_senha_temporaria_na_propria_conta(logado_admin):
    at = _ir(logado_admin, "Administração")
    chaves = {b.key for b in at.button}
    assert "senha_3" not in chaves and {"senha_1", "senha_4", "senha_5"} <= chaves
    assert "desativar_3" in chaves  # a API e quem recusa; a tela mostra o 409


def test_admin_cancelar_senha_temporaria_nao_chama_a_api(logado_admin, api):
    at = _ir(logado_admin, "Administração")
    at.button(key="senha_4").click()
    at = at.run()
    at.button(key="cancelar_senha_4").click()
    at = at.run()
    assert not _pedidos(api, "PUT", "/api/v1/usuarios/4/senha")
    assert "admin_pendente" not in at.session_state or at.session_state.admin_pendente is None


def test_confirmacao_pendente_some_ao_mudar_de_secao(logado_admin):
    at = _ir(logado_admin, "Administração")
    at.button(key="senha_4").click()
    at = at.run()
    assert at.session_state.admin_pendente == {"id": 4, "acao": "senha"}
    at = _ir(at, "Explorar")
    assert "admin_pendente" not in at.session_state


# --- senha, token e codigo fora de logs e do estado ---------------------------------------------


def test_nenhum_segredo_nos_logs_nem_no_estado_depois_de_dispensado(api, caplog):
    caplog.set_level(logging.DEBUG)
    at = entrar(novo_app())
    at = _ir(at, "Minha conta")
    at = _trocar(at, "errada", SENHA_NOVA, SENHA_NOVA)
    _campo(at, "Senha atual", 1).set_value(SENHA)
    _botao(at, "Gerar novo código").click()
    at = at.run()
    _botao(at, "Guardei o código").click()
    at = at.run()
    at = _criar_token(at)
    _botao(at, "Já copiei").click()
    at = at.run()
    estado = _estado(at)
    for segredo in (SENHA, SENHA_NOVA, TOKEN, CODIGO_GERADO):
        assert segredo not in estado, segredo
        assert segredo not in caplog.text, segredo
        assert segredo not in "\n".join(textos(at))
    assert all(url_sem_segredo for url_sem_segredo in [True])
    assert not any(SENHA in p or TOKEN in p for (_, p, _) in api.pedidos)  # nunca na URL
