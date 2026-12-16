import string

import pytest

from knowledge_hub_ui.rotulos import metadados_em_lista, rotulo_origem, rotulo_visibilidade
from knowledge_hub_ui.texto import seguro


def _sem_escapes(saida: str) -> str:
    """Remove os pares barra+pontuacao; o que sobra nao pode ter pontuacao ASCII solta."""
    resto, i = [], 0
    while i < len(saida):
        if saida[i] == "\\" and i + 1 < len(saida) and saida[i + 1] in string.punctuation:
            i += 2
            continue
        resto.append(saida[i])
        i += 1
    return "".join(resto)


PERIGOSOS = [
    "![](http://x/y.png)",
    "[a](http://x)",
    "<img src=x onerror=alert(1)>",
    ":blue-badge[x]",
    ":material/home:",
    "$x$ e $$y$$",
    "~~x~~",
    "http://x",
    "https://x.com/a?b=c&d=e",
    "www.x.com",
    "a@b.com",
    "# titulo",
    "## titulo\n===\n---",
    "- item\n* item\n+ item\n1. item\n2) item",
    "> citacao",
    "| a | b |\n|---|---|",
    "```\ncodigo\n```",
    "`x`",
    "**negrito** __negrito__ *it* _it_",
    "\\*ja escapado\\*",
    "&amp; &#60;",
    "[ref]: http://x",
    "    indentado",
    "\tcom tab",
]


@pytest.mark.parametrize("texto", PERIGOSOS)
def test_nenhuma_pontuacao_fica_solta(texto):
    saida = seguro(texto)
    assert not (set(_sem_escapes(saida)) & set(string.punctuation))


def test_todos_os_caracteres_ascii_de_pontuacao_sao_escapados():
    for c in string.punctuation:
        assert seguro(c) == "\\" + c


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("![](http://x/y.png)", r"\!\[\]\(http\:\/\/x\/y\.png\)"),
        ("[a](http://x)", r"\[a\]\(http\:\/\/x\)"),
        ("<img src=x>", r"\<img src\=x\>"),
        (":blue-badge[x]", r"\:blue\-badge\[x\]"),
        ("$x$", r"\$x\$"),
        ("~~x~~", r"\~\~x\~\~"),
        ("http://x", r"http\:\/\/x"),
        ("# t", r"\# t"),
        ("- a", r"\- a"),
        ("1. a", r"1\. a"),
        ("a\\b", r"a\\b"),
    ],
)
def test_exemplos(texto, esperado):
    assert seguro(texto) == esperado


def test_url_nua_nao_contem_o_gatilho_do_autolink():
    # O autolink do GFM procura "http" seguido de "://"; com os escapes a sequencia nunca aparece.
    for url in ("http://x", "https://x.com", "www.x.com", "a@b.com"):
        saida = seguro(url)
        assert "://" not in saida and "www." not in saida and "@" not in _sem_escapes(saida)


def test_quebras_de_linha_viram_quebra_dura_sem_montar_estrutura():
    saida = seguro("a\nb\r\nc\rd\n\ne")
    assert saida == "a  \nb  \nc  \nd  \n   \ne"
    # nenhuma linha em branco (que abriria paragrafo) nem recuo de 4 espacos (que abriria codigo)
    for linha in saida.split("\n"):
        assert linha.strip(" \t") != "" and not linha.startswith("    ")


def test_recuo_vira_espaco_nao_separavel():
    assert seguro("    codigo") == " " * 4 + "codigo"
    assert seguro("\tx") == " " * 4 + "x"
    assert seguro("  - item") == "  \\- item"


def test_none_e_tipos_nao_texto():
    assert seguro(None) == ""
    assert seguro(12) == "12"
    assert seguro("") == " "


def test_acentos_e_texto_comum_ficam_intactos():
    assert seguro("Conteúdo do relato çãõ") == "Conteúdo do relato çãõ"


# --- rotulos (U6) ---------------------------------------------------------------------------


def test_rotulos_de_visibilidade_e_origem():
    assert rotulo_visibilidade("privado") == "Só eu"
    assert rotulo_visibilidade("colecao") == "Membros das coleções"
    assert rotulo_visibilidade("publico") == "Todos os usuários"
    assert rotulo_origem("manual") == "Escrito aqui"
    assert rotulo_origem("integracao") == "Enviado pelo Audio-Transcriber"
    assert rotulo_origem("migracao") == "Importado do Audio-Transcriber"


def test_rotulo_desconhecido_aparece_escapado():
    assert rotulo_visibilidade("![x](http://y)") == seguro("![x](http://y)")
    assert rotulo_origem(None) == ""


def test_metadados_em_lista_com_rotulos_e_chave_desconhecida():
    saida = metadados_em_lista(
        {
            "status": "aberto",
            "relator": "Ana",
            "resposta_dev": "![](http://x/y.png)",
            "origem": "site",
            "url": "http://x/a",
            "prioridade": "alta",
            "arquivo": "r1.json",
            "chave_nova": 3,
            "outra": None,
            "flag": True,
        }
    )
    linhas = saida.split("\n")
    assert linhas[:7] == [
        "- **Relator:** Ana",
        "- **Prioridade:** alta",
        "- **Origem do problema:** site",
        r"- **URL:** http\:\/\/x\/a",
        r"- **Resposta da equipe:** \!\[\]\(http\:\/\/x\/y\.png\)",
        r"- **Arquivo:** r1\.json",
        "- **Status:** aberto",
    ]
    assert r"- **chave\_nova:** 3" in linhas
    assert "- **outra:** —" in linhas
    assert "- **flag:** Sim" in linhas
    assert "{" not in saida


def test_metadados_valor_com_quebra_fica_em_uma_linha():
    assert metadados_em_lista({"relator": "a\n- b"}) == r"- **Relator:** a \- b"
