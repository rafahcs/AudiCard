import logging

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from pydantic import BaseModel


def test_422_sem_eco_de_senha(app):
    class Corpo(BaseModel):
        senha: str

    @app.post("/_t/c")
    def _c(c: Corpo):
        return {}

    r = TestClient(app).post("/_t/c", json={"senha": ["segredo-enviado"]})
    assert r.status_code == 422
    corpo = r.json()
    assert corpo["detail"] == "Requisição inválida."
    assert corpo["campos"] == [{"campo": "senha", "erro": "string_type"}]
    assert "segredo-enviado" not in r.text
    for proibido in ("input", "ctx", "msg"):
        assert proibido not in r.text


def test_500_generico(app, caplog):
    @app.get("/_t/boom")
    def _boom():
        raise RuntimeError("detalhe-interno mysql+pymysql://u:p@h/db")

    with caplog.at_level(logging.DEBUG):
        r = TestClient(app, raise_server_exceptions=False).get("/_t/boom")
    assert r.status_code == 500
    assert r.json() == {"detail": "Erro interno."}
    assert "detalhe-interno" not in r.text and "Traceback" not in r.text
    assert "detalhe-interno" not in caplog.text
