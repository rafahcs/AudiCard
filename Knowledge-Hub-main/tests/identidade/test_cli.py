"""Fase 1b.4: CLI do primeiro administrador."""

import io
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from knowledge_hub.modules.identidade import cli
from knowledge_hub.modules.identidade.models import Usuario

SENHA = "senha-secreta-do-cli-123"


def _rodar(monkeypatch, capsys, abrir_sessao, entrada, *args):
    monkeypatch.setattr(sys, "stdin", io.StringIO(entrada))
    codigo = cli.main(["criar-admin", "--senha-stdin", *args], abrir_sessao=abrir_sessao)
    saida = capsys.readouterr()
    return codigo, saida.out + saida.err


def test_cria_admin_pela_entrada_padrao_e_ele_faz_login(monkeypatch, capsys, abrir_sessao, db_session, client, auth_env):
    codigo, saida = _rodar(monkeypatch, capsys, abrir_sessao, SENHA + "\n", "--email", "Admin@Example.com", "--nome", "Raiz")
    assert codigo == 0 and SENHA not in saida
    u = db_session.query(Usuario).filter_by(email="admin@example.com").one()
    assert u.papel == "admin" and u.ativo and not u.sistema and u.nome == "Raiz"
    assert u.senha_hash != SENHA and u.senha_hash.startswith("$argon2")
    r = client.post("/api/v1/auth/login", json={"email": "admin@example.com", "senha": SENHA})
    assert r.status_code == 200
    token = r.json()["access_token"]
    assert client.get("/api/v1/usuarios", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_senha_sem_quebra_de_linha_final(monkeypatch, capsys, abrir_sessao, db_session):
    codigo, _ = _rodar(monkeypatch, capsys, abrir_sessao, SENHA, "--email", "a@example.com", "--nome", "A")
    assert codigo == 0


@pytest.mark.parametrize("senha", ["abcd", "x" * 129, ""])
def test_senha_invalida_da_codigo_diferente_de_zero(monkeypatch, capsys, abrir_sessao, db_session, senha):
    codigo, saida = _rodar(monkeypatch, capsys, abrir_sessao, senha + "\n", "--email", "b@example.com", "--nome", "B")
    assert codigo != 0 and (senha == "" or senha not in saida)
    assert db_session.query(Usuario).filter_by(email="b@example.com").count() == 0


def test_senha_igual_ao_email_ou_dominio_reservado_ou_email_ruim(monkeypatch, capsys, abrir_sessao, db_session):
    for email, senha in (
        ("igual@example.com", "igual@example.com"),
        ("x@knowledge-hub.invalid", SENHA),
        ("sem-arroba", SENHA),
    ):
        codigo, saida = _rodar(monkeypatch, capsys, abrir_sessao, senha + "\n", "--email", email, "--nome", "N")
        assert codigo != 0 and SENHA not in saida
    assert db_session.query(Usuario).filter(Usuario.papel == "admin").count() == 0


def test_duplicado_da_codigo_diferente_de_zero_e_nada_muda(monkeypatch, capsys, abrir_sessao, db_session, criar_usuario_teste):
    existente, senha_antiga = criar_usuario_teste(email="dup@example.com", nome="Original")
    hash_antes = existente.senha_hash
    codigo, saida = _rodar(monkeypatch, capsys, abrir_sessao, SENHA + "\n", "--email", "DUP@example.com", "--nome", "Outro")
    assert codigo != 0 and SENHA not in saida
    db_session.refresh(existente)
    assert existente.papel == "usuario" and existente.nome == "Original" and existente.senha_hash == hash_antes
    assert db_session.query(Usuario).filter_by(email="dup@example.com").count() == 1


def test_uso_incorreto_e_configuracao_invalida(monkeypatch, capsys, abrir_sessao):
    with pytest.raises(SystemExit) as exc:
        cli.main([], abrir_sessao=abrir_sessao)
    assert exc.value.code == 2
    with pytest.raises(SystemExit):
        cli.main(["criar-admin", "--nome", "sem email"], abrir_sessao=abrir_sessao)
    capsys.readouterr()
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    monkeypatch.setattr(sys, "stdin", io.StringIO(SENHA))
    codigo = cli.main(["criar-admin", "--senha-stdin", "--email", "c@example.com", "--nome", "C"], abrir_sessao=abrir_sessao)
    saida = capsys.readouterr()
    assert codigo == 2 and "jwt_secret_key" in saida.err.lower() and SENHA not in saida.out + saida.err


def test_senha_nao_e_aceita_por_argumento(capsys, abrir_sessao):
    with pytest.raises(SystemExit) as exc:
        cli.main(["criar-admin", "--email", "d@example.com", "--nome", "D", "--senha", SENHA], abrir_sessao=abrir_sessao)
    assert exc.value.code == 2
    assert SENHA not in capsys.readouterr().err


def test_falha_inesperada_sem_detalhes(monkeypatch, capsys):
    def _quebra():
        raise RuntimeError("mysql+pymysql://u:segredo@h/db")

    codigo, saida = _rodar(monkeypatch, capsys, _quebra, SENHA, "--email", "e@example.com", "--nome", "E")
    assert codigo == 1 and "segredo" not in saida and "pymysql" not in saida and "Traceback" not in saida


def test_modulo_executavel_sem_senha_no_ambiente(auth_env):
    import subprocess

    r = subprocess.run(
        [sys.executable, "-m", "knowledge_hub.modules.identidade.cli", "criar-admin", "--help"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode == 0 and "--senha-stdin" in r.stdout and "--senha " not in r.stdout
