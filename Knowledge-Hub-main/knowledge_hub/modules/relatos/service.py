"""Servico de relatos. Faz apenas flush; o commit e da rota.

Toda leitura aplica a politica central (`core.acesso`) dentro da propria consulta.
"""

import re
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import Row, Select, or_, select
from sqlalchemy import func as sqlfunc
from sqlalchemy.dialects.mysql import match
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, aliased
from sqlalchemy.orm.attributes import flag_modified

from knowledge_hub.core import acesso, fila
from knowledge_hub.modules.identidade import service as identidade
from knowledge_hub.modules.relatos.models import UQ_CHAVE_EXTERNA, Relato
from knowledge_hub.modules.relatos.schemas import (
    TRECHO_MAX,
    RelatoAlterarIn,
    RelatoCriarIn,
    chave_externa_valida,
)

# Nome do evento da fila quando o texto (titulo ou conteudo) de um relato nasce ou muda (fase 6).
# Este modulo conhece so o nome; quem trata o evento e registrado no bootstrap.
EVENTO_TEXTO_ALTERADO = "relato_texto_alterado"
# Nome do evento quando a visibilidade de um relato muda (fase 8: reavalia as sugestoes dele).
EVENTO_VISIBILIDADE_ALTERADA = "relato_visibilidade_alterada"

_PALAVRA_RE = re.compile(r"\w+")

LIMITE_PADRAO = 20
LIMITE_MAX = 100


class RelatoNaoEncontrado(Exception):
    """Inexistente ou nao visivel para o usuario: a mesma excecao, para nao revelar existencia."""


class AlteracaoNegada(Exception):
    """Relato visivel, mas de outro autor."""


def _visivel(usuario_id: int):
    return acesso.condicao_relato_visivel(
        usuario_id,
        relato_id_col=Relato.id,
        autor_col=Relato.autor_id,
        visibilidade_col=Relato.visibilidade,
    )


def _exigir_fuso(valor: datetime | None) -> None:
    if valor is not None and valor.tzinfo is None:
        raise ValueError("data sem fuso horario nao e aceita")


class ConflitoDeChave(Exception):
    """Nao foi possivel criar nem reler o relato da chave externa (deadlock ou disputa repetida).

    A rota desfaz a transacao e responde 503: repetir o envio e seguro e idempotente.
    """


FONTES_DE_CRIACAO = ("manual", "integracao")
TENTATIVAS_CHAVE = 3
_MYSQL_LOCK_WAIT_TIMEOUT = 1205
_MYSQL_DEADLOCK = 1213
_MYSQL_DUPLICADO = 1062


def _erro_mysql(exc: Exception) -> tuple[int | None, str]:
    args = getattr(exc.orig, "args", ())  # type: ignore[attr-defined]
    codigo = args[0] if args and isinstance(args[0], int) else None
    return codigo, str(args[1]) if len(args) > 1 else ""


def _violou_chave_externa(exc: IntegrityError) -> bool:
    """So a violacao desse indice (1062 + nome); qualquer outro IntegrityError continua erro."""
    codigo, mensagem = _erro_mysql(exc)
    return codigo == _MYSQL_DUPLICADO and UQ_CHAVE_EXTERNA in mensagem


def _foi_disputa_de_trava(exc: BaseException | None) -> bool:
    """Deadlock (1213) ou espera esgotada (1205) em qualquer ponto da cadeia de excecoes.

    No deadlock o MySQL desfaz a transacao inteira, inclusive o savepoint. O ROLLBACK TO SAVEPOINT de
    `begin_nested` falha entao com 1305, e o 1213 original fica so em `__context__`.
    """
    while exc is not None:
        if isinstance(exc, OperationalError) and _erro_mysql(exc)[0] in (_MYSQL_DEADLOCK, _MYSQL_LOCK_WAIT_TIMEOUT):
            return True
        exc = exc.__context__
    return False


def _por_chave(db: Session, autor_id: int, chave: str, *, travar: bool = False) -> Relato | None:
    stmt = select(Relato).where(Relato.autor_id == autor_id, Relato.chave_externa == chave)
    if travar:
        # Leitura com trava (FOR SHARE) enxerga o ultimo valor confirmado; a leitura comum do
        # REPEATABLE READ usa o snapshot aberto na autenticacao e pode nao ver a linha recem-confirmada.
        stmt = stmt.with_for_update(read=True).execution_options(populate_existing=True)
    return db.scalar(stmt)


def criar_ou_obter(
    db: Session, usuario_id: int, dados: RelatoCriarIn, *, fonte: str = "manual"
) -> tuple[Relato, bool]:
    """Cria o relato; devolve (relato, criado). O autor e a fonte vem do backend, nunca do cliente (regra 1).

    Com `chave_externa`, a criacao e idempotente por autor: se ja existe relato com a chave, devolve-o
    intacto (criado=False), sem job novo, mesmo que o corpo seja diferente. Faz apenas flush.
    """
    if fonte not in FONTES_DE_CRIACAO:
        raise ValueError("fonte invalida")
    _exigir_fuso(dados.ocorrido_em)
    chave = dados.chave_externa

    def _novo() -> Relato:
        return Relato(
            autor_id=usuario_id,
            titulo=dados.titulo,
            conteudo=dados.conteudo,
            visibilidade=dados.visibilidade,
            fonte=fonte,
            ocorrido_em=dados.ocorrido_em,
            metadados=dados.metadados,
            chave_externa=chave,
        )

    if chave is None:
        relato = _novo()
        db.add(relato)
        db.flush()
        fila.enfileirar(db, EVENTO_TEXTO_ALTERADO, relato.id)  # mesma transacao do relato
        return relato, True

    existente = _por_chave(db, usuario_id, chave)
    if existente is not None:
        return existente, False
    # Corrida: o INSERT roda em savepoint. Se outra requisicao confirmou a mesma chave, o indice
    # unico acusa 1062; so entao o relato e relido com trava. Se a linha sumiu entre o erro e a
    # releitura (o dono a excluiu), tenta inserir de novo, no maximo TENTATIVAS_CHAVE vezes; depois
    # disso, ConflitoDeChave (503) em vez de laco infinito ou 500 sem explicacao.
    try:
        for _ in range(TENTATIVAS_CHAVE):
            relato = _novo()
            try:
                with db.begin_nested():
                    db.add(relato)
                    db.flush()
            except IntegrityError as exc:
                if not _violou_chave_externa(exc):
                    raise
                existente = _por_chave(db, usuario_id, chave, travar=True)
                if existente is not None:
                    return existente, False
                continue
            fila.enfileirar(db, EVENTO_TEXTO_ALTERADO, relato.id)
            return relato, True
    except OperationalError as exc:
        if _foi_disputa_de_trava(exc):
            raise ConflitoDeChave from None
        raise
    raise ConflitoDeChave


def criar(db: Session, usuario_id: int, dados: RelatoCriarIn, *, fonte: str = "manual") -> Relato:
    return criar_ou_obter(db, usuario_id, dados, fonte=fonte)[0]


def _selecionar_resumo() -> Select:
    """Colunas de resumo: so o trecho do conteudo sai do banco."""
    return select(
        Relato.id,
        Relato.autor_id,
        Relato.titulo,
        sqlfunc.left(Relato.conteudo, TRECHO_MAX).label("trecho"),
        Relato.visibilidade,
        Relato.criado_em,
        Relato.atualizado_em,
    )


def _filtrar(stmt: Select, usuario_id: int, escopo: str, visibilidade: str | None) -> Select:
    """Filtros `escopo` e `visibilidade` de `listar`, reaproveitados pela busca."""
    if escopo == "meus":
        stmt = stmt.where(Relato.autor_id == usuario_id)
    if visibilidade is not None:
        stmt = stmt.where(Relato.visibilidade == visibilidade)
    return stmt


def listar(
    db: Session,
    usuario_id: int,
    *,
    escopo: Literal["meus", "todos"] = "todos",
    visibilidade: str | None = None,
    limite: int = LIMITE_PADRAO,
    antes_de_id: int | None = None,
    restrito_a: Select | None = None,
) -> tuple[list[Row], int | None]:
    """Devolve (linhas de resumo, proximo_antes_de_id). So o trecho do conteudo sai do banco.

    `restrito_a` e uma subconsulta de ids de relato (ex.: relatos de uma colecao); e combinada
    com a visibilidade por AND, nunca a substitui.
    """
    if not 1 <= limite <= LIMITE_MAX:
        raise ValueError("limite fora da faixa")
    stmt = _selecionar_resumo().where(_visivel(usuario_id))
    if restrito_a is not None:
        stmt = stmt.where(Relato.id.in_(restrito_a))
    stmt = _filtrar(stmt, usuario_id, escopo, visibilidade)
    if antes_de_id is not None:
        stmt = stmt.where(Relato.id < antes_de_id)
    stmt = stmt.order_by(Relato.id.desc()).limit(limite + 1)
    linhas = list(db.execute(stmt))
    if len(linhas) > limite:
        linhas = linhas[:limite]
        return linhas, linhas[-1].id
    return linhas, None


# --- Busca (fase 7) -----------------------------------------------------------------------------------------
# A politica de visibilidade fica no WHERE de cada consulta; nada e filtrado depois em Python.


def subconsulta_visiveis(
    usuario_id: int,
    escopo: Literal["meus", "todos"] = "todos",
    visibilidade: str | None = None,
) -> Select:
    """`SELECT relatos.id` dos relatos que o usuario ve, com os mesmos filtros de `listar`."""
    stmt = select(Relato.id).where(_visivel(usuario_id))
    return _filtrar(stmt, usuario_id, escopo, visibilidade)


def buscar_textual(
    db: Session,
    usuario_id: int,
    q: str,
    escopo: Literal["meus", "todos"] = "todos",
    visibilidade: str | None = None,
    limite: int = 100,
) -> list[tuple[int, float]]:
    """(id, pontuacao FULLTEXT) dos relatos visiveis, em ordem decrescente de pontuacao e depois de id.

    `q` vai como parametro ligado em modo linguagem natural. Mesmo assim o InnoDB rejeita alguns
    simbolos soltos (ex.: `*` sozinho e erro de sintaxe), entao so as palavras entram no MATCH.
    """
    palavras = _PALAVRA_RE.findall(q)
    if not palavras:
        return []
    pontuacao = match(Relato.titulo, Relato.conteudo, against=" ".join(palavras), in_natural_language_mode=True)
    stmt = (
        subconsulta_visiveis(usuario_id, escopo, visibilidade)
        .add_columns(pontuacao.label("pontuacao"))
        .where(pontuacao > 0)
        .order_by(pontuacao.desc(), Relato.id.desc())
        .limit(limite)
    )
    return [(linha.id, float(linha.pontuacao)) for linha in db.execute(stmt)]


def resumos_por_ids(db: Session, usuario_id: int, ids: Iterable[int]) -> list[Row]:
    """Linhas de resumo na ordem de `ids`. Aplica a politica de novo; id invisivel ou inexistente some."""
    ordem = list(dict.fromkeys(ids))
    if not ordem:
        return []
    stmt = _selecionar_resumo().where(_visivel(usuario_id), Relato.id.in_(ordem))
    por_id = {linha.id: linha for linha in db.execute(stmt)}
    return [por_id[i] for i in ordem if i in por_id]


def _buscar_visivel(db: Session, usuario_id: int, relato_id: int) -> Relato:
    relato = db.scalar(select(Relato).where(Relato.id == relato_id, _visivel(usuario_id)))
    if relato is None:
        raise RelatoNaoEncontrado
    return relato


def obter(db: Session, usuario_id: int, relato_id: int) -> Relato:
    return _buscar_visivel(db, usuario_id, relato_id)


def alterar(db: Session, usuario_id: int, relato_id: int, dados: RelatoAlterarIn) -> Relato:
    relato = _buscar_visivel(db, usuario_id, relato_id)
    if not acesso.pode_alterar_relato(usuario_id, relato.autor_id):
        raise AlteracaoNegada
    if "ocorrido_em" in dados.model_fields_set:
        _exigir_fuso(dados.ocorrido_em)
    texto_antes = (relato.titulo, relato.conteudo)
    visibilidade_antes = relato.visibilidade
    for campo in dados.model_fields_set:
        setattr(relato, campo, getattr(dados, campo))
    relato.atualizado_em = datetime.now(UTC)
    db.flush()
    if (relato.titulo, relato.conteudo) != texto_antes:
        fila.enfileirar(db, EVENTO_TEXTO_ALTERADO, relato.id)
    if relato.visibilidade != visibilidade_antes:
        fila.enfileirar(db, EVENTO_VISIBILIDADE_ALTERADA, relato.id)
    return relato


def excluir(db: Session, usuario_id: int, relato_id: int) -> None:
    relato = _buscar_visivel(db, usuario_id, relato_id)
    if not acesso.pode_alterar_relato(usuario_id, relato.autor_id):
        raise AlteracaoNegada
    db.delete(relato)
    db.flush()


def nomes_dos_autores(db: Session, autor_ids: Iterable[int]) -> dict[int, str]:
    """Nomes via servico de identidade; este modulo nao le a tabela de usuarios."""
    return identidade.nomes_por_ids(db, autor_ids)


# --- Funcoes internas de sistema (fase 4: migracao dos JSON) ------------------------------------------------
# Sem `usuario_id` de quem consulta, portanto FORA da politica de visibilidade. Por isso so operam em
# relatos com fonte='migracao' e nenhum router as importa (verificado por teste). Fazem apenas flush.

FONTE_MIGRACAO = "migracao"


class RelatoNaoImportado(Exception):
    """O relato nao existe ou nao tem fonte='migracao'."""


class TransferenciaNegada(Exception):
    """Autor atual nao e de sistema, ou o novo autor nao e uma conta comum ativa."""


def _importado(db: Session, relato_id: int) -> Relato:
    relato = db.get(Relato, relato_id)
    if relato is None or relato.fonte != FONTE_MIGRACAO:
        raise RelatoNaoImportado
    return relato


def criar_importado(
    db: Session,
    autor_id: int,
    titulo: str,
    conteudo: str,
    ocorrido_em: datetime | None,
    metadados: dict | None,
    *,
    instante: datetime,
) -> Relato:
    """Cria relato `privado` com fonte `migracao`; `instante` vale para criado_em e atualizado_em."""
    _exigir_fuso(instante)
    dados = RelatoCriarIn(titulo=titulo, conteudo=conteudo, ocorrido_em=ocorrido_em, metadados=metadados)
    relato = Relato(
        autor_id=autor_id,
        titulo=dados.titulo,
        conteudo=dados.conteudo,
        visibilidade="privado",
        fonte=FONTE_MIGRACAO,
        ocorrido_em=dados.ocorrido_em,
        metadados=dados.metadados,
        criado_em=instante,
        atualizado_em=instante,
    )
    db.add(relato)
    db.flush()
    fila.enfileirar(db, EVENTO_TEXTO_ALTERADO, relato.id)
    return relato


def atualizar_importado(
    db: Session,
    relato_id: int,
    titulo: str,
    conteudo: str,
    ocorrido_em: datetime | None,
    metadados: dict | None,
    *,
    instante: datetime,
) -> Relato:
    """Reescreve o relato migrado; `atualizado_em` recebe exatamente `instante` (sem o onupdate automatico)."""
    _exigir_fuso(instante)
    relato = _importado(db, relato_id)
    dados = RelatoCriarIn(titulo=titulo, conteudo=conteudo, ocorrido_em=ocorrido_em, metadados=metadados)
    relato.titulo = dados.titulo
    relato.conteudo = dados.conteudo
    relato.ocorrido_em = dados.ocorrido_em
    relato.metadados = dados.metadados
    relato.atualizado_em = instante
    flag_modified(relato, "atualizado_em")  # entra no UPDATE mesmo se o valor nao mudou (evita o onupdate)
    db.flush()
    fila.enfileirar(db, EVENTO_TEXTO_ALTERADO, relato.id)  # texto igual termina como sem_mudanca no worker
    return relato


def situacao_importado(db: Session, relato_id: int) -> tuple[bool, int, datetime] | None:
    """(existe, autor_id, atualizado_em) do relato migrado; None se ele nao existe mais."""
    linha = db.execute(
        select(Relato.fonte, Relato.autor_id, Relato.atualizado_em).where(Relato.id == relato_id)
    ).one_or_none()
    if linha is None:
        return None
    if linha.fonte != FONTE_MIGRACAO:
        raise RelatoNaoImportado
    return True, linha.autor_id, linha.atualizado_em


def transferir_do_legado(db: Session, relato_id: int, novo_autor_id: int, *, instante: datetime) -> Relato:
    """Passa um relato migrado de um autor de sistema (legado) para uma conta comum ativa."""
    _exigir_fuso(instante)
    relato = _importado(db, relato_id)
    atual = identidade.obter_por_id(db, relato.autor_id)
    novo = identidade.obter_por_id(db, novo_autor_id)
    if atual is None or not atual.sistema or novo is None or novo.sistema or not novo.ativo:
        raise TransferenciaNegada
    relato.autor_id = novo.id
    relato.atualizado_em = instante  # a reatribuicao nao conta como edicao no Hub
    flag_modified(relato, "atualizado_em")
    db.flush()
    return relato


# --- Funcoes de sistema para indexacao (fase 6) -------------------------------------------------------------
# Uso exclusivo do worker e de comandos; nunca em rota. Sem usuario, portanto FORA da politica de
# visibilidade (o worker e um processo do sistema). Um teste garante que nenhum router as importa.


def texto_para_indexacao(db: Session, relato_id: int) -> tuple[str, str] | None:
    """(titulo, conteudo) do relato, sem filtro de visibilidade; None se ele nao existe.

    Uso exclusivo do worker e de comandos; nunca em rota.
    """
    linha = db.execute(select(Relato.titulo, Relato.conteudo).where(Relato.id == relato_id)).one_or_none()
    return None if linha is None else (linha.titulo, linha.conteudo)


def ids_para_indexacao(db: Session, apos_id: int, limite: int) -> list[int]:
    """Ids de relato em ordem crescente, a partir de `apos_id` (exclusive); paginacao por id.

    Uso exclusivo do worker e de comandos; nunca em rota.
    """
    if limite < 1:
        raise ValueError("limite fora da faixa")
    return list(db.scalars(select(Relato.id).where(Relato.id > apos_id).order_by(Relato.id).limit(limite)))


# --- Funcao de sistema para sugestoes (fase 8) --------------------------------------------------------------
# Uso exclusivo do worker; nunca em rota (um teste garante). Sem usuario que consulta: a elegibilidade e
# calculada no SQL a partir dos autores do par.


def candidatos_para_sugestao(relato_id: int) -> Select:
    """`SELECT relatos.id` dos relatos Y elegiveis a sugestao com o relato `relato_id` (X).

    Y tem autor diferente do de X e pelo menos um dos dois autores ve os dois relatos: o autor de X
    ve Y, ou o autor de Y ve X. A politica de acesso fica no WHERE; nada e filtrado em Python.
    Uso exclusivo do worker e de comandos; nunca em rota.
    """
    x = aliased(Relato)
    autor_de_x_ve_y = acesso.condicao_relato_visivel(
        x.autor_id,
        relato_id_col=Relato.id,
        autor_col=Relato.autor_id,
        visibilidade_col=Relato.visibilidade,
    )
    autor_de_y_ve_x = acesso.condicao_relato_visivel(
        Relato.autor_id,
        relato_id_col=x.id,
        autor_col=x.autor_id,
        visibilidade_col=x.visibilidade,
    )
    return (
        select(Relato.id)
        .select_from(Relato)
        .join(x, x.id == relato_id)
        .where(Relato.autor_id != x.autor_id, or_(autor_de_x_ve_y, autor_de_y_ve_x))
    )


# --- Funcao de sistema para integracao (fase 9) -------------------------------------------------------------
# Uso exclusivo do importador dos JSON; nunca em rota (um teste garante). Sem usuario que consulta, de qualquer
# autor: devolve so as chaves, nunca relatos.

_LOTE_CHAVES = 500


def chaves_externas_existentes(db: Session, chaves: Iterable[str]) -> set[str]:
    """Subconjunto de `chaves` que ja existe em `relatos.chave_externa`, de qualquer autor.

    Chaves fora do padrao (ou longas demais) nao podem existir e nem chegam ao banco, o que evita
    comparar texto nao ASCII com a coluna ascii. Uso exclusivo do importador; nunca em rota.
    """
    candidatas = sorted({c for c in chaves if chave_externa_valida(c)})
    achadas: set[str] = set()
    for i in range(0, len(candidatas), _LOTE_CHAVES):
        lote = candidatas[i : i + _LOTE_CHAVES]
        achadas.update(db.scalars(select(Relato.chave_externa).where(Relato.chave_externa.in_(lote))))
    return achadas
