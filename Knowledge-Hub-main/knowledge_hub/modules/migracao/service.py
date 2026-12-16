"""Migracao dos JSON do Audio-Transcriber (fase 4).

Regra 10: a pasta de origem e SO LIDA (open em "rb"); nada aqui escreve, remove ou renomeia arquivos.
O servico faz apenas flush; quem comita (ou desfaz, no --dry-run) e o comando.
O relatorio nunca leva texto de relato, URL, resposta_dev nem e-mail.
"""

import hashlib
import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from knowledge_hub.modules.identidade import service as identidade
from knowledge_hub.modules.migracao.models import ImportacaoJson
from knowledge_hub.modules.relatos import service as relatos
from knowledge_hub.modules.relatos.schemas import (
    CONTEUDO_MAX,
    METADADOS_TEXTO_MAX,
    RelatoCriarIn,
)

logger = logging.getLogger("knowledge_hub.migracao")

ORIGEM = "audio-transcriber"
TAMANHO_MAX_ARQUIVO = 1_000_000  # 1 MB
TITULO_MAX_MIGRACAO = 80
FUSO_PADRAO = "-03:00"

ACOES = (
    "importar", "sem_mudanca", "atualizar", "conflito", "excluido_no_hub", "reatribuir", "recusado", "ja_integrado",
)
_CHAVES_TEXTO = ("relato", "relator", "data", "status", "prioridade", "origem")
_CHAVES_NULAVEIS = ("url", "resposta_dev")
_CHAVES = _CHAVES_TEXTO + _CHAVES_NULAVEIS
_METADADOS_TEXTO = ("status", "prioridade", "origem", "url", "resposta_dev")


class MapaInvalido(Exception):
    """Mapa ilegivel ou com nomes que colidem."""


class ContasFaltando(Exception):
    def __init__(self, relatores: list[str]):
        super().__init__("contas do mapa inexistentes")
        self.relatores = relatores


class FusoInvalido(Exception):
    pass


def parse_fuso(texto: str) -> timezone:
    """'+HH:MM' ou '-HH:MM' (fixo, sem dependencia de tzdata)."""
    t = texto.strip()
    if len(t) != 6 or t[0] not in "+-" or t[3] != ":" or not (t[1:3] + t[4:6]).isdigit():
        raise FusoInvalido
    horas, minutos = int(t[1:3]), int(t[4:6])
    if horas > 14 or minutos > 59:
        raise FusoInvalido
    delta = timedelta(hours=horas, minutes=minutos)
    return timezone(-delta if t[0] == "-" else delta)


# --- leitura da pasta (somente leitura) -------------------------------------------------------------------

def _sha256(caminho: Path) -> bytes:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(65536), b""):
            h.update(bloco)
    return h.digest()


def inventariar(pasta: Path) -> list[Path]:
    """`*.json` regulares da pasta, sem subpastas nem links simbolicos, em ordem de nome."""
    return sorted(
        (p for p in pasta.iterdir() if p.suffix == ".json" and p.is_file() and not p.is_symlink()),
        key=lambda p: p.name,
    )


def checksums(pasta: Path) -> dict[str, bytes]:
    return {p.name: _sha256(p) for p in inventariar(pasta)}


@dataclass
class Arquivo:
    nome: str
    sha256: bytes
    motivo_recusa: str | None = None
    relator: str | None = None
    titulo: str = ""
    conteudo: str = ""
    ocorrido_em: datetime | None = None
    metadados: dict[str, Any] = field(default_factory=dict)
    extras: int = 0


def titulo_de(texto: str) -> str:
    """Primeiros 80 caracteres, cortados no ultimo espaco, com reticencias quando cortado (M4)."""
    t = " ".join(texto.split())
    if len(t) <= TITULO_MAX_MIGRACAO:
        return t
    corte = t[:TITULO_MAX_MIGRACAO]
    if t[TITULO_MAX_MIGRACAO] != " ":
        i = corte.rfind(" ")
        if i > 0:
            corte = corte[:i]
    return corte.rstrip() + "…"


def _ler(caminho: Path, fuso: timezone) -> Arquivo:
    nome = caminho.name
    try:
        tamanho = caminho.stat().st_size
        sha = _sha256(caminho)
    except OSError:
        return Arquivo(nome, b"\x00" * 32, "arquivo ilegivel")
    arq = Arquivo(nome, sha)
    if tamanho > TAMANHO_MAX_ARQUIVO:
        arq.motivo_recusa = "arquivo acima de 1 MB"
        return arq
    try:
        with open(caminho, "rb") as f:
            obj = json.loads(f.read().decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        arq.motivo_recusa = "JSON invalido ou fora de UTF-8"
        return arq
    if not isinstance(obj, dict):
        arq.motivo_recusa = "o JSON nao e um objeto"
        return arq
    for chave in _CHAVES:
        if chave not in obj:
            arq.motivo_recusa = f"chave ausente: {chave}"
            return arq
    for chave in _CHAVES_TEXTO:
        if not isinstance(obj[chave], str):
            arq.motivo_recusa = f"tipo invalido: {chave}"
            return arq
    for chave in _CHAVES_NULAVEIS:
        if obj[chave] is not None and not isinstance(obj[chave], str):
            arq.motivo_recusa = f"tipo invalido: {chave}"
            return arq
    arq.extras = len(set(obj) - set(_CHAVES))
    conteudo = obj["relato"].strip()
    relator = obj["relator"].strip()
    if not conteudo:
        arq.motivo_recusa = "relato vazio"
        return arq
    if not relator:
        arq.motivo_recusa = "relator vazio"
        return arq
    if len(conteudo) > CONTEUDO_MAX:
        arq.motivo_recusa = "relato acima do limite de tamanho"
        return arq
    try:
        data = datetime.fromisoformat(obj["data"].strip())
    except ValueError:
        arq.motivo_recusa = "data invalida"
        return arq
    if data.tzinfo is None:
        data = data.replace(tzinfo=fuso)
    metadados: dict[str, Any] = {"relator": relator, "arquivo": nome}
    for chave in _METADADOS_TEXTO:
        valor = obj[chave]
        if isinstance(valor, str) and len(valor) > METADADOS_TEXTO_MAX:
            arq.motivo_recusa = f"campo acima do limite de tamanho: {chave}"
            return arq
        metadados[chave] = valor
    try:
        RelatoCriarIn(titulo=titulo_de(conteudo), conteudo=conteudo, ocorrido_em=data, metadados=metadados)
    except ValidationError:
        arq.motivo_recusa = "campos fora dos limites aceitos"
        return arq
    arq.relator, arq.titulo, arq.conteudo = relator, titulo_de(conteudo), conteudo
    arq.ocorrido_em = data
    arq.metadados = metadados
    return arq


# --- mapa relator -> conta ---------------------------------------------------------------------------------

def _chave_nome(nome: str) -> str:
    return nome.strip().casefold()


def carregar_mapa(caminho: Path | None) -> tuple[dict[str, str], bool]:
    """(mapa {nome normalizado: e-mail}, presente). Mapa ausente e permitido (tudo vai ao legado)."""
    if caminho is None or not caminho.is_file():
        return {}, False
    try:
        with open(caminho, "rb") as f:
            obj = json.loads(f.read().decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        raise MapaInvalido("mapa ilegivel") from None
    rel = obj.get("relatores") if isinstance(obj, dict) else None
    if not isinstance(rel, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in rel.items()):
        raise MapaInvalido("estrutura invalida: esperado {\"relatores\": {nome: e-mail}}")
    mapa: dict[str, str] = {}
    for nome, email in rel.items():
        chave = _chave_nome(nome)
        if not chave or not email.strip():
            raise MapaInvalido("entrada vazia no mapa")
        if chave in mapa:
            raise MapaInvalido("dois nomes do mapa colidem apos a normalizacao")
        mapa[chave] = email
    return mapa, True


def _resolver_contas(db: Session, mapa: dict[str, str], nomes_originais: dict[str, str]) -> dict[str, int]:
    """{nome normalizado: usuario_id}. Falta de conta aborta (M2); a lista leva nomes de relator, nao e-mails."""
    contas: dict[str, int] = {}
    faltando: list[str] = []
    for chave, email in mapa.items():
        uid = identidade.id_por_email(db, email)
        if uid is None:
            faltando.append(nomes_originais[chave])
        else:
            contas[chave] = uid
    if faltando:
        raise ContasFaltando(sorted(faltando))
    return contas


# --- execucao ----------------------------------------------------------------------------------------------

def executar(
    db: Session,
    pasta: Path,
    mapa_caminho: Path | None,
    fuso: timezone,
    *,
    agora: datetime | None = None,
) -> dict[str, Any]:
    """Planeja e grava (flush) tudo na sessao recebida; NAO comita. Devolve o relatorio (dict)."""
    agora = agora or datetime.now(UTC)
    antes = checksums(pasta)
    arquivos = [_ler(p, fuso) for p in inventariar(pasta)]

    mapa, mapa_presente = carregar_mapa(mapa_caminho)
    nomes_originais = _nomes_do_mapa(mapa_caminho) if mapa_presente else {}
    contas = _resolver_contas(db, mapa, nomes_originais)  # aborta antes de gravar

    existentes = {
        i.arquivo: i for i in db.scalars(select(ImportacaoJson).where(ImportacaoJson.origem == ORIGEM))
    }
    # Arquivos ainda nao importados cujo relato ja foi enviado pela API (fase 9): chave `<origem>:<arquivo>`.
    chaves = {f"{ORIGEM}:{a.nome}": a.nome for a in arquivos if a.motivo_recusa is None and a.nome not in existentes}
    integrados = {chaves[c] for c in relatos.chaves_externas_existentes(db, chaves)}
    legado_cache: list[int] = []

    def legado_id() -> int:
        if not legado_cache:
            legado_cache.append(identidade.obter_ou_criar_usuario_legado(db).id)
        return legado_cache[0]

    acoes: dict[str, list[dict[str, Any]]] = {a: [] for a in ACOES}
    nao_mapeados: dict[str, int] = {}
    divergencias: list[str] = []
    extras = 0
    legado_existente = identidade.id_legado(db)

    for arq in arquivos:
        if arq.motivo_recusa is not None:
            acoes["recusado"].append({"arquivo": arq.nome, "motivo": arq.motivo_recusa})
            continue
        extras += arq.extras
        if arq.nome in integrados:
            acoes["ja_integrado"].append({"arquivo": arq.nome})
            continue
        conta = contas.get(_chave_nome(arq.relator))
        if conta is None:
            nao_mapeados[arq.relator] = nao_mapeados.get(arq.relator, 0) + 1
        reg = existentes.get(arq.nome)

        if reg is None:
            rel = relatos.criar_importado(
                db, conta if conta is not None else legado_id(),
                arq.titulo, arq.conteudo, arq.ocorrido_em, arq.metadados, instante=agora,
            )
            db.add(ImportacaoJson(
                origem=ORIGEM, arquivo=arq.nome, sha256=arq.sha256, relato_id=rel.id,
                importado_em=agora, sincronizado_em=agora,
            ))
            acoes["importar"].append({"arquivo": arq.nome, "relato_id": rel.id})
            continue

        situacao = relatos.situacao_importado(db, reg.relato_id) if reg.relato_id is not None else None
        if situacao is None:
            acoes["excluido_no_hub"].append({"arquivo": arq.nome})
            continue
        _, autor_id, atualizado_em = situacao

        if reg.sha256 != arq.sha256:
            if atualizado_em <= reg.sincronizado_em:
                relatos.atualizar_importado(
                    db, reg.relato_id, arq.titulo, arq.conteudo, arq.ocorrido_em, arq.metadados, instante=agora
                )
                reg.sha256 = arq.sha256
                reg.sincronizado_em = agora
                acoes["atualizar"].append({"arquivo": arq.nome, "relato_id": reg.relato_id})
            else:
                acoes["conflito"].append(
                    {"arquivo": arq.nome, "relato_id": reg.relato_id, "motivo": "relato editado no Hub apos a ultima sincronizacao"}
                )
            continue

        if legado_existente is not None and autor_id == legado_existente and conta is not None:
            # preserva atualizado_em: a reatribuicao nao e edicao e nao pode mascarar conflito futuro
            relatos.transferir_do_legado(db, reg.relato_id, conta, instante=atualizado_em)
            acoes["reatribuir"].append({"arquivo": arq.nome, "relato_id": reg.relato_id})
            continue
        if conta is not None and autor_id != conta and autor_id != legado_existente:
            divergencias.append(arq.nome)
        acoes["sem_mudanca"].append({"arquivo": arq.nome, "relato_id": reg.relato_id})

    db.flush()
    depois = checksums(pasta)
    divergentes = sorted(n for n in set(antes) | set(depois) if antes.get(n) != depois.get(n))

    avisos: list[str] = []
    if not mapa_presente:
        avisos.append("mapa de relatores ausente: todos os relatos vao para o usuario legado")
    if divergencias:
        avisos.append("o mapa atual diverge do dono atual de relatos ja atribuidos; nenhum dono foi alterado")
    return {
        "arquivos_lidos": len(arquivos),
        "contagem": {a: len(v) for a, v in acoes.items()},
        "acoes": {a: v for a, v in acoes.items() if a != "sem_mudanca"},
        "relatores_nao_mapeados": [{"relator": n, "arquivos": q} for n, q in sorted(nao_mapeados.items())],
        "mapa_diverge_do_dono": divergencias,
        "chaves_extras_ignoradas": extras,
        "avisos": avisos,
        "checksums": {
            "conferidos": len(antes),
            "iguais": not divergentes,
            "divergentes": divergentes,
        },
    }


def _nomes_do_mapa(caminho: Path | None) -> dict[str, str]:
    """{nome normalizado: nome como escrito no mapa}, para mensagens (ja validado por carregar_mapa)."""
    with open(caminho, "rb") as f:
        rel = json.loads(f.read().decode("utf-8"))["relatores"]
    return {_chave_nome(n): n for n in rel}
