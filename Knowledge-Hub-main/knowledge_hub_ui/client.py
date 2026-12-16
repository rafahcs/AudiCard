import logging
from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from urllib.parse import quote

import httpx

logger = logging.getLogger("knowledge_hub_ui")


class ApiStatus(StrEnum):
    OK = "ok"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"


MESSAGES: dict[ApiStatus, str] = {
    ApiStatus.OK: "API disponível.",
    ApiStatus.DEGRADED: "API disponível, mas o banco de dados está indisponível.",
    ApiStatus.UNAVAILABLE: "API indisponível no momento.",
}


def check_api(
    base_url: str, timeout: float, transport: httpx.BaseTransport | None = None
) -> ApiStatus:
    """Consulta GET /health. Nunca propaga excecao."""
    try:
        with httpx.Client(timeout=timeout, transport=transport) as client:
            response = client.get(f"{base_url.rstrip('/')}/health")
        if response.status_code == 503:
            return ApiStatus.DEGRADED
        if response.status_code == 200:
            body = response.json()
            if isinstance(body, dict) and body.get("status") == "ok":
                return ApiStatus.OK
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
        logger.warning("falha ao consultar a API (%s)", type(exc).__name__)
    return ApiStatus.UNAVAILABLE


# ---------------------------------------------------------------------------
# Chamadas autenticadas da API de identidade e de relatos.
# Regras: nenhuma excecao propaga; senha e token nunca vao para log (so o nome
# da classe do erro); a UI nao decide permissao, so repassa o que a API respondeu.
# ---------------------------------------------------------------------------

MSG_INDISPONIVEL = "API indisponível no momento."
MSG_RESPOSTA_INVALIDA = "Resposta inesperada da API."
MSG_ERRO_GENERICO = "Não foi possível concluir a operação."


@dataclass(frozen=True)
class Resultado:
    ok: bool
    status: int  # 0 quando nao houve resposta HTTP
    dados: Any = None
    mensagem: str = ""
    conceito_id: int | None = None  # 409 de termo repetido: conceito que ja tem o termo

    @property
    def nao_autenticado(self) -> bool:
        return self.status == 401


def _seg(valor: Any) -> str:
    return quote(str(valor), safe="")


def _mensagem_da_api(response: httpx.Response) -> str:
    try:
        corpo = response.json()
    except ValueError:
        return MSG_ERRO_GENERICO
    detail = corpo.get("detail") if isinstance(corpo, dict) else None
    return detail if isinstance(detail, str) and detail else MSG_ERRO_GENERICO


def _conceito_id_da_api(response: httpx.Response) -> int | None:
    try:
        corpo = response.json()
    except ValueError:
        return None
    valor = corpo.get("conceito_id") if isinstance(corpo, dict) else None
    return valor if isinstance(valor, int) and not isinstance(valor, bool) else None


def _chamar(
    base_url: str,
    timeout: float,
    metodo: str,
    caminho: str,
    *,
    token: str | None = None,
    json: Any = None,
    params: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> Resultado:
    """Faz uma chamada a API e devolve um Resultado. Nunca propaga excecao."""
    headers = {"Authorization": f"Bearer {token}"} if token else None
    try:
        with httpx.Client(timeout=timeout, transport=transport) as cliente:
            response = cliente.request(
                metodo, f"{base_url.rstrip('/')}{caminho}", json=json, params=params, headers=headers
            )
        if response.status_code >= 400:
            return Resultado(
                False, response.status_code, None, _mensagem_da_api(response), _conceito_id_da_api(response)
            )
        if response.status_code == 204 or not response.content:
            return Resultado(True, response.status_code)
        return Resultado(True, response.status_code, response.json())
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
        logger.warning("falha ao chamar a API (%s)", type(exc).__name__)
        return Resultado(False, 0, None, MSG_INDISPONIVEL)
    except Exception as exc:  # rede de seguranca: a UI nunca recebe excecao
        logger.warning("falha inesperada ao chamar a API (%s)", type(exc).__name__)
        return Resultado(False, 0, None, MSG_INDISPONIVEL)


def login(base_url, timeout, email, senha, transport=None) -> Resultado:
    resultado = _chamar(
        base_url, timeout, "POST", "/api/v1/auth/login", json={"email": email, "senha": senha}, transport=transport
    )
    if resultado.ok and not (isinstance(resultado.dados, dict) and isinstance(resultado.dados.get("access_token"), str)):
        return Resultado(False, resultado.status, None, MSG_RESPOSTA_INVALIDA)
    return resultado


def cadastrar(base_url, timeout, email, nome, senha, transport=None) -> Resultado:
    return _chamar(
        base_url,
        timeout,
        "POST",
        "/api/v1/auth/cadastro",
        json={"email": email, "nome": nome, "senha": senha},
        transport=transport,
    )


def listar_relatos(
    base_url, timeout, token, *, escopo="todos", visibilidade=None, limite=20, antes_de_id=None, transport=None
) -> Resultado:
    params: dict[str, Any] = {"escopo": escopo, "limite": limite}
    if visibilidade:
        params["visibilidade"] = visibilidade
    if antes_de_id is not None:
        params["antes_de_id"] = antes_de_id
    return _chamar(base_url, timeout, "GET", "/api/v1/relatos", token=token, params=params, transport=transport)


def obter_relato(base_url, timeout, token, relato_id, transport=None) -> Resultado:
    return _chamar(base_url, timeout, "GET", f"/api/v1/relatos/{_seg(relato_id)}", token=token, transport=transport)


def criar_relato(base_url, timeout, token, dados, transport=None) -> Resultado:
    return _chamar(base_url, timeout, "POST", "/api/v1/relatos", token=token, json=dados, transport=transport)


def alterar_relato(base_url, timeout, token, relato_id, dados, transport=None) -> Resultado:
    return _chamar(
        base_url, timeout, "PATCH", f"/api/v1/relatos/{_seg(relato_id)}", token=token, json=dados, transport=transport
    )


def excluir_relato(base_url, timeout, token, relato_id, transport=None) -> Resultado:
    return _chamar(base_url, timeout, "DELETE", f"/api/v1/relatos/{_seg(relato_id)}", token=token, transport=transport)


# ---------------------------------------------------------------------------
# Colecoes (fase 3). Mesmas regras: sem excecao, sem credencial em log, e a API decide.
# ---------------------------------------------------------------------------

_COLECOES = "/api/v1/colecoes"


def listar_colecoes(base_url, timeout, token, transport=None) -> Resultado:
    return _chamar(base_url, timeout, "GET", _COLECOES, token=token, transport=transport)


def criar_colecao(base_url, timeout, token, dados, transport=None) -> Resultado:
    return _chamar(base_url, timeout, "POST", _COLECOES, token=token, json=dados, transport=transport)


def obter_colecao(base_url, timeout, token, colecao_id, transport=None) -> Resultado:
    return _chamar(base_url, timeout, "GET", f"{_COLECOES}/{_seg(colecao_id)}", token=token, transport=transport)


def alterar_colecao(base_url, timeout, token, colecao_id, dados, transport=None) -> Resultado:
    return _chamar(
        base_url, timeout, "PATCH", f"{_COLECOES}/{_seg(colecao_id)}", token=token, json=dados, transport=transport
    )


def excluir_colecao(base_url, timeout, token, colecao_id, transport=None) -> Resultado:
    return _chamar(base_url, timeout, "DELETE", f"{_COLECOES}/{_seg(colecao_id)}", token=token, transport=transport)


def listar_membros(base_url, timeout, token, colecao_id, transport=None) -> Resultado:
    return _chamar(
        base_url, timeout, "GET", f"{_COLECOES}/{_seg(colecao_id)}/membros", token=token, transport=transport
    )


def adicionar_membro(base_url, timeout, token, colecao_id, email, transport=None) -> Resultado:
    return _chamar(
        base_url,
        timeout,
        "POST",
        f"{_COLECOES}/{_seg(colecao_id)}/membros",
        token=token,
        json={"email": email},
        transport=transport,
    )


def remover_membro(base_url, timeout, token, colecao_id, usuario_id, transport=None) -> Resultado:
    return _chamar(
        base_url,
        timeout,
        "DELETE",
        f"{_COLECOES}/{_seg(colecao_id)}/membros/{_seg(usuario_id)}",
        token=token,
        transport=transport,
    )


def listar_relatos_da_colecao(
    base_url, timeout, token, colecao_id, *, limite=20, antes_de_id=None, transport=None
) -> Resultado:
    params: dict[str, Any] = {"limite": limite}
    if antes_de_id is not None:
        params["antes_de_id"] = antes_de_id
    return _chamar(
        base_url,
        timeout,
        "GET",
        f"{_COLECOES}/{_seg(colecao_id)}/relatos",
        token=token,
        params=params,
        transport=transport,
    )


def adicionar_relato_a_colecao(base_url, timeout, token, colecao_id, relato_id, transport=None) -> Resultado:
    return _chamar(
        base_url,
        timeout,
        "POST",
        f"{_COLECOES}/{_seg(colecao_id)}/relatos",
        token=token,
        json={"relato_id": relato_id},
        transport=transport,
    )


def remover_relato_da_colecao(base_url, timeout, token, colecao_id, relato_id, transport=None) -> Resultado:
    return _chamar(
        base_url,
        timeout,
        "DELETE",
        f"{_COLECOES}/{_seg(colecao_id)}/relatos/{_seg(relato_id)}",
        token=token,
        transport=transport,
    )


def colecoes_do_relato(base_url, timeout, token, relato_id, transport=None) -> Resultado:
    return _chamar(
        base_url, timeout, "GET", f"/api/v1/relatos/{_seg(relato_id)}/colecoes", token=token, transport=transport
    )


def colecoes_dos_relatos(base_url, timeout, token, ids, transport=None) -> Resultado:
    """Coleções (das quais o usuário é membro) de vários relatos, em uma chamada."""
    return _chamar(
        base_url,
        timeout,
        "GET",
        "/api/v1/colecoes-dos-relatos",
        token=token,
        params={"ids": ",".join(str(int(i)) for i in ids)},
        transport=transport,
    )


def meu_usuario(base_url, timeout, token, transport=None) -> Resultado:
    return _chamar(base_url, timeout, "GET", "/api/v1/usuarios/me", token=token, transport=transport)


# ---------------------------------------------------------------------------
# Taxonomia (fase 5). Mesmas regras: sem excecao, sem credencial em log, e a API decide.
# ---------------------------------------------------------------------------

_CONCEITOS = "/api/v1/conceitos"


def listar_conceitos(base_url, timeout, token, *, q=None, limite=20, antes_de_id=None, transport=None) -> Resultado:
    params: dict[str, Any] = {"limite": limite}
    if q:
        params["q"] = q
    if antes_de_id is not None:
        params["antes_de_id"] = antes_de_id
    return _chamar(base_url, timeout, "GET", _CONCEITOS, token=token, params=params, transport=transport)


def criar_conceito(base_url, timeout, token, dados, transport=None) -> Resultado:
    return _chamar(base_url, timeout, "POST", _CONCEITOS, token=token, json=dados, transport=transport)


def obter_conceito(base_url, timeout, token, conceito_id, transport=None) -> Resultado:
    return _chamar(base_url, timeout, "GET", f"{_CONCEITOS}/{_seg(conceito_id)}", token=token, transport=transport)


def alterar_conceito(base_url, timeout, token, conceito_id, dados, transport=None) -> Resultado:
    return _chamar(
        base_url, timeout, "PATCH", f"{_CONCEITOS}/{_seg(conceito_id)}", token=token, json=dados, transport=transport
    )


def excluir_conceito(base_url, timeout, token, conceito_id, transport=None) -> Resultado:
    return _chamar(
        base_url, timeout, "DELETE", f"{_CONCEITOS}/{_seg(conceito_id)}", token=token, transport=transport
    )


def adicionar_termo(base_url, timeout, token, conceito_id, termo, transport=None) -> Resultado:
    return _chamar(
        base_url,
        timeout,
        "POST",
        f"{_CONCEITOS}/{_seg(conceito_id)}/termos",
        token=token,
        json={"termo": termo},
        transport=transport,
    )


def remover_termo(base_url, timeout, token, conceito_id, termo_id, transport=None) -> Resultado:
    return _chamar(
        base_url,
        timeout,
        "DELETE",
        f"{_CONCEITOS}/{_seg(conceito_id)}/termos/{_seg(termo_id)}",
        token=token,
        transport=transport,
    )


def tornar_termo_preferido(base_url, timeout, token, conceito_id, termo_id, transport=None) -> Resultado:
    return _chamar(
        base_url,
        timeout,
        "PUT",
        f"{_CONCEITOS}/{_seg(conceito_id)}/termos/{_seg(termo_id)}/preferido",
        token=token,
        transport=transport,
    )


def listar_relatos_do_conceito(
    base_url, timeout, token, conceito_id, *, limite=20, antes_de_id=None, transport=None
) -> Resultado:
    params: dict[str, Any] = {"limite": limite}
    if antes_de_id is not None:
        params["antes_de_id"] = antes_de_id
    return _chamar(
        base_url,
        timeout,
        "GET",
        f"{_CONCEITOS}/{_seg(conceito_id)}/relatos",
        token=token,
        params=params,
        transport=transport,
    )


def relatos_por_termo(base_url, timeout, token, termo, *, limite=20, antes_de_id=None, transport=None) -> Resultado:
    params: dict[str, Any] = {"termo": termo, "limite": limite}
    if antes_de_id is not None:
        params["antes_de_id"] = antes_de_id
    return _chamar(base_url, timeout, "GET", "/api/v1/termos/relatos", token=token, params=params, transport=transport)


def conceitos_do_relato(base_url, timeout, token, relato_id, transport=None) -> Resultado:
    return _chamar(
        base_url, timeout, "GET", f"/api/v1/relatos/{_seg(relato_id)}/conceitos", token=token, transport=transport
    )


def ligar_conceito(base_url, timeout, token, relato_id, conceito_id, transport=None) -> Resultado:
    return _chamar(
        base_url,
        timeout,
        "POST",
        f"/api/v1/relatos/{_seg(relato_id)}/conceitos",
        token=token,
        json={"conceito_id": conceito_id},
        transport=transport,
    )


def desligar_conceito(base_url, timeout, token, relato_id, conceito_id, transport=None) -> Resultado:
    return _chamar(
        base_url,
        timeout,
        "DELETE",
        f"/api/v1/relatos/{_seg(relato_id)}/conceitos/{_seg(conceito_id)}",
        token=token,
        transport=transport,
    )


# ---------------------------------------------------------------------------
# Busca (fase 7). A consulta e dado do usuario: nunca vai para log (so o nome da classe do erro).
# ---------------------------------------------------------------------------

# A API espera o Ollama por ate 15 s antes de degradar a busca hibrida; a UI espera um pouco mais.
TIMEOUT_BUSCA_MIN = 20


def buscar(
    base_url, timeout, token, q, *, modo="hibrida", escopo="todos", visibilidade=None, limite=20, transport=None
) -> Resultado:
    params: dict[str, Any] = {"q": q, "modo": modo, "escopo": escopo, "limite": limite}
    if visibilidade:
        params["visibilidade"] = visibilidade
    return _chamar(
        base_url,
        max(timeout, TIMEOUT_BUSCA_MIN),
        "GET",
        "/api/v1/busca",
        token=token,
        params=params,
        transport=transport,
    )


# ---------------------------------------------------------------------------
# Sugestoes e relacionamentos (fase 8). A API decide quem ve e quem pode desfazer.
# ---------------------------------------------------------------------------


def listar_sugestoes(base_url, timeout, token, *, limite=20, transport=None) -> Resultado:
    return _chamar(
        base_url, timeout, "GET", "/api/v1/sugestoes", token=token, params={"limite": limite}, transport=transport
    )


def confirmar_sugestao(base_url, timeout, token, sugestao_id, transport=None) -> Resultado:
    return _chamar(
        base_url, timeout, "POST", f"/api/v1/sugestoes/{_seg(sugestao_id)}/confirmar", token=token, transport=transport
    )


def rejeitar_sugestao(base_url, timeout, token, sugestao_id, transport=None) -> Resultado:
    return _chamar(
        base_url, timeout, "POST", f"/api/v1/sugestoes/{_seg(sugestao_id)}/rejeitar", token=token, transport=transport
    )


def relacionados_do_relato(base_url, timeout, token, relato_id, transport=None) -> Resultado:
    return _chamar(
        base_url, timeout, "GET", f"/api/v1/relatos/{_seg(relato_id)}/relacionados", token=token, transport=transport
    )


def desfazer_relacionamento(base_url, timeout, token, relacionamento_id, transport=None) -> Resultado:
    return _chamar(
        base_url, timeout, "DELETE", f"/api/v1/relacionamentos/{_seg(relacionamento_id)}", token=token, transport=transport
    )


# ---------------------------------------------------------------------------
# Senha, codigo de recuperacao, tokens de API e administracao (fase 10). Senha, codigo e token vao so no
# corpo da requisicao (nunca em URL ou log); a API decide e a UI repassa a mensagem.
# ---------------------------------------------------------------------------


def recuperar_senha(base_url, timeout, email, codigo, senha_nova, transport=None) -> Resultado:
    """Sem autenticacao. 200 devolve o codigo novo em `dados["codigo_recuperacao"]`."""
    return _chamar(
        base_url,
        timeout,
        "POST",
        "/api/v1/auth/recuperar-senha",
        json={"email": email, "codigo": codigo, "senha_nova": senha_nova},
        transport=transport,
    )


def trocar_senha(base_url, timeout, token, senha_atual, senha_nova, transport=None) -> Resultado:
    return _chamar(
        base_url,
        timeout,
        "POST",
        "/api/v1/usuarios/me/senha",
        token=token,
        json={"senha_atual": senha_atual, "senha_nova": senha_nova},
        transport=transport,
    )


def gerar_codigo_recuperacao(base_url, timeout, token, senha_atual, transport=None) -> Resultado:
    return _chamar(
        base_url,
        timeout,
        "POST",
        "/api/v1/usuarios/me/codigo-recuperacao",
        token=token,
        json={"senha_atual": senha_atual},
        transport=transport,
    )


def listar_tokens_api(base_url, timeout, token, transport=None) -> Resultado:
    return _chamar(base_url, timeout, "GET", "/api/v1/tokens-api", token=token, transport=transport)


def criar_token_api(base_url, timeout, token, nome, expira_em=None, transport=None) -> Resultado:
    """201 devolve o token em claro em `dados["token"]`: unico momento em que ele existe."""
    corpo: dict[str, Any] = {"nome": nome}
    if expira_em:
        corpo["expira_em"] = expira_em
    return _chamar(base_url, timeout, "POST", "/api/v1/tokens-api", token=token, json=corpo, transport=transport)


def revogar_token_api(base_url, timeout, token, token_id, transport=None) -> Resultado:
    return _chamar(
        base_url, timeout, "DELETE", f"/api/v1/tokens-api/{_seg(token_id)}", token=token, transport=transport
    )


def listar_usuarios(base_url, timeout, token, transport=None) -> Resultado:
    return _chamar(base_url, timeout, "GET", "/api/v1/usuarios", token=token, transport=transport)


def criar_usuario(base_url, timeout, token, email, nome, senha, papel="admin", transport=None) -> Resultado:
    return _chamar(
        base_url,
        timeout,
        "POST",
        "/api/v1/usuarios",
        token=token,
        json={"email": email, "nome": nome, "senha": senha, "papel": papel},
        transport=transport,
    )


def definir_ativo(base_url, timeout, token, usuario_id, ativo, transport=None) -> Resultado:
    return _chamar(
        base_url,
        timeout,
        "PATCH",
        f"/api/v1/usuarios/{_seg(usuario_id)}",
        token=token,
        json={"ativo": ativo},
        transport=transport,
    )


def definir_senha(base_url, timeout, token, usuario_id, senha_nova, transport=None) -> Resultado:
    return _chamar(
        base_url,
        timeout,
        "PUT",
        f"/api/v1/usuarios/{_seg(usuario_id)}/senha",
        token=token,
        json={"senha_nova": senha_nova},
        transport=transport,
    )
