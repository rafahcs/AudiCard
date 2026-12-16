import logging

from fastapi import APIRouter, Depends, HTTPException, Path, Response
from sqlalchemy.orm import Session

from knowledge_hub.core.config import AuthSettings, get_auth_settings
from knowledge_hub.core.db import get_db
from knowledge_hub.core.security import criar_jwt
from knowledge_hub.modules.identidade import service
from knowledge_hub.modules.identidade.deps import (
    UsuarioAutenticado,
    exigir_admin,
    usuario_atual,
    usuario_atual_jwt,
)
from knowledge_hub.modules.identidade.schemas import (
    CadastroIn,
    CodigoRecuperacaoGerarIn,
    CodigoRecuperacaoOut,
    LoginIn,
    RecuperarSenhaIn,
    SenhaDefinirIn,
    SenhaTrocarIn,
    TokenApiCriadoOut,
    TokenApiCriarIn,
    TokenApiOut,
    TokenOut,
    UsuarioAtivoIn,
    UsuarioCadastradoOut,
    UsuarioCriarIn,
    UsuarioMeOut,
    UsuarioOut,
)

CREDENCIAIS_INVALIDAS = "Credenciais inválidas."
EMAIL_JA_CADASTRADO = "E-mail já cadastrado."
CADASTRO_DESATIVADO = "Cadastro desativado."
SENHA_ATUAL_INCORRETA = "Senha atual incorreta."
NAO_ENCONTRADO = "Não encontrado."
LIMITE_DE_TOKENS = "Limite de tokens de API ativos atingido."
OPERACAO_NEGADA = "Operação não permitida."
REQUISICAO_INVALIDA = "Requisição inválida."
RECUPERACAO_INVALIDA = "E-mail ou código de recuperação inválido."
SENHA_PROPRIA = "Use a troca de senha da sua conta."

logger = logging.getLogger("knowledge_hub.identidade")

router = APIRouter(prefix="/api/v1")


@router.post("/auth/cadastro", response_model=UsuarioCadastradoOut, status_code=201)
def cadastrar(
    dados: CadastroIn,
    response: Response,
    db: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> UsuarioCadastradoOut:
    response.headers["Cache-Control"] = "no-store"
    if not settings.cadastro_aberto:
        raise HTTPException(status_code=403, detail=CADASTRO_DESATIVADO)
    try:
        usuario = service.criar_usuario(
            db, settings, email=dados.email, nome=dados.nome, senha=dados.senha.get_secret_value()
        )
    except service.EmailJaCadastrado:
        raise HTTPException(status_code=409, detail=EMAIL_JA_CADASTRADO) from None
    except service.EmailReservado:
        raise HTTPException(status_code=422, detail="Requisição inválida.") from None
    codigo = service.gerar_codigo_recuperacao_do_cadastro(db, usuario)
    db.commit()
    return UsuarioCadastradoOut(**UsuarioOut.model_validate(usuario).model_dump(), codigo_recuperacao=codigo)


@router.post("/auth/recuperar-senha", response_model=CodigoRecuperacaoOut)
def recuperar_senha(
    dados: RecuperarSenhaIn,
    response: Response,
    db: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> CodigoRecuperacaoOut:
    response.headers["Cache-Control"] = "no-store"
    try:
        codigo = service.recuperar_senha(
            db,
            settings,
            email=dados.email,
            codigo=dados.codigo.get_secret_value(),
            senha_nova=dados.senha_nova.get_secret_value(),
        )
    except service.CodigoRecuperacaoInvalido:
        raise HTTPException(
            status_code=400, detail=RECUPERACAO_INVALIDA, headers={"Cache-Control": "no-store"}
        ) from None
    db.commit()
    return CodigoRecuperacaoOut(codigo_recuperacao=codigo)


@router.post("/auth/login", response_model=TokenOut)
def login(
    dados: LoginIn,
    response: Response,
    db: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> TokenOut:
    response.headers["Cache-Control"] = "no-store"
    try:
        usuario = service.autenticar(
            db, settings, email=dados.email, senha=dados.senha.get_secret_value()
        )
    except service.CredenciaisInvalidas:
        raise HTTPException(
            status_code=401,
            detail=CREDENCIAIS_INVALIDAS,
            headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"},
        ) from None
    db.commit()  # ultimo_login_em e eventual rehash
    token, expires_in = criar_jwt(usuario.id, usuario.versao_token, settings)
    return TokenOut(access_token=token, token_type="bearer", expires_in=expires_in)


@router.get("/usuarios/me", response_model=UsuarioMeOut)
def me(
    atual: UsuarioAutenticado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> UsuarioMeOut:
    usuario = service.obter_por_id(db, atual.id)
    if usuario is None:  # removido entre a autenticacao e a leitura
        raise HTTPException(status_code=401, detail="Não autenticado.", headers={"WWW-Authenticate": "Bearer"})
    return UsuarioMeOut(
        **UsuarioOut.model_validate(usuario).model_dump(),
        tem_codigo_recuperacao=usuario.codigo_recuperacao_hash is not None,
    )


@router.post("/usuarios/me/codigo-recuperacao", response_model=CodigoRecuperacaoOut)
def gerar_codigo_recuperacao(
    dados: CodigoRecuperacaoGerarIn,
    response: Response,
    atual: UsuarioAutenticado = Depends(usuario_atual_jwt),
    db: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> CodigoRecuperacaoOut:
    response.headers["Cache-Control"] = "no-store"
    try:
        codigo = service.gerar_codigo_recuperacao_da_conta(
            db, settings, usuario_id=atual.id, senha_atual=dados.senha_atual.get_secret_value()
        )
    except service.SenhaAtualIncorreta:
        raise HTTPException(
            status_code=400, detail=SENHA_ATUAL_INCORRETA, headers={"Cache-Control": "no-store"}
        ) from None
    db.commit()
    return CodigoRecuperacaoOut(codigo_recuperacao=codigo)


@router.post("/usuarios/me/senha", status_code=204)
def trocar_senha(
    dados: SenhaTrocarIn,
    atual: UsuarioAutenticado = Depends(usuario_atual_jwt),
    db: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> Response:
    try:
        service.trocar_senha(
            db,
            settings,
            usuario_id=atual.id,
            senha_atual=dados.senha_atual.get_secret_value(),
            senha_nova=dados.senha_nova.get_secret_value(),
        )
    except service.SenhaAtualIncorreta:
        raise HTTPException(status_code=400, detail=SENHA_ATUAL_INCORRETA) from None
    except service.SenhaInvalida:
        raise HTTPException(status_code=422, detail=REQUISICAO_INVALIDA) from None
    db.commit()
    return Response(status_code=204)


@router.post("/tokens-api", response_model=TokenApiCriadoOut, status_code=201)
def criar_token_api(
    dados: TokenApiCriarIn,
    response: Response,
    atual: UsuarioAutenticado = Depends(usuario_atual_jwt),
    db: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> TokenApiCriadoOut:
    response.headers["Cache-Control"] = "no-store"
    try:
        linha, token = service.criar_token_api(
            db, settings, usuario_id=atual.id, nome=dados.nome, expira_em=dados.expira_em
        )
    except service.LimiteDeTokens:
        raise HTTPException(status_code=409, detail=LIMITE_DE_TOKENS) from None
    db.commit()
    return TokenApiCriadoOut(**TokenApiOut.model_validate(linha).model_dump(), token=token)


@router.get("/tokens-api", response_model=list[TokenApiOut])
def listar_tokens_api(
    atual: UsuarioAutenticado = Depends(usuario_atual), db: Session = Depends(get_db)
) -> list[TokenApiOut]:
    return [TokenApiOut.model_validate(t) for t in service.listar_tokens_api(db, atual.id)]


@router.delete("/tokens-api/{token_id}", status_code=204)
def revogar_token_api(
    token_id: int = Path(ge=1),
    atual: UsuarioAutenticado = Depends(usuario_atual_jwt),
    db: Session = Depends(get_db),
) -> Response:
    try:
        service.revogar_token_api(db, usuario_id=atual.id, token_id=token_id)
    except service.TokenNaoEncontrado:
        raise HTTPException(status_code=404, detail=NAO_ENCONTRADO) from None
    db.commit()
    return Response(status_code=204)


@router.post("/usuarios", response_model=UsuarioOut, status_code=201)
def criar_usuario(
    dados: UsuarioCriarIn,
    admin: UsuarioAutenticado = Depends(exigir_admin),
    db: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> UsuarioOut:
    try:
        usuario = service.criar_usuario(
            db,
            settings,
            email=dados.email,
            nome=dados.nome,
            senha=dados.senha.get_secret_value(),
            papel=dados.papel,
        )
    except service.EmailJaCadastrado:
        raise HTTPException(status_code=409, detail=EMAIL_JA_CADASTRADO) from None
    except service.EmailReservado:
        raise HTTPException(status_code=422, detail=REQUISICAO_INVALIDA) from None
    db.commit()
    logger.info("usuario_criado usuario_id=%s papel=%s por=%s", usuario.id, usuario.papel, admin.id)
    return UsuarioOut.model_validate(usuario)


@router.get("/usuarios", response_model=list[UsuarioOut])
def listar_usuarios(
    _admin: UsuarioAutenticado = Depends(exigir_admin), db: Session = Depends(get_db)
) -> list[UsuarioOut]:
    return [UsuarioOut.model_validate(u) for u in service.listar_usuarios(db)]


@router.patch("/usuarios/{usuario_id}", response_model=UsuarioOut)
def alterar_ativo(
    dados: UsuarioAtivoIn,
    usuario_id: int = Path(ge=1),
    admin: UsuarioAutenticado = Depends(exigir_admin),
    db: Session = Depends(get_db),
) -> UsuarioOut:
    try:
        usuario = service.definir_ativo(db, ator_id=admin.id, usuario_id=usuario_id, ativo=dados.ativo)
    except service.UsuarioNaoEncontrado:
        raise HTTPException(status_code=404, detail=NAO_ENCONTRADO) from None
    except service.OperacaoNegada:
        raise HTTPException(status_code=409, detail=OPERACAO_NEGADA) from None
    db.commit()
    return UsuarioOut.model_validate(usuario)


@router.put("/usuarios/{usuario_id}/senha", status_code=204)
def definir_senha(
    dados: SenhaDefinirIn,
    usuario_id: int = Path(ge=1),
    admin: UsuarioAutenticado = Depends(exigir_admin),
    db: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> Response:
    try:
        service.definir_senha_por_admin(
            db,
            settings,
            ator_id=admin.id,
            usuario_id=usuario_id,
            senha_nova=dados.senha_nova.get_secret_value(),
        )
    except service.SenhaPropriaPeloAdmin:
        raise HTTPException(status_code=409, detail=SENHA_PROPRIA) from None
    except service.UsuarioNaoEncontrado:
        raise HTTPException(status_code=404, detail=NAO_ENCONTRADO) from None
    except service.SenhaInvalida:
        raise HTTPException(status_code=422, detail=REQUISICAO_INVALIDA) from None
    db.commit()
    return Response(status_code=204)
