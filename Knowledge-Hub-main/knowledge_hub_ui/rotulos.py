"""Nomes em portugues para visibilidade, origem e metadados do relato (U6, fase 10)."""

from typing import Any

from knowledge_hub_ui.texto import seguro

VISIBILIDADES_ROTULOS = {
    "privado": "Só eu",
    "colecao": "Membros das coleções",
    "publico": "Todos os usuários",
}
ORIGENS_ROTULOS = {
    "manual": "Escrito aqui",
    "integracao": "Enviado pelo Audio-Transcriber",
    "migracao": "Importado do Audio-Transcriber",
}
METADADOS_ROTULOS = {
    "relator": "Relator",
    "prioridade": "Prioridade",
    "origem": "Origem do problema",
    "url": "URL",
    "resposta_dev": "Resposta da equipe",
    "arquivo": "Arquivo",
    "status": "Status",
}


def rotulo_visibilidade(valor: object) -> str:
    """Nome para o usuario; valor desconhecido aparece como veio, escapado."""
    return VISIBILIDADES_ROTULOS.get(valor, seguro(valor)) if isinstance(valor, str) else seguro(valor)


def rotulo_origem(valor: object) -> str:
    return ORIGENS_ROTULOS.get(valor, seguro(valor)) if isinstance(valor, str) else seguro(valor)


def _valor(valor: Any) -> str:
    if valor is None or valor == "":
        return "—"
    if isinstance(valor, bool):
        return "Sim" if valor else "Não"
    return seguro(" ".join(str(valor).split()))


def metadados_em_lista(metadados: dict[str, Any]) -> str:
    """Markdown de uma lista "rotulo: valor", com rotulos conhecidos em ordem fixa e o resto depois."""
    chaves = [c for c in METADADOS_ROTULOS if c in metadados]
    chaves += sorted(c for c in metadados if c not in METADADOS_ROTULOS)
    return "\n".join(
        f"- **{METADADOS_ROTULOS[c]}:** {_valor(metadados[c])}"
        if c in METADADOS_ROTULOS
        else f"- **{seguro(c)}:** {_valor(metadados[c])}"
        for c in chaves
    )
