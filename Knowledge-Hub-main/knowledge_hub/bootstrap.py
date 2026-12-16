"""Inicializacao comum as entradas que consultam relatos (API, comando de migracao, worker).

`core` nao importa modulos: quem entrega as extensoes e este arquivo.
"""

from functools import partial

from knowledge_hub.core import acesso, fila
from knowledge_hub.modules.colecoes import service as colecoes_service


def registrar_extensoes() -> None:
    """Registra a condicao de compartilhamento de colecoes (fase 3, secao 4.2). Idempotente."""
    if not acesso.condicao_compartilhamento_registrada():  # estado global do processo
        acesso.registrar_condicao_compartilhamento(colecoes_service.condicao_compartilhado)


def registrar_tratadores(gerador=None, config=None, config_sugestoes=None) -> None:
    """Liga os eventos da fila aos tratadores dos modulos (fase 6, secao 7). Idempotente.

    Chamado so pelo worker; a API e o comando de migracao apenas enfileiram. Sem argumentos, usa o
    cliente do Ollama configurado pelo ambiente.
    """
    from knowledge_hub.modules.embeddings import service as embeddings_service
    from knowledge_hub.modules.embeddings.config import EmbeddingSettings
    from knowledge_hub.modules.embeddings.ollama import OllamaGerador
    from knowledge_hub.modules.relacionamentos import service as relacionamentos_service
    from knowledge_hub.modules.relacionamentos.config import RelacionamentosSettings
    from knowledge_hub.modules.relatos import service as relatos_service

    config = config or EmbeddingSettings()
    config_sugestoes = config_sugestoes or RelacionamentosSettings()
    gerador = gerador or OllamaGerador(config)
    fila.registrar_tratador(
        relatos_service.EVENTO_TEXTO_ALTERADO,
        partial(embeddings_service.tratar_relato_texto_alterado, gerador=gerador, config=config),
    )
    # Fase 8: vetor novo e mudanca de visibilidade levam ao mesmo tratador de sugestoes (sem Ollama).
    tratador_sugestoes = partial(
        relacionamentos_service.tratar_gerar_sugestoes, config=config_sugestoes, modelo=config.embedding_model
    )
    for evento in relacionamentos_service.EVENTOS_GERACAO:
        fila.registrar_tratador(evento, tratador_sugestoes)
