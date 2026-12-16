"""Percorre o codigo da interface: texto vindo da API so chega ao markdown depois de `seguro`."""

import ast
from pathlib import Path

import pytest

UI_DIR = Path(__file__).resolve().parent.parent.parent / "knowledge_hub_ui"

# Metodos do Streamlit (em `st` ou em colunas/containers) que interpretam markdown no texto recebido.
FUNCOES_MARKDOWN = {
    "markdown", "caption", "subheader", "header", "title", "info", "error", "warning", "success",
    "toast", "button", "form_submit_button", "checkbox", "text_input", "text_area", "radio",
    "selectbox", "date_input", "expander", "popover", "tabs", "metric", "status",
}
PROIBIDAS = {"write", "write_stream", "json", "html"}  # st.write interpreta markdown e nao e usado
# Funcoes que devolvem texto ja escapado (a propria definicao e conferida mais abaixo).
SANITIZADORES = {
    "seguro", "_etiqueta", "_dia", "_legenda_do_item",
    "rotulo_visibilidade", "rotulo_origem", "metadados_em_lista",
    "_linha_colecoes",
    "_momento", "_situacao",  # conta.py
}
# Expressoes sem texto de usuario: mensagens fixas do proprio app.
PERMITIDAS = {"S.aviso", "MESSAGES[status]", "conta.SENHA_DIFERENTE"}
RECEPTORES = {"st", "st.sidebar", "c1", "c2", "c3", "col1", "col2", "b1", "b2"}
MODULOS = ["app.py", "conta.py", "admin.py"]


def _funcoes(arvore: ast.AST) -> dict[str, ast.FunctionDef]:
    return {n.name: n for n in ast.walk(arvore) if isinstance(n, ast.FunctionDef)}


def _atribuicoes(escopo: ast.AST) -> dict[str, list[ast.expr]]:
    """name -> valores atribuidos no escopo (sem entrar em funcoes aninhadas)."""
    achados: dict[str, list[ast.expr]] = {}

    def visitar(no: ast.AST) -> None:
        for filho in ast.iter_child_nodes(no):
            if isinstance(filho, (ast.FunctionDef, ast.Lambda, ast.ClassDef)):
                continue
            if isinstance(filho, ast.Assign):
                for alvo in filho.targets:
                    if isinstance(alvo, ast.Name):
                        achados.setdefault(alvo.id, []).append(filho.value)
            elif isinstance(filho, (ast.AugAssign, ast.AnnAssign)) and isinstance(filho.target, ast.Name):
                if getattr(filho, "value", None) is not None:
                    achados.setdefault(filho.target.id, []).append(filho.value)
            visitar(filho)

    visitar(escopo)
    return achados


def _seguro(no: ast.expr, locais: dict[str, list[ast.expr]], globais: dict[str, list[ast.expr]], visto=()) -> bool:
    if isinstance(no, ast.Constant):
        return isinstance(no.value, str)
    if ast.unparse(no) in PERMITIDAS:
        return True
    if isinstance(no, ast.JoinedStr):
        return all(_seguro(v.value, locais, globais, visto) for v in no.values if isinstance(v, ast.FormattedValue))
    if isinstance(no, ast.BinOp) and isinstance(no.op, ast.Add):
        return _seguro(no.left, locais, globais, visto) and _seguro(no.right, locais, globais, visto)
    if isinstance(no, ast.IfExp):
        return _seguro(no.body, locais, globais, visto) and _seguro(no.orelse, locais, globais, visto)
    if isinstance(no, ast.Name):
        if no.id in visto:
            return False
        fonte = locais.get(no.id) or globais.get(no.id)
        return bool(fonte) and all(_seguro(v, locais, globais, (*visto, no.id)) for v in fonte)
    if isinstance(no, ast.Call):
        f = no.func
        if isinstance(f, ast.Name) and f.id in SANITIZADORES:
            return True
        # "<const>".join(<gerador/lista de seguros>)
        if (
            isinstance(f, ast.Attribute) and f.attr == "join" and isinstance(f.value, ast.Constant)
            and len(no.args) == 1 and isinstance(no.args[0], (ast.GeneratorExp, ast.ListComp))
        ):
            return _seguro(no.args[0].elt, locais, globais, visto)
    return False


def _violacoes(caminho: Path) -> list[str]:
    arvore = ast.parse(caminho.read_text(encoding="utf-8"))
    globais = _atribuicoes(arvore)
    erros: list[str] = []
    funcoes = _funcoes(arvore)

    def escopo_de(no: ast.AST) -> dict[str, list[ast.expr]]:
        for fn in funcoes.values():
            if any(n is no for n in ast.walk(fn)):
                return _atribuicoes(fn)
        return {}

    for no in ast.walk(arvore):
        if isinstance(no, ast.Call) and isinstance(no.func, ast.Attribute):
            nome = no.func.attr
            local = f"{caminho.name}:{no.lineno}"
            base = ast.unparse(no.func.value)
            if nome in PROIBIDAS and base in RECEPTORES:
                erros.append(f"{local}: {base}.{nome} nao pode ser usado")
            if nome in FUNCOES_MARKDOWN and base in RECEPTORES:
                locais = escopo_de(no)
                argumentos = [*no.args[:1]] + [k.value for k in no.keywords if k.arg in {"body", "label", "help"}]
                # selectbox/radio: so o rotulo (1o argumento) interpreta markdown; opcoes sao texto simples.
                for arg in argumentos:
                    if isinstance(arg, (ast.List, ast.Tuple)):
                        continue  # st.tabs([...]) e afins: itens literais conferidos abaixo
                    if not _seguro(arg, locais, globais):
                        erros.append(f"{local}: argumento sem `seguro`: {ast.unparse(arg)}")
    # S.aviso so recebe texto fixo; S.aviso_erro nunca e exibido sem `seguro` (nao esta em PERMITIDAS).
    # `_sair(mensagem)` repassa o argumento a S.aviso: cada chamada precisa passar texto fixo.
    for no in ast.walk(arvore):
        if isinstance(no, ast.Call) and isinstance(no.func, ast.Name) and no.func.id == "_sair":
            for arg in no.args:
                if not _seguro(arg, {}, globais):
                    erros.append(f"{caminho.name}:{no.lineno}: _sair recebe texto nao fixo")
        if isinstance(no, ast.Assign):
            for alvo in no.targets:
                if ast.unparse(alvo) != "S.aviso":
                    continue
                v = no.value
                fixo = isinstance(v, ast.Constant) or (isinstance(v, ast.Name) and v.id == "mensagem")
                if not fixo and not _seguro(v, {}, globais):
                    erros.append(f"{caminho.name}:{no.lineno}: S.aviso recebe texto nao fixo")
    # Os sanitizadores locais devolvem texto escapado.
    for nome in SANITIZADORES & set(funcoes):
        fn = funcoes[nome]
        locais = _atribuicoes(fn)
        for r in ast.walk(fn):
            if isinstance(r, ast.Return) and r.value is not None and not _seguro(r.value, locais, globais):
                # " · ".join(partes) com partes de seguros: conferido pela lista local
                if not _juncao_de_seguros(r.value, locais, globais):
                    erros.append(f"{caminho.name}:{r.lineno}: {nome} devolve texto sem `seguro`")
    return erros


def _juncao_de_seguros(no: ast.expr, locais, globais) -> bool:
    """`" · ".join(partes)` onde `partes` e uma lista de expressoes seguras."""
    if isinstance(no, ast.Call) and isinstance(no.func, ast.Attribute) and no.func.attr == "join":
        arg = no.args[0] if no.args else None
        if isinstance(arg, ast.Name):
            return all(
                isinstance(v, ast.List) and all(_seguro(e, locais, globais) for e in v.elts)
                for v in locais.get(arg.id, [])
            ) and bool(locais.get(arg.id))
    return False


@pytest.mark.parametrize("modulo", MODULOS)
def test_modulo_nao_passa_texto_da_api_ao_markdown_sem_seguro(modulo):
    assert _violacoes(UI_DIR / modulo) == []


def test_todo_modulo_com_tela_esta_na_lista():
    """Um modulo novo da interface que use o Streamlit precisa entrar em MODULOS."""
    com_streamlit = {
        p.name for p in UI_DIR.glob("*.py") if "import streamlit" in p.read_text(encoding="utf-8")
    }
    assert com_streamlit == set(MODULOS)


def test_o_verificador_pega_os_erros_conhecidos(tmp_path):
    ruim = tmp_path / "ruim.py"
    ruim.write_text(
        "import streamlit as st\n"
        "def f(item):\n"
        "    st.markdown(item['titulo'])\n"
        "    st.caption(f\"{item['autor']}\")\n"
        "    st.write(item['trecho'])\n"
        "    st.error(r.mensagem)\n"
        "    t = item['x']\n"
        "    st.subheader(t)\n"
        "    st.markdown('**' + seguro(t) + '**')\n",
        encoding="utf-8",
    )
    erros = _violacoes(ruim)
    assert len(erros) == 5, erros
    assert any("st.write" in e for e in erros)


def test_o_verificador_aceita_o_uso_correto(tmp_path):
    bom = tmp_path / "bom.py"
    bom.write_text(
        "import streamlit as st\n"
        "def f(item):\n"
        "    t = seguro(item['x'])\n"
        "    st.markdown(f\"**{t}**\")\n"
        "    st.caption(', '.join(seguro(s) for s in item['y']))\n"
        "    st.button('Remover ' + seguro(item['n']))\n"
        "    st.info('texto fixo')\n",
        encoding="utf-8",
    )
    assert _violacoes(bom) == []


def test_o_codigo_da_linha_de_colecoes_esta_sob_o_verificador(tmp_path):
    """`_linha_colecoes` e sanitizador conferido; usar o nome da coleção sem `seguro` e pego."""
    assert "_linha_colecoes" in _funcoes(ast.parse((UI_DIR / "app.py").read_text(encoding="utf-8")))
    ruim = tmp_path / "ruim.py"
    ruim.write_text(
        "import streamlit as st\n"
        "def _linha_colecoes(cs):\n"
        "    return '📁 ' + ' '.join(c['nome'] for c in cs)\n"
        "def f(cs):\n"
        "    st.caption('📁 ' + cs[0]['nome'])\n",
        encoding="utf-8",
    )
    assert len(_violacoes(ruim)) == 2
