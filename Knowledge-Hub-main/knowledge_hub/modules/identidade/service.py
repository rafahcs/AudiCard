"""Servico de identidade. Faz apenas flush; o commit e de quem atende a requisicao."""

import hmac
import logging
import unicodedata
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.attributes import set_committed_value
from sqlalchemy.orm import Session

from knowledge_hub.core.config import AuthSettings
from knowledge_hub.core.security import (
    TokenInvalido,
    decodificar_jwt,
    gerar_token_api,
    hash_ficticio,
    hash_senha,
    gerar_codigo_recuperacao,
    hash_codigo_recuperacao,
    hash_token_api,
    precisa_rehash,
    verificar_senha,
)
from knowledge_hub.modules.identidade.models import TokenApi, Usuario

logger = logging.getLogger("knowledge_hub.identidade")

DOMINIO_RESERVADO = "knowledge-hub.invalid"
INTERVALO_ULTIMO_USO = timedelta(minutes=5)
PAPEIS = ("usuario", "admin")


class EmailJaCadastrado(Exception):
    pass


class EmailReservado(Exception):
    pass


class CredenciaisInvalidas(Exception):
    """Unica excecao de autenticacao: inexistente, senha errada, desativado, sem senha ou sistema."""


class NaoAutenticado(Exception):
    """Credencial (JWT ou token de API) recusada, qualquer que seja o motivo."""


class SenhaAtualIncorreta(Exception):
    pass


class SenhaInvalida(Exception):
    """Senha nova fora das regras que dependem do usuario (igual ao e-mail)."""


class LimiteDeTokens(Exception):
    pass


class TokenNaoEncontrado(Exception):
    """Inexistente ou de outro usuario: o chamador nao distingue."""


class UsuarioNaoEncontrado(Exception):
    """Inexistente ou de sistema."""


class OperacaoNegada(Exception):
    """Desativar a si mesmo ou o ultimo administrador ativo."""


class CodigoRecuperacaoInvalido(Exception):
    """Unica excecao da recuperacao: e-mail inexistente, codigo errado ou ausente, conta inativa ou de sistema."""


class SenhaPropriaPeloAdmin(Exception):
    """O admin tentou definir a propria senha pela rota de administracao."""


def normalizar_email(email: str) -> str:
    return email.strip().lower()


def _dominio_reservado(email: str) -> bool:
    dominio = email.rsplit("@", 1)[-1]
    return dominio == DOMINIO_RESERVADO or dominio.endswith("." + DOMINIO_RESERVADO)


def _por_email(db: Session, email: str) -> Usuario | None:
    return db.scalar(select(Usuario).where(Usuario.email == email))


def criar_usuario(
    db: Session, settings: AuthSettings, *, email: str, nome: str, senha: str, papel: str = "usuario"
) -> Usuario:
    """Cria usuario. O papel padrao e "usuario"; so a rota de admin e o CLI passam outro."""
    if papel not in PAPEIS:
        raise ValueError("papel invalido")
    email = normalizar_email(email)
    if _dominio_reservado(email):
        raise EmailReservado
    if _por_email(db, email) is not None:
        raise EmailJaCadastrado
    agora = datetime.now(UTC)
    usuario = Usuario(
        email=email,
        nome=nome.strip(),
        senha_hash=hash_senha(senha, settings),
        papel=papel,
        ativo=True,
        versao_token=0,
        sistema=False,
        senha_alterada_em=agora,
    )
    try:
        with db.begin_nested():
            db.add(usuario)
            db.flush()
    except IntegrityError as exc:  # corrida entre duas requisicoes com o mesmo e-mail
        raise EmailJaCadastrado from exc
    return usuario


def autenticar(db: Session, settings: AuthSettings, *, email: str, senha: str) -> Usuario:
    usuario = _por_email(db, normalizar_email(email))
    hash_guardado = usuario.senha_hash if usuario is not None else None
    # Argon2 roda sempre, com hash fictício quando nao ha hash, para igualar o tempo.
    confere = verificar_senha(senha, hash_guardado or hash_ficticio(settings), settings)
    if usuario is None or hash_guardado is None or not confere or not usuario.ativo or usuario.sistema:
        logger.info("login_falha")
        raise CredenciaisInvalidas
    usuario.ultimo_login_em = datetime.now(UTC)
    if precisa_rehash(hash_guardado, settings):
        usuario.senha_hash = hash_senha(senha, settings)
    db.flush()
    logger.info("login_ok usuario_id=%s", usuario.id)
    return usuario


def resolver_jwt(db: Session, settings: AuthSettings, credencial: str) -> Usuario:
    try:
        claims = decodificar_jwt(credencial, settings)
        usuario = db.get(Usuario, int(claims["sub"]))
    except (TokenInvalido, ValueError) as exc:
        logger.info("jwt_recusado motivo=invalido")
        raise NaoAutenticado from exc
    if usuario is None or not usuario.ativo or usuario.sistema or usuario.versao_token != claims["tv"]:
        logger.info("jwt_recusado motivo=usuario")
        raise NaoAutenticado
    return usuario


def _agora(agora: datetime | None) -> datetime:
    return agora if agora is not None else datetime.now(UTC)


def _recusar_token_api(motivo: str) -> NaoAutenticado:
    logger.info("token_api_recusado motivo=%s", motivo)  # so o codigo, nunca a credencial
    return NaoAutenticado()


def resolver_token_api(
    db: Session, credencial: str, agora: datetime | None = None
) -> tuple[Usuario, TokenApi, bool]:
    """Valida o token de API. Devolve (dono, token, precisa_commit).

    `precisa_commit` e True quando o UPDATE de `ultimo_uso_em` foi executado (no maximo a cada 5
    minutos); o chamador (a dependencia) confirma na hora. Qualquer falha levanta `NaoAutenticado`.
    """
    agora = _agora(agora)
    hash_recebido = hash_token_api(credencial)
    linha = db.execute(
        select(TokenApi, Usuario)
        .join(Usuario, Usuario.id == TokenApi.usuario_id)
        .where(TokenApi.token_hash == hash_recebido)
    ).first()
    if linha is None:
        raise _recusar_token_api("token_desconhecido")
    token, dono = linha
    if not hmac.compare_digest(bytes(token.token_hash), hash_recebido):
        raise _recusar_token_api("token_desconhecido")
    if token.revogado_em is not None:
        raise _recusar_token_api("token_revogado")
    if token.expira_em is not None and token.expira_em <= agora:
        raise _recusar_token_api("token_expirado")
    if not dono.ativo:
        raise _recusar_token_api("usuario_inativo")
    if dono.sistema:
        raise _recusar_token_api("usuario_sistema")
    # Uso recente: nenhum UPDATE. No InnoDB ele travaria a linha do token ate o fim da requisicao mesmo
    # sem alterar nada, e uma requisicao lenta bloquearia as outras com o mesmo token.
    if token.ultimo_uso_em is not None and token.ultimo_uso_em > agora - INTERVALO_ULTIMO_USO:
        return dono, token, False
    # UPDATE condicional: atomico mesmo com requisicoes simultaneas do mesmo token.
    gravou = db.execute(
        update(TokenApi)
        .where(
            TokenApi.id == token.id,
            or_(TokenApi.ultimo_uso_em.is_(None), TokenApi.ultimo_uso_em <= agora - INTERVALO_ULTIMO_USO),
        )
        .values(ultimo_uso_em=agora)
        .execution_options(synchronize_session=False)
    ).rowcount > 0
    if gravou:
        set_committed_value(token, "ultimo_uso_em", agora)
    return dono, token, True  # mesmo sem alterar nada, o commit solta a trava


def obter_por_id(db: Session, usuario_id: int) -> Usuario | None:
    return db.get(Usuario, usuario_id)


def nomes_por_ids(db: Session, ids: Iterable[int]) -> dict[int, str]:
    """Nomes de exibicao (nunca e-mail) em uma unica consulta. Usado por outros modulos."""
    unicos = set(ids)
    if not unicos:
        return {}
    linhas = db.execute(select(Usuario.id, Usuario.nome).where(Usuario.id.in_(unicos)))
    return {linha.id: linha.nome for linha in linhas}


def id_por_email(db: Session, email: str) -> int | None:
    """Id do usuario ativo (nao-sistema) com esse e-mail; None se nao houver. Usado por outros modulos."""
    return db.scalar(
        select(Usuario.id).where(
            Usuario.email == normalizar_email(email), Usuario.ativo.is_(True), Usuario.sistema.is_(False)
        )
    )


EMAIL_LEGADO = f"legado@{DOMINIO_RESERVADO}"
NOME_LEGADO = "Legado (sem autor identificado)"


class LegadoInvalido(Exception):
    """Ja existe uma linha com o e-mail reservado do legado que nao e de sistema."""


def obter_ou_criar_usuario_legado(db: Session) -> Usuario:
    """Usuario de sistema (sem senha, nunca autentica) dono dos relatos migrados sem autor identificado."""
    existente = _por_email(db, EMAIL_LEGADO)
    if existente is not None:
        if not existente.sistema or existente.senha_hash is not None:
            raise LegadoInvalido
        return existente
    usuario = Usuario(
        email=EMAIL_LEGADO,
        nome=NOME_LEGADO,
        senha_hash=None,
        papel="usuario",
        ativo=True,
        versao_token=0,
        sistema=True,
    )
    try:
        with db.begin_nested():
            db.add(usuario)
            db.flush()
    except IntegrityError:  # corrida: outro processo criou primeiro
        existente = _por_email(db, EMAIL_LEGADO)
        if existente is None or not existente.sistema:
            raise LegadoInvalido from None
        return existente
    return usuario


def id_legado(db: Session) -> int | None:
    """Id do usuario legado se ele ja existe (sem cria-lo). Usado pela migracao."""
    return db.scalar(select(Usuario.id).where(Usuario.email == EMAIL_LEGADO, Usuario.sistema.is_(True)))


def listar_usuarios(db: Session) -> list[Usuario]:
    """Usuarios reais (sem os de sistema), por id crescente."""
    return list(db.scalars(select(Usuario).where(Usuario.sistema.is_(False)).order_by(Usuario.id)))


def definir_ativo(db: Session, *, ator_id: int, usuario_id: int, ativo: bool) -> Usuario:
    """Ativa ou desativa um usuario. Desativar incrementa `versao_token` (derruba os JWT).

    Para nao deixar o sistema sem admin mesmo com duas desativacoes simultaneas, a desativacao trava
    (FOR UPDATE, em ordem de id) as linhas dos admins ativos antes de contar.
    """
    if not ativo:
        admins = list(
            db.scalars(
                select(Usuario)
                .where(Usuario.papel == "admin", Usuario.ativo.is_(True), Usuario.sistema.is_(False))
                .order_by(Usuario.id)
                .with_for_update().execution_options(populate_existing=True)
            )
        )
        alvo = next((a for a in admins if a.id == usuario_id), None)
        if alvo is None:
            alvo = db.scalar(select(Usuario).where(Usuario.id == usuario_id).with_for_update().execution_options(populate_existing=True))
        if alvo is None or alvo.sistema:
            raise UsuarioNaoEncontrado
        if alvo.id == ator_id:
            raise OperacaoNegada
        if alvo.papel == "admin" and alvo.ativo and len(admins) <= 1:
            raise OperacaoNegada
        if alvo.ativo:
            alvo.ativo = False
            alvo.versao_token += 1
    else:
        alvo = db.scalar(select(Usuario).where(Usuario.id == usuario_id).with_for_update().execution_options(populate_existing=True))
        if alvo is None or alvo.sistema:
            raise UsuarioNaoEncontrado
        alvo.ativo = True
    db.flush()
    logger.info("usuario_ativo_alterado usuario_id=%s ativo=%s por=%s", alvo.id, ativo, ator_id)
    return alvo


def trocar_senha(
    db: Session, settings: AuthSettings, *, usuario_id: int, senha_atual: str, senha_nova: str
) -> Usuario:
    """Troca a senha. Incrementa `versao_token`: todos os JWT caem; tokens de API continuam."""
    usuario = db.scalar(select(Usuario).where(Usuario.id == usuario_id).with_for_update().execution_options(populate_existing=True))
    if usuario is None or usuario.sistema or usuario.senha_hash is None:
        raise SenhaAtualIncorreta
    if not verificar_senha(senha_atual, usuario.senha_hash, settings):
        raise SenhaAtualIncorreta
    if unicodedata.normalize("NFKC", senha_nova).casefold() == usuario.email.casefold():
        raise SenhaInvalida
    usuario.senha_hash = hash_senha(senha_nova, settings)
    usuario.versao_token += 1
    usuario.senha_alterada_em = datetime.now(UTC)
    db.flush()
    logger.info("senha_trocada usuario_id=%s", usuario.id)
    return usuario


def criar_token_api(
    db: Session,
    settings: AuthSettings,
    *,
    usuario_id: int,
    nome: str,
    expira_em: datetime | None = None,
    agora: datetime | None = None,
) -> tuple[TokenApi, str]:
    """Cria o token. Devolve (linha, token em claro); o token em claro nao e guardado em lugar nenhum.

    Trava a linha do dono (FOR UPDATE) antes de contar os tokens ativos (nao revogados e nao
    expirados), para que criacoes simultaneas respeitem o limite.
    """
    agora = _agora(agora)
    dono = db.scalar(select(Usuario).where(Usuario.id == usuario_id).with_for_update().execution_options(populate_existing=True))
    if dono is None:
        raise UsuarioNaoEncontrado
    ativos = db.scalar(
        select(func.count())
        .select_from(TokenApi)
        .where(
            TokenApi.usuario_id == usuario_id,
            TokenApi.revogado_em.is_(None),
            or_(TokenApi.expira_em.is_(None), TokenApi.expira_em > agora),
        )
    )
    if ativos >= settings.tokens_api_max_ativos:
        raise LimiteDeTokens
    token, prefixo, hash_ = gerar_token_api()
    linha = TokenApi(
        usuario_id=usuario_id, nome=nome.strip(), prefixo=prefixo, token_hash=hash_, criado_em=agora, expira_em=expira_em
    )
    db.add(linha)
    db.flush()
    logger.info("token_api_criado usuario_id=%s token_api_id=%s", usuario_id, linha.id)
    return linha, token


def listar_tokens_api(db: Session, usuario_id: int) -> list[TokenApi]:
    return list(db.scalars(select(TokenApi).where(TokenApi.usuario_id == usuario_id).order_by(TokenApi.id.desc())))


def revogar_token_api(db: Session, *, usuario_id: int, token_id: int, agora: datetime | None = None) -> None:
    """Revogacao logica. Token de outro usuario e inexistente dao o mesmo erro; ja revogado e no-op."""
    token = db.scalar(
        select(TokenApi).where(TokenApi.id == token_id, TokenApi.usuario_id == usuario_id).with_for_update().execution_options(populate_existing=True)
    )
    if token is None:
        raise TokenNaoEncontrado
    if token.revogado_em is None:
        token.revogado_em = _agora(agora)
        db.flush()
        logger.info("token_api_revogado usuario_id=%s token_api_id=%s", usuario_id, token.id)


def _travar(db: Session, usuario_id: int) -> Usuario | None:
    return db.scalar(
        select(Usuario).where(Usuario.id == usuario_id).with_for_update().execution_options(populate_existing=True)
    )


def _gravar_codigo(usuario: Usuario) -> str:
    codigo, hash_ = gerar_codigo_recuperacao()
    usuario.codigo_recuperacao_hash = hash_
    usuario.codigo_recuperacao_gerado_em = datetime.now(UTC)
    return codigo


def gerar_codigo_recuperacao_do_cadastro(db: Session, usuario: Usuario) -> str:
    """Gera o primeiro codigo de um usuario recem-criado. Devolve o codigo em claro (unica vez)."""
    codigo = _gravar_codigo(usuario)
    db.flush()
    logger.info("codigo_recuperacao_gerado usuario_id=%s origem=cadastro", usuario.id)
    return codigo


def gerar_codigo_recuperacao_da_conta(
    db: Session, settings: AuthSettings, *, usuario_id: int, senha_atual: str
) -> str:
    """Gera outro codigo (o anterior deixa de valer) depois de conferir a senha atual."""
    usuario = _travar(db, usuario_id)
    if usuario is None or usuario.sistema or usuario.senha_hash is None:
        raise SenhaAtualIncorreta
    if not verificar_senha(senha_atual, usuario.senha_hash, settings):
        raise SenhaAtualIncorreta
    codigo = _gravar_codigo(usuario)
    db.flush()
    logger.info("codigo_recuperacao_gerado usuario_id=%s origem=conta", usuario.id)
    return codigo


def recuperar_senha(
    db: Session, settings: AuthSettings, *, email: str, codigo: str, senha_nova: str
) -> str:
    """Troca a senha com o codigo de recuperacao e devolve o codigo novo (o usado deixa de valer).

    Todas as recusas levantam `CodigoRecuperacaoInvalido`. O Argon2 da senha nova roda antes de qualquer
    consulta, em todos os caminhos, para o tempo nao revelar se o e-mail existe. A linha do usuario e
    travada (FOR UPDATE): de duas recuperacoes simultaneas com o mesmo codigo, so uma passa.
    """
    novo_hash = hash_senha(senha_nova, settings)
    recebido = hash_codigo_recuperacao(codigo)
    usuario_id = db.scalar(select(Usuario.id).where(Usuario.email == normalizar_email(email)))
    usuario = _travar(db, usuario_id) if usuario_id is not None else None
    guardado = usuario.codigo_recuperacao_hash if usuario is not None else None
    confere = hmac.compare_digest(bytes(guardado) if guardado is not None else bytes(32), recebido)
    if usuario is None or guardado is None or not confere or not usuario.ativo or usuario.sistema:
        logger.info("recuperacao_recusada")
        raise CodigoRecuperacaoInvalido
    usuario.senha_hash = novo_hash
    usuario.senha_alterada_em = datetime.now(UTC)
    usuario.versao_token += 1
    novo_codigo = _gravar_codigo(usuario)
    db.flush()
    logger.info("senha_recuperada usuario_id=%s", usuario.id)
    return novo_codigo


def definir_senha_por_admin(
    db: Session, settings: AuthSettings, *, ator_id: int, usuario_id: int, senha_nova: str
) -> Usuario:
    """O admin define a senha de outra conta. Derruba os JWT dela; codigo de recuperacao e tokens de API ficam."""
    if usuario_id == ator_id:
        raise SenhaPropriaPeloAdmin
    usuario = _travar(db, usuario_id)
    if usuario is None or usuario.sistema:
        raise UsuarioNaoEncontrado
    if unicodedata.normalize("NFKC", senha_nova).casefold() == usuario.email.casefold():
        raise SenhaInvalida
    usuario.senha_hash = hash_senha(senha_nova, settings)
    usuario.senha_alterada_em = datetime.now(UTC)
    usuario.versao_token += 1
    db.flush()
    logger.info("senha_definida_por_admin usuario_id=%s por=%s", usuario.id, ator_id)
    return usuario
