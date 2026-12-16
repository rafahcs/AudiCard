"""Texto de usuario exibido como texto, nunca como markdown (fase 10, secao 5)."""

import string

_PONTUACAO = frozenset(string.punctuation)
_NBSP = " "
# Quebra de linha dura do markdown: dois espacos no fim da linha.
_QUEBRA = "  \n"


def seguro(texto: object) -> str:
    """Devolve `texto` pronto para st.markdown e afins, sem que nada seja interpretado.

    - Toda pontuacao ASCII recebe barra invertida (o CommonMark aceita escapar qualquer uma). Isso
      cobre imagens, links, URLs nuas, autolinks, HTML, diretivas (`:blue-badge[x]`), formulas (`$`),
      riscado (`~`), titulos, listas, citacoes, tabelas e linhas horizontais.
    - Quebras de linha viram quebras duras e as linhas vazias ficam com um espaco nao separavel, para
      o texto manter a forma sem montar estrutura.
    - Espacos no inicio da linha viram espacos nao separaveis (senao 4 espacos virariam bloco de codigo).
    """
    if texto is None:
        return ""
    bruto = str(texto).replace("\r\n", "\n").replace("\r", "\n")
    linhas = []
    for linha in bruto.split("\n"):
        corpo = linha.lstrip(" \t")
        recuo = linha[: len(linha) - len(corpo)].replace("\t", "    ").replace(" ", _NBSP)
        escapado = "".join("\\" + c if c in _PONTUACAO else c for c in corpo)
        linhas.append(recuo + escapado if (recuo or escapado) else _NBSP)
    return _QUEBRA.join(linhas)
