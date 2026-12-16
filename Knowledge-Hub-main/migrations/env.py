from alembic import context
from sqlalchemy import create_engine

from knowledge_hub.core.config import get_settings
from knowledge_hub.core.db import Base
from knowledge_hub.core import fila as _fila  # noqa: F401  (tabela jobs)
from knowledge_hub.modules.identidade import models  # noqa: F401  (registra as tabelas)
from knowledge_hub.modules.relatos import models as _relatos_models  # noqa: F401
from knowledge_hub.modules.colecoes import models as _colecoes_models  # noqa: F401
from knowledge_hub.modules.migracao import models as _migracao_models  # noqa: F401
from knowledge_hub.modules.taxonomia import models as _taxonomia_models  # noqa: F401
from knowledge_hub.modules.embeddings import models as _embeddings_models  # noqa: F401
from knowledge_hub.modules.relacionamentos import models as _relacionamentos_models  # noqa: F401

config = context.config
target_metadata = Base.metadata


def _url() -> str:
    # URL explicita (testes) tem prioridade: config.attributes ou -x url=...
    url = config.attributes.get("database_url") or context.get_x_argument(as_dictionary=True).get("url")
    return url or get_settings().database_url


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_url())
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=target_metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
