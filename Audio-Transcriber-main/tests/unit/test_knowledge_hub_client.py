import importlib.util
import json
import logging
import os
import tempfile
import traceback
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from services import knowledge_hub_client as kh
from services.knowledge_hub_client import ErroDeConfiguracao, KnowledgeHubClient
from tests.unit.servidor_falso import ServidorFalso, url_sem_servidor

TOKEN = "khub_AbCd1234_SEGREDO-do-token_0123456789"
RELATO = {
    "relator": "Ana",
    "relato": "O botão de salvar não responde na tela de cadastro",
    "prioridade": "alta",
    "origem": "frontend",
    "status": "Bruto",
    "data": "2026-12-01T10:30:00",
    "url": "http://exemplo.local/cadastro",
    "resposta_dev": None,
    "file": r"C:\Users\x\data\reports\2026-12-01_ab12cd34.json",
}
RAIZ = Path(__file__).resolve().parents[2]


def servidor(**rotas):
    s = ServidorFalso()
    s.rotas.update(rotas)
    return s


class CorpoECabecalhos(unittest.TestCase):
    def test_corpo_e_cabecalhos(self):
        with servidor() as s:
            s.rotas[("POST", "/api/v1/relatos")] = (201, {"id": 7})
            r = KnowledgeHubClient(s.url, TOKEN).enviar(RELATO, "publico")
            req = s.requisicoes[0]
        self.assertTrue(r.sucesso)
        self.assertFalse(r.repetido)
        self.assertEqual(r.mensagem, "Relato enviado ao Knowledge Hub.")
        self.assertEqual(req["cabecalhos"]["Authorization"], "Bearer " + TOKEN)
        self.assertIn("application/json", req["cabecalhos"]["Content-Type"])
        corpo = json.loads(req["corpo"])
        self.assertEqual(corpo["titulo"], RELATO["relato"])
        self.assertEqual(corpo["conteudo"], RELATO["relato"])
        self.assertEqual(corpo["visibilidade"], "publico")
        self.assertEqual(corpo["chave_externa"], "audio-transcriber:2026-12-01_ab12cd34.json")
        self.assertEqual(
            corpo["metadados"],
            {
                "relator": "Ana", "arquivo": "2026-12-01_ab12cd34.json", "status": "Corrigido",
                "prioridade": "alta", "origem": "frontend", "url": "http://exemplo.local/cadastro",
            },
        )
        self.assertNotIn("autor_id", corpo)
        self.assertNotIn("fonte", corpo)

    def test_visibilidade_padrao_privado_e_invalida(self):
        with servidor() as s:
            s.rotas[("POST", "/api/v1/relatos")] = (201, {"id": 1})
            c = KnowledgeHubClient(s.url, TOKEN)
            c.enviar(RELATO)
            self.assertEqual(json.loads(s.requisicoes[0]["corpo"])["visibilidade"], "privado")
            r = c.enviar(RELATO, "todos")
            self.assertFalse(r.sucesso)
            self.assertEqual(len(s.requisicoes), 1)

    def test_chave_externa_so_nome_do_arquivo(self):
        for arquivo in (r"C:\a\b\x.json", "/home/a/b/x.json", r"data\reports/x.json", "x.json"):
            self.assertEqual(kh.chave_externa_de(arquivo), "audio-transcriber:x.json", arquivo)

    def test_sem_nome_de_arquivo_valido_nao_envia(self):
        with servidor() as s:
            c = KnowledgeHubClient(s.url, TOKEN)
            for arquivo in (None, "", "   ", "pasta/", "..", "a b.json", "x\n.json", 5, "a" * 200):
                r = c.enviar({**RELATO, "file": arquivo})
                self.assertFalse(r.sucesso, arquivo)
                self.assertEqual(r.mensagem, kh.MSG_SEM_ARQUIVO)
            self.assertEqual(s.requisicoes, [])

    def test_texto_vazio_nao_envia(self):
        with servidor() as s:
            r = KnowledgeHubClient(s.url, TOKEN).enviar({**RELATO, "relato": "  \n"})
            self.assertFalse(r.sucesso)
            self.assertEqual(s.requisicoes, [])

    def test_metadados_so_valores_aceitos(self):
        relato = {**RELATO, "prioridade": ["x"], "origem": 3, "url": "u" * 5000, "relator": "", "resposta_dev": "ok"}
        with servidor() as s:
            s.rotas[("POST", "/api/v1/relatos")] = (201, {"id": 1})
            KnowledgeHubClient(s.url, TOKEN).enviar(relato)
            meta = json.loads(s.requisicoes[0]["corpo"])["metadados"]
        self.assertEqual(meta["status"], "Corrigido")
        self.assertEqual(len(meta["url"]), 1000)
        self.assertEqual(meta["resposta_dev"], "ok")
        for k in ("prioridade", "origem", "relator"):
            self.assertNotIn(k, meta)
        for v in meta.values():
            self.assertIsInstance(v, str)


class Data(unittest.TestCase):
    def test_sem_fuso_recebe_fuso_local(self):
        r = kh.ocorrido_em_de("2026-12-01T10:30:00")
        dt = datetime.fromisoformat(r)
        self.assertIsNotNone(dt.utcoffset())
        self.assertEqual(dt.replace(tzinfo=None), datetime(2026, 12, 1, 10, 30))
        self.assertEqual(dt.utcoffset(), datetime(2026, 12, 1, 10, 30).astimezone().utcoffset())

    def test_com_fuso_e_mantida(self):
        self.assertEqual(kh.ocorrido_em_de("2026-12-01T10:30:00-03:00"), "2026-12-01T10:30:00-03:00")
        self.assertEqual(kh.ocorrido_em_de("2026-12-01T10:30:00+00:00"), "2026-12-01T10:30:00+00:00")

    def test_ausente_ou_invalida_omite_o_campo(self):
        for data in (None, "", "ontem", 5, "2026-13-45T00:00:00"):
            self.assertIsNone(kh.ocorrido_em_de(data), data)
        with servidor() as s:
            s.rotas[("POST", "/api/v1/relatos")] = (201, {"id": 1})
            KnowledgeHubClient(s.url, TOKEN).enviar({**RELATO, "data": "lixo"})
            self.assertNotIn("ocorrido_em", json.loads(s.requisicoes[0]["corpo"]))

    def test_ocorrido_em_vai_no_corpo_com_fuso(self):
        with servidor() as s:
            s.rotas[("POST", "/api/v1/relatos")] = (201, {"id": 1})
            KnowledgeHubClient(s.url, TOKEN).enviar(RELATO)
            enviado = json.loads(s.requisicoes[0]["corpo"])["ocorrido_em"]
        self.assertIsNotNone(datetime.fromisoformat(enviado).utcoffset())


class Titulo(unittest.TestCase):
    """Mesma regra M4 de `titulo_de` do Knowledge Hub (80 caracteres, último espaço, reticências)."""

    def test_curto_e_normaliza_espacos(self):
        self.assertEqual(kh.titulo_de("  um   texto\ncurto "), "um texto curto")
        self.assertEqual(kh.titulo_de("a" * 80), "a" * 80)

    def test_corta_no_ultimo_espaco(self):
        texto = " ".join(["palavra"] * 20)  # 7*20 + 19 = 159 caracteres
        esperado = " ".join(["palavra"] * 10) + "…"  # 79 caracteres + reticências
        self.assertEqual(kh.titulo_de(texto), esperado)

    def test_corte_exato_em_espaco(self):
        texto = "a" * 79 + " " + "b" * 20
        self.assertEqual(kh.titulo_de(texto), "a" * 79 + "…")

    def test_sem_espaco_corta_em_80(self):
        self.assertEqual(kh.titulo_de("x" * 200), "x" * 80 + "…")

    def test_titulo_enviado(self):
        with servidor() as s:
            s.rotas[("POST", "/api/v1/relatos")] = (201, {"id": 1})
            KnowledgeHubClient(s.url, TOKEN).enviar({**RELATO, "relato": "x" * 200})
            corpo = json.loads(s.requisicoes[0]["corpo"])
        self.assertEqual(corpo["titulo"], "x" * 80 + "…")
        self.assertEqual(corpo["conteudo"], "x" * 200)


class Erros(unittest.TestCase):
    def _enviar(self, resposta):
        with servidor() as s:
            s.rotas[("POST", "/api/v1/relatos")] = resposta
            return KnowledgeHubClient(s.url, TOKEN).enviar(RELATO)

    def test_tabela_de_mensagens(self):
        casos = [
            ((201, {"id": 1}), True, False, "Relato enviado ao Knowledge Hub."),
            ((200, {"id": 1}), True, True, "Este relato já tinha sido enviado. Para corrigir, edite no Knowledge Hub."),
            ((401, {"detail": "token"}), False, False, "O Knowledge Hub recusou o token. Conecte de novo."),
            ((422, {"detail": [{"msg": "x"}]}), False, False,
             "O Knowledge Hub não aceitou os dados do relato. Confira o texto e a URL."),
            ((500, {"detail": "boom"}), False, False,
             "Knowledge Hub indisponível. O relato continua salvo neste computador; tente de novo."),
            ((503, {"detail": "disputa"}), False, False,
             "Knowledge Hub indisponível. O relato continua salvo neste computador; tente de novo."),
            ((403, {}), False, False, "Não foi possível enviar o relato."),
            ((404, {}), False, False, "Não foi possível enviar o relato."),
        ]
        for resposta, sucesso, repetido, msg in casos:
            r = self._enviar(resposta)
            self.assertEqual((r.sucesso, r.repetido, r.mensagem), (sucesso, repetido, msg), resposta[0])

    def test_sem_conexao(self):
        r = KnowledgeHubClient(url_sem_servidor(), TOKEN).enviar(RELATO)
        self.assertFalse(r.sucesso)
        self.assertEqual(r.mensagem, kh.MSG_INDISPONIVEL)

    def test_tempo_esgotado(self):
        with servidor() as s:
            s.rotas[("POST", "/api/v1/relatos")] = (201, {"id": 1})
            s.atrasar(1.5)
            with mock.patch.object(kh, "TEMPO_LIMITE", (1, 0.3)):
                r = KnowledgeHubClient(s.url, TOKEN).enviar(RELATO)
        self.assertEqual((r.sucesso, r.mensagem), (False, kh.MSG_INDISPONIVEL))

    def test_resposta_que_nao_e_json(self):
        for resposta in ((201, b"<html>ok</html>"), (200, b""), (200, [1, 2]), (201, {"sem": "id"}), (201, b"\xff\xfe")):
            r = self._enviar(resposta)
            self.assertFalse(r.sucesso, resposta)
            self.assertEqual(r.mensagem, kh.MSG_OUTRO)
        r = self._enviar((500, b"<html>erro</html>"))
        self.assertEqual(r.mensagem, kh.MSG_INDISPONIVEL)

    def test_redirecionamento_nao_e_seguido(self):
        with servidor() as alvo, servidor() as s:
            alvo.rotas[("POST", "/api/v1/relatos")] = (201, {"id": 1})
            alvo.rotas[("GET", "/api/v1/usuarios/me")] = (200, {"nome": "Ana"})
            for codigo in (301, 302, 307, 308):
                destino = {"Location": alvo.url + "/api/v1/relatos"}
                s.rotas[("POST", "/api/v1/relatos")] = (codigo, {}, destino)
                s.rotas[("GET", "/api/v1/usuarios/me")] = (codigo, {}, destino)
                c = KnowledgeHubClient(s.url, TOKEN)
                self.assertEqual(c.enviar(RELATO).mensagem, kh.MSG_OUTRO, codigo)
                self.assertEqual(c.conta().estado, "indisponivel", codigo)
            self.assertEqual(alvo.requisicoes, [])  # o token nunca chegou ao destino do redirecionamento


class Conta(unittest.TestCase):
    def _conta(self, resposta, **extra):
        with servidor() as s:
            s.rotas[("GET", "/api/v1/usuarios/me")] = resposta
            return KnowledgeHubClient(s.url, TOKEN).conta()

    def test_conectado(self):
        r = self._conta((200, {"id": 1, "nome": "Ana Souza", "email": "a@x"}))
        self.assertEqual((r.estado, r.nome), ("conectado", "Ana Souza"))

    def test_recusado(self):
        r = self._conta((401, {"detail": "x"}))
        self.assertEqual((r.estado, r.nome, r.mensagem), ("recusado", None, kh.MSG_RECUSADO))

    def test_indisponivel(self):
        for resposta in ((500, {}), (503, {}), (403, {}), (200, b"nao e json"), (200, {"nome": 5}), (200, [])):
            self.assertEqual(self._conta(resposta).estado, "indisponivel", resposta)
        self.assertEqual(KnowledgeHubClient(url_sem_servidor(), TOKEN).conta().estado, "indisponivel")

    def test_envia_o_token(self):
        with servidor() as s:
            s.rotas[("GET", "/api/v1/usuarios/me")] = (200, {"nome": "Ana"})
            KnowledgeHubClient(s.url, TOKEN).conta()
            self.assertEqual(s.requisicoes[0]["cabecalhos"]["Authorization"], "Bearer " + TOKEN)


class Configuracao(unittest.TestCase):
    def test_urls_aceitas(self):
        for url, base in (
            ("http://127.0.0.1:8010", "http://127.0.0.1:8010"),
            ("http://127.0.0.1:8010/", "http://127.0.0.1:8010"),
            ("http://localhost:8010", "http://localhost:8010"),
            ("http://LOCALHOST", "http://LOCALHOST"),
            ("http://[::1]:8010/", "http://[::1]:8010"),
            ("  http://127.0.0.1:1  ", "http://127.0.0.1:1"),
        ):
            self.assertEqual(kh.validar_url(url), base, url)

    def test_urls_recusadas_sem_enviar_o_token(self):
        ruins = [
            "https://127.0.0.1:8010", "http://example.com", "http://192.168.0.5:8010", "http://0.0.0.0:8010",
            "http://user:pass@127.0.0.1:8010", "http://user@127.0.0.1:8010", "http://127.0.0.1@evil.com",
            "http://127.0.0.1:8010@evil.com", "http://127.0.0.1.evil.com", "http://evil.com/127.0.0.1",
            "http://127.0.0.1:99999", "http://127.0.0.1:abc", "http://127.0.0.1:", "http://127.0.0.1:0",
            "http://127.0.0.1:8010?x=1", "http://127.0.0.1:8010#frag", "http://127.0.0.1:8010/api",
            "http://127.0.0.1\\@evil.com", "http://127.0.0.1 .evil.com", "ftp://127.0.0.1", "127.0.0.1:8010",
            "", "   ", None, 5, "http://127.0.0.1\n:8010", "http://localhost.evil.com", "http:///",
            "http://127.0.0.1:8010/\x00", "http://[::1", "http://127.0.0.1:8010/?",
        ]
        for url in ruins:
            with self.assertRaises(ErroDeConfiguracao, msg=repr(url)):
                KnowledgeHubClient(url, TOKEN)

    def test_token_invalido_vira_erro_de_configuracao_sem_eco(self):
        for token in ("", "   ", "tem espaco", "quebra\nde-linha", "com\r\n", "açúcar", "tab\tx", None, 5, "x" * 3 + "\x00"):
            with self.assertRaises(ErroDeConfiguracao) as ctx:
                KnowledgeHubClient("http://127.0.0.1:8010", token)
            self.assertNotIn("espaco", str(ctx.exception))
            self.assertNotIn("açúcar", str(ctx.exception))

    def test_aceita_secretstr(self):
        from pydantic import SecretStr

        with servidor() as s:
            s.rotas[("GET", "/api/v1/usuarios/me")] = (200, {"nome": "Ana"})
            KnowledgeHubClient(s.url, SecretStr(TOKEN)).conta()
            self.assertEqual(s.requisicoes[0]["cabecalhos"]["Authorization"], "Bearer " + TOKEN)

    def test_proxy_do_ambiente_e_ignorado(self):
        proxy_morto = url_sem_servidor()
        with servidor() as s, mock.patch.dict(
            os.environ, {"HTTP_PROXY": proxy_morto, "http_proxy": proxy_morto, "ALL_PROXY": proxy_morto}
        ):
            s.rotas[("GET", "/api/v1/usuarios/me")] = (200, {"nome": "Ana"})
            r = KnowledgeHubClient(s.url, TOKEN).conta()
            self.assertEqual(r.estado, "conectado")
            self.assertEqual(len(s.requisicoes), 1)

    def test_de_configuracao(self):
        class Fake:
            knowledge_hub_url = "http://127.0.0.1:8010"
            knowledge_hub_token = TOKEN

        self.assertIsInstance(KnowledgeHubClient.de_configuracao(Fake()), KnowledgeHubClient)
        Fake.knowledge_hub_url = "https://x.com"
        with self.assertRaises(ErroDeConfiguracao):
            KnowledgeHubClient.de_configuracao(Fake())


class SegredoNaoVaza(unittest.TestCase):
    def test_token_ausente_de_mensagens_excecoes_repr_e_log(self):
        saidas = []
        with servidor() as s, self.assertLogs(level=logging.DEBUG) as logs:
            logging.getLogger("urllib3").setLevel(logging.DEBUG)
            logging.getLogger().setLevel(logging.DEBUG)
            c = KnowledgeHubClient(s.url, TOKEN)
            saidas += [repr(c), str(c), repr(c._transporte)]
            for resposta in ((201, {"id": 1}), (200, {"id": 1}), (401, {}), (422, {}), (500, {}), (302, {}), (201, b"x")):
                s.rotas[("POST", "/api/v1/relatos")] = resposta
                r = c.enviar(RELATO)
                saidas += [repr(r), r.mensagem]
            s.rotas[("GET", "/api/v1/usuarios/me")] = (200, {"nome": "Ana"})
            saidas.append(repr(c.conta()))
        ruim = KnowledgeHubClient(url_sem_servidor(), TOKEN)
        r = ruim.enviar(RELATO)
        saidas += [repr(r), repr(ruim.conta())]
        # erro de configuração com o token no meio do texto
        try:
            KnowledgeHubClient("http://127.0.0.1:8010", "com espaco " + TOKEN)
        except ErroDeConfiguracao as e:
            saidas += [str(e), repr(e), "".join(traceback.format_exception(e))]
            self.assertIsNone(e.__cause__)
        try:
            KnowledgeHubClient("http://127.0.0.1@evil.com/" + TOKEN, TOKEN)
        except ErroDeConfiguracao as e:
            saidas += [str(e), "".join(traceback.format_exception(e))]
            self.assertIsNone(e.__cause__)
        saidas += [f"{x.name}|{x.getMessage()}" for x in logs.records]
        self.assertTrue(logs.records)
        for texto in saidas:
            self.assertNotIn("SEGREDO", texto)
            self.assertNotIn(TOKEN, texto)
            self.assertNotIn("Bearer", texto)
        # o log não leva o texto do relato
        self.assertFalse(any("botão de salvar" in x.getMessage() for x in logs.records))

    def test_falha_de_rede_nao_encadeia_excecao(self):
        # A exceção do requests cita a URL e pode citar cabeçalhos; nada disso sai do cliente.
        c = KnowledgeHubClient(url_sem_servidor(), TOKEN)
        with self.assertNoLogs("urllib3.connectionpool", level=logging.ERROR):
            self.assertFalse(c.enviar(RELATO).sucesso)


class SettingsSemEnv(unittest.TestCase):
    def _carregar(self, pasta):
        antigo = os.getcwd()
        os.chdir(pasta)
        try:
            spec = importlib.util.spec_from_file_location("settings_isolado", RAIZ / "config" / "settings.py")
            modulo = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(modulo)
            return modulo
        finally:
            os.chdir(antigo)

    def test_sem_env_carrega_com_padroes(self):
        with tempfile.TemporaryDirectory() as pasta, mock.patch.dict(os.environ):
            os.environ.pop("KNOWLEDGE_HUB_TOKEN", None)
            os.environ.pop("KNOWLEDGE_HUB_URL", None)
            s = self._carregar(pasta).settings
        self.assertEqual(s.knowledge_hub_url, "http://127.0.0.1:8010")
        self.assertEqual(s.knowledge_hub_token.get_secret_value(), "")
        self.assertEqual(s.log_level, "INFO")
        self.assertEqual(s.data_dir, "data")

    def test_com_env_aceita_as_duas_chaves_e_oculta_o_token(self):
        with tempfile.TemporaryDirectory() as pasta, mock.patch.dict(os.environ):
            os.environ.pop("KNOWLEDGE_HUB_TOKEN", None)
            os.environ.pop("KNOWLEDGE_HUB_URL", None)
            Path(pasta, ".env").write_text(
                f"KNOWLEDGE_HUB_URL=http://127.0.0.1:9\nKNOWLEDGE_HUB_TOKEN={TOKEN}\n", encoding="utf-8"
            )
            s = self._carregar(pasta).settings
        self.assertEqual(s.knowledge_hub_url, "http://127.0.0.1:9")
        self.assertEqual(s.knowledge_hub_token.get_secret_value(), TOKEN)
        self.assertNotIn("SEGREDO", repr(s) + str(s))


if __name__ == "__main__":
    unittest.main()
