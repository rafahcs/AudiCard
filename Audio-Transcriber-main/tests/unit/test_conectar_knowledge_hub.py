import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.unit.servidor_falso import ServidorFalso, url_sem_servidor

RAIZ = Path(__file__).resolve().parents[2]
SCRIPT = RAIZ / "scripts" / "conectar_knowledge_hub.py"
spec = importlib.util.spec_from_file_location("conectar_knowledge_hub", SCRIPT)
cx = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = cx
spec.loader.exec_module(cx)

SENHA = "SenhaSecreta#42"
JWT = "eyJhbGciOi.JWT-SEGREDO.assinatura"
NOVO = "khub_NOVO0001_NOVO-segredo_abcdefghijklmnopqrstuvwxyz0123456789"
ANTIGO = "khub_ANTIGO01_ANTIGO-segredo_abcdefghijklmnopqrstuvwxyz012345"
PROIBIDOS = (SENHA, JWT, NOVO, ANTIGO, "SEGREDO", "segredo")


def hub(s, *, tokens=None, delete=(204, b"")):
    """Rotas de um Knowledge Hub falso que aceita SENHA."""
    def login(req):
        corpo = json.loads(req["corpo"])
        if corpo["senha"] == SENHA:
            return 200, {"access_token": JWT, "token_type": "bearer", "expires_in": 3600}
        return 401, {"detail": "credenciais invalidas"}

    s.rotas[("POST", "/api/v1/auth/login")] = login
    s.rotas[("GET", "/api/v1/usuarios/me")] = (200, {"id": 1, "nome": "Ana Souza", "email": "a@x"})
    s.rotas[("POST", "/api/v1/tokens-api")] = (201, {"id": 90, "nome": "Audio-Transcriber", "prefixo": NOVO[:13], "token": NOVO})
    s.rotas[("GET", "/api/v1/tokens-api")] = (200, tokens if tokens is not None else [])
    s.rotas[("DELETE", "/api/v1/tokens-api/55")] = delete
    s.rotas[("DELETE", "/api/v1/tokens-api/90")] = (204, b"")


def chamadas(s, metodo, caminho):
    return [r for r in s.requisicoes if r["metodo"] == metodo and r["caminho"] == caminho]


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.pasta = Path(self._tmp.name)
        self.env = self.pasta / ".env"

    def sobras(self):
        return [p.name for p in self.pasta.iterdir() if p.name != ".env"]

    def assertSemSegredo(self, texto):
        for p in PROIBIDOS:
            self.assertNotIn(p, texto)


class GravarEnv(Base):
    def gravar(self, original, valores=None):
        self.env.write_bytes(original)
        cx.gravar_env(self.env, valores or {"KNOWLEDGE_HUB_URL": "http://127.0.0.1:8010", "KNOWLEDGE_HUB_TOKEN": "T"})
        return self.env.read_bytes()

    def test_preserva_outras_linhas_crlf_e_acrescenta_no_fim(self):
        original = "# comentário ç\r\nLOG_LEVEL=DEBUG\r\n\r\nHF_TOKEN = abc # x\r\n".encode("utf-8")
        self.assertEqual(
            self.gravar(original), original + b"KNOWLEDGE_HUB_URL=http://127.0.0.1:8010\r\nKNOWLEDGE_HUB_TOKEN=T\r\n"
        )

    def test_lf_sem_quebra_final(self):
        out = self.gravar(b"A=1\nB=2")
        self.assertEqual(out, b"A=1\nB=2\nKNOWLEDGE_HUB_URL=http://127.0.0.1:8010\nKNOWLEDGE_HUB_TOKEN=T\n")

    def test_troca_no_lugar_com_caixa_diferente_repetida_e_bom(self):
        original = (
            b"\xef\xbb\xbfknowledge_hub_token=velho1\r\n# KNOWLEDGE_HUB_TOKEN=comentado\r\nA=1\r\n"
            b"export Knowledge_Hub_Url = http://127.0.0.1:1\nKNOWLEDGE_HUB_TOKEN='velho2'\r\nZ=9"
        )
        esperado = (
            b"\xef\xbb\xbfKNOWLEDGE_HUB_TOKEN=T\r\n# KNOWLEDGE_HUB_TOKEN=comentado\r\nA=1\r\n"
            b"KNOWLEDGE_HUB_URL=http://127.0.0.1:8010\nKNOWLEDGE_HUB_TOKEN=T\r\nZ=9"
        )
        self.assertEqual(self.gravar(original), esperado)

    def test_sem_bom_continua_sem_bom_e_arquivo_novo(self):
        self.assertFalse(self.gravar(b"A=1\n").startswith(b"\xef\xbb\xbf"))
        self.env.unlink()
        cx.gravar_env(self.env, {"KNOWLEDGE_HUB_TOKEN": "T"})
        self.assertEqual(self.env.read_bytes(), b"KNOWLEDGE_HUB_TOKEN=T\n")
        self.assertEqual(self.sobras(), [])

    def test_bytes_nao_utf8_sao_preservados(self):
        original = b"A=\xe7\xe3o\r\nB=2\r\n"
        self.assertTrue(self.gravar(original).startswith(original))

    def test_falha_apaga_temporario_e_mantem_original(self):
        self.env.write_bytes(b"A=1\r\n")
        with mock.patch.object(cx.os, "replace", side_effect=OSError("falhou")):
            with self.assertRaises(OSError):
                cx.gravar_env(self.env, {"KNOWLEDGE_HUB_TOKEN": "T"})
        self.assertEqual(self.env.read_bytes(), b"A=1\r\n")
        self.assertEqual(self.sobras(), [])

    def test_ler_valores(self):
        self.env.write_bytes(
            b"\xef\xbb\xbfKNOWLEDGE_HUB_TOKEN=a\r\nknowledge_hub_token = \"b\"\r\nKNOWLEDGE_HUB_URL=http://127.0.0.1:1 # x\r\n"
        )
        self.assertEqual(cx.ler_valores(self.env), {"KNOWLEDGE_HUB_TOKEN": "b", "KNOWLEDGE_HUB_URL": "http://127.0.0.1:1"})
        self.assertEqual(cx.ler_valores(self.pasta / "nao-existe"), {})


class Conectar(Base):
    def test_cria_token_grava_e_preserva(self):
        original = "# config\r\nLOG_LEVEL=INFO\r\n".encode("utf-8")
        self.env.write_bytes(original)
        with ServidorFalso() as s:
            hub(s)
            r = cx.conectar(s.url, "ana@x.com", SENHA, self.env)
            corpo = json.loads(chamadas(s, "POST", "/api/v1/tokens-api")[0]["corpo"])
            login = json.loads(chamadas(s, "POST", "/api/v1/auth/login")[0]["corpo"])
        self.assertTrue(r.sucesso, r.mensagens)
        self.assertEqual(corpo, {"nome": "Audio-Transcriber"})  # sem expiração
        self.assertEqual(login, {"email": "ana@x.com", "senha": SENHA})
        self.assertEqual(
            self.env.read_bytes(),
            original + f"KNOWLEDGE_HUB_URL={s.url}\r\nKNOWLEDGE_HUB_TOKEN={NOVO}\r\n".encode(),
        )
        self.assertIn("Conectado como Ana Souza.", r.mensagens)
        self.assertTrue(any("Reinicie" in m for m in r.mensagens))
        self.assertSemSegredo("\n".join(r.mensagens))
        self.assertEqual(self.sobras(), [])

    def test_troca_token_antigo_depois_de_gravar_o_novo(self):
        self.env.write_bytes(f"KNOWLEDGE_HUB_TOKEN={ANTIGO}\r\nA=1\r\n".encode())
        vistos = []
        with ServidorFalso() as s:
            hub(s, tokens=[
                {"id": 11, "prefixo": "khub_OUTRO001", "revogado_em": None},
                {"id": 55, "prefixo": ANTIGO[:13], "revogado_em": None},
                {"id": 90, "prefixo": NOVO[:13], "revogado_em": None},
            ])

            def apagar(req):
                vistos.append(self.env.read_bytes())  # o novo já está gravado quando o antigo é revogado
                return 204, b""

            s.rotas[("DELETE", "/api/v1/tokens-api/55")] = apagar
            r = cx.conectar(s.url, "ana@x.com", SENHA, self.env)
            apagados = [x["caminho"] for x in s.requisicoes if x["metodo"] == "DELETE"]
        self.assertTrue(r.sucesso, r.mensagens)
        self.assertEqual(apagados, ["/api/v1/tokens-api/55"])
        self.assertEqual(len(vistos), 1)
        self.assertIn(NOVO.encode(), vistos[0])
        self.assertNotIn(ANTIGO.encode(), self.env.read_bytes())
        self.assertEqual(self.env.read_bytes().count(b"KNOWLEDGE_HUB_TOKEN"), 1)
        self.assertSemSegredo("\n".join(r.mensagens))

    def test_antigo_de_outra_conta_avisa_e_nao_revoga(self):
        self.env.write_bytes(f"KNOWLEDGE_HUB_TOKEN={ANTIGO}\n".encode())
        with ServidorFalso() as s:
            hub(s, tokens=[{"id": 11, "prefixo": "khub_OUTRO001", "revogado_em": None}])
            r = cx.conectar(s.url, "ana@x.com", SENHA, self.env)
            apagados = [x for x in s.requisicoes if x["metodo"] == "DELETE"]
        self.assertTrue(r.sucesso)
        self.assertEqual(apagados, [])
        self.assertTrue(any("outra conta" in m and "não foi revogado" in m for m in r.mensagens), r.mensagens)
        self.assertIn(NOVO.encode(), self.env.read_bytes())
        self.assertSemSegredo("\n".join(r.mensagens))

    def test_falha_so_na_revogacao_do_antigo_avisa_sem_perder_a_conexao(self):
        self.env.write_bytes(f"KNOWLEDGE_HUB_TOKEN={ANTIGO}\n".encode())
        with ServidorFalso() as s:
            hub(s, tokens=[{"id": 55, "prefixo": ANTIGO[:13], "revogado_em": None}], delete=(500, {}))
            r = cx.conectar(s.url, "ana@x.com", SENHA, self.env)
        self.assertTrue(r.sucesso)
        self.assertTrue(any("revogação do token antigo falhou" in m for m in r.mensagens), r.mensagens)
        self.assertIn(NOVO.encode(), self.env.read_bytes())
        self.assertSemSegredo("\n".join(r.mensagens))

    def test_falha_ao_listar_tokens_avisa(self):
        self.env.write_bytes(f"KNOWLEDGE_HUB_TOKEN={ANTIGO}\n".encode())
        with ServidorFalso() as s:
            hub(s)
            s.rotas[("GET", "/api/v1/tokens-api")] = (500, {})
            r = cx.conectar(s.url, "ana@x.com", SENHA, self.env)
        self.assertTrue(r.sucesso)
        self.assertTrue(any("não foi revogado" in m for m in r.mensagens), r.mensagens)

    def test_falha_ao_gravar_revoga_o_novo_e_nao_altera_o_env(self):
        original = f"KNOWLEDGE_HUB_TOKEN={ANTIGO}\r\nA=1\r\n".encode()
        self.env.write_bytes(original)
        with ServidorFalso() as s:
            hub(s, tokens=[{"id": 55, "prefixo": ANTIGO[:13], "revogado_em": None}])
            with mock.patch.object(cx.os, "replace", side_effect=OSError("sem permissão")):
                r = cx.conectar(s.url, "ana@x.com", SENHA, self.env)
            apagados = [x["caminho"] for x in s.requisicoes if x["metodo"] == "DELETE"]
        self.assertFalse(r.sucesso)
        self.assertEqual(apagados, ["/api/v1/tokens-api/90"])  # só o novo; o antigo continua valendo
        self.assertEqual(self.env.read_bytes(), original)
        self.assertEqual(self.sobras(), [])
        self.assertSemSegredo("\n".join(r.mensagens))

    def test_senha_errada_nao_altera_o_env(self):
        original = b"A=1\r\n"
        self.env.write_bytes(original)
        with ServidorFalso() as s:
            hub(s)
            r = cx.conectar(s.url, "ana@x.com", "errada", self.env)
            criou = chamadas(s, "POST", "/api/v1/tokens-api")
        self.assertFalse(r.sucesso)
        self.assertEqual(criou, [])
        self.assertEqual(self.env.read_bytes(), original)
        self.assertTrue(any("incorretos" in m for m in r.mensagens))
        self.assertSemSegredo("\n".join(r.mensagens) + "errada" * 0)
        self.assertNotIn("errada", "\n".join(r.mensagens))

    def test_knowledge_hub_fora_do_ar_nao_cria_o_env(self):
        r = cx.conectar(url_sem_servidor(), "ana@x.com", SENHA, self.env)
        self.assertFalse(r.sucesso)
        self.assertFalse(self.env.exists())
        self.assertTrue(any("indisponível" in m for m in r.mensagens))
        self.assertSemSegredo("\n".join(r.mensagens))
        self.assertEqual(self.sobras(), [])

    def test_respostas_inesperadas_nao_alteram_o_env(self):
        original = b"A=1\n"
        self.env.write_bytes(original)
        casos = [
            ("POST", "/api/v1/auth/login", (200, b"nao json")),
            ("POST", "/api/v1/auth/login", (200, {"access_token": "com espaco"})),
            ("GET", "/api/v1/usuarios/me", (200, [])),
            ("POST", "/api/v1/tokens-api", (201, {"token": 5})),
            ("POST", "/api/v1/tokens-api", (409, {})),
            ("POST", "/api/v1/tokens-api", (302, {}, {"Location": "http://127.0.0.1:1/"})),
        ]
        for metodo, caminho, resposta in casos:
            with ServidorFalso() as s:
                hub(s)
                s.rotas[(metodo, caminho)] = resposta
                r = cx.conectar(s.url, "ana@x.com", SENHA, self.env)
            self.assertFalse(r.sucesso, (caminho, resposta))
            self.assertEqual(self.env.read_bytes(), original)
            self.assertSemSegredo("\n".join(r.mensagens))

    def test_url_externa_e_recusada_sem_enviar_a_senha(self):
        for url in ("https://127.0.0.1:8010", "http://example.com", "http://127.0.0.1@evil.com"):
            r = cx.conectar(url, "ana@x.com", SENHA, self.env)
            self.assertFalse(r.sucesso)
            self.assertFalse(self.env.exists())
            self.assertSemSegredo("\n".join(r.mensagens))

    def test_nao_envia_senha_no_token_nem_token_na_senha(self):
        with ServidorFalso() as s:
            hub(s)
            cx.conectar(s.url, "ana@x.com", SENHA, self.env)
            for req in s.requisicoes:
                if req["caminho"] != "/api/v1/auth/login":
                    self.assertNotIn(SENHA.encode(), req["corpo"])
                    self.assertNotIn(SENHA, str(req["cabecalhos"]))


class Principal(Base):
    def rodar(self, argv, email="ana@x.com", senha=SENHA):
        saida = []
        codigo = cx.main(argv, ler_email=lambda _: email, ler_senha=lambda _: senha, saida=saida.append, env=self.env)
        return codigo, "\n".join(saida)

    def test_sucesso_nao_mostra_segredo(self):
        with ServidorFalso() as s:
            hub(s)
            codigo, texto = self.rodar(["--url", s.url])
        self.assertEqual(codigo, 0)
        self.assertIn("Ana Souza", texto)
        self.assertIn("Reinicie", texto)
        self.assertSemSegredo(texto)
        self.assertIn(NOVO.encode(), self.env.read_bytes())

    def test_usa_a_url_do_env_quando_nao_ha_argumento(self):
        with ServidorFalso() as s:
            hub(s)
            self.env.write_bytes(f"KNOWLEDGE_HUB_URL={s.url}\n".encode())
            codigo, _ = self.rodar([])
        self.assertEqual(codigo, 0)

    def test_senha_errada_e_fora_do_ar(self):
        original = b"A=1\n"
        self.env.write_bytes(original)
        with ServidorFalso() as s:
            hub(s)
            codigo, texto = self.rodar(["--url", s.url], senha="outra")
        self.assertEqual(codigo, 1)
        self.assertNotIn("outra", texto)
        codigo, texto = self.rodar(["--url", url_sem_servidor()])
        self.assertEqual(codigo, 1)
        self.assertSemSegredo(texto)
        self.assertEqual(self.env.read_bytes(), original)

    def test_erro_inesperado_sem_traceback(self):
        saida = []

        def explode(_):
            raise RuntimeError("detalhe " + SENHA)

        codigo = cx.main([], ler_email=lambda _: "a@x", ler_senha=explode, saida=saida.append, env=self.env)
        self.assertEqual(codigo, 1)
        self.assertSemSegredo("\n".join(saida))

    def test_funciona_de_outra_pasta_e_sem_streamlit(self):
        with tempfile.TemporaryDirectory() as outra:
            r = subprocess.run(
                [sys.executable, str(SCRIPT), "--help"], cwd=outra, capture_output=True, text=True, timeout=60,
                env={**os.environ, "PYTHONPATH": ""},
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("--url", r.stdout)
            r = subprocess.run(
                [sys.executable, "-c",
                 "import runpy, sys; m = runpy.run_path(sys.argv[1], run_name='x'); "
                 "print('streamlit' in sys.modules, str(m['ENV_PADRAO']))", str(SCRIPT)],
                cwd=outra, capture_output=True, text=True, timeout=60, env={**os.environ, "PYTHONPATH": ""},
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            usou_streamlit, env_padrao = r.stdout.strip().split(" ", 1)
            self.assertEqual(usou_streamlit, "False")
            self.assertEqual(Path(env_padrao), RAIZ / ".env")  # o .env é o da raiz, não o da pasta atual


if __name__ == "__main__":
    unittest.main()
