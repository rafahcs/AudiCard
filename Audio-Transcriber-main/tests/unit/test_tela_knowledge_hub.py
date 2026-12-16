"""Tela do Streamlit com a integração ao Knowledge Hub (fase 9.3), via streamlit.testing.

Nada de rede real além do servidor falso em 127.0.0.1: o backend (porta 8000) é interceptado
e nada é gravado em data/ nem no .env.
"""
import json
import unittest
from pathlib import Path
from unittest import mock

from pydantic import SecretStr
from streamlit.testing.v1 import AppTest

from config.settings import settings
from tests.unit.servidor_falso import ServidorFalso, url_sem_servidor

RAIZ = Path(__file__).resolve().parents[2]
APP = str(RAIZ / "app" / "streamlit_app.py")
TOKEN = "khub_TESTE001_TOKEN-segredo_abcdefghijklmnopqrstuvwxyz0123456789"
ENVIAR = "Enviar ao Knowledge Hub"


class RespostaFalsa:
    def __init__(self, status, dados):
        self.status_code = status
        self._dados = dados

    def json(self):
        return self._dados


def relato(arquivo="data\\reports\\2026-12-14_abcd1234.json", texto="Botão de login não responde."):
    return {
        "relator": "Maria", "status": "Bruto", "prioridade": "alta", "data": "2026-12-14T10:30:00",
        "origem": "frontend", "url": "https://sistema.exemplo/login", "relato": texto,
        "resposta_dev": None, "file": arquivo,
    }


def botao(at, rotulo):
    achados = [b for b in at.button if b.label == rotulo]
    return achados[0] if achados else None


def textos(at):
    """Todo o texto visível (corpo e barra lateral)."""
    partes = []
    for grupo in (at.markdown, at.warning, at.error, at.success, at.info, at.caption, at.text):
        partes += [str(e.value) for e in grupo]
    return "\n".join(partes)


class Base(unittest.TestCase):
    def setUp(self):
        self.srv = ServidorFalso()
        self.srv.__enter__()
        self.addCleanup(self.srv.__exit__, None, None, None)
        self.srv.rotas[("GET", "/api/v1/usuarios/me")] = (200, {"id": 1, "nome": "Ana Souza", "email": "a@x"})
        self.srv.rotas[("POST", "/api/v1/relatos")] = (201, {"id": 7})
        self.estruturar = RespostaFalsa(200, relato("data\\reports\\2026-12-15_outro0002.json", "Outro relato."))

        def get(url, *a, **k):
            return RespostaFalsa(200, {"transcription_available": True, "ai_available": True})

        def post(url, *a, **k):
            return self.estruturar

        for alvo, falso in (("requests.get", get), ("requests.post", post)):
            p = mock.patch(alvo, side_effect=falso)
            p.start()
            self.addCleanup(p.stop)
        self.configurar(self.srv.url, TOKEN)

    def configurar(self, url, token):
        for campo, valor in (("knowledge_hub_url", url), ("knowledge_hub_token", SecretStr(token))):
            p = mock.patch.object(settings, campo, valor)
            p.start()
            self.addCleanup(p.stop)

    def app(self, report=None):
        at = AppTest.from_file(APP, default_timeout=30)
        at.session_state["relator"] = "Maria"
        if report is not None:
            at.session_state["report"] = report
        return at.run()

    def posts(self):
        return [r for r in self.srv.requisicoes if r["metodo"] == "POST"]

    def enviar(self, at):
        botao(at, ENVIAR).click()
        return at.run()


class SemToken(Base):
    def setUp(self):
        super().setUp()
        self.configurar(self.srv.url, "")

    def test_tela_igual_a_atual_e_sem_chamada(self):
        at = self.app(relato())
        self.assertFalse(at.exception)
        self.assertIsNone(botao(at, ENVIAR))
        self.assertEqual(len(at.radio), 0)
        self.assertNotIn("Knowledge Hub", textos(at))
        self.assertEqual([b.label for b in at.button], ["Confirmar e Salvar", "Novo relato"])
        self.assertEqual(self.srv.requisicoes, [])

    def test_confirmar_e_novo_relato_como_antes(self):
        at = self.app(relato())
        botao(at, "Confirmar e Salvar").click()
        at.run()
        self.assertEqual(at.session_state["report"]["status"], "Corrigido")
        self.assertIn("Salvo em: data\\reports\\2026-12-14_abcd1234.json", textos(at))
        botao(at, "Novo relato").click()
        at.run()
        self.assertNotIn("report", at.session_state)
        self.assertEqual(self.srv.requisicoes, [])

    def test_tela_inicial_sem_chamada(self):
        at = self.app()
        self.assertFalse(at.exception)
        self.assertNotIn("Knowledge Hub", textos(at))
        self.assertEqual(self.srv.requisicoes, [])


class BarraLateral(Base):
    def test_conta_conectada(self):
        at = self.app(relato())
        self.assertFalse(at.exception)
        self.assertIn("Knowledge Hub: conectado como **Ana Souza**", [m.value for m in at.sidebar.markdown])
        req = self.srv.requisicoes[0]
        self.assertEqual(req["caminho"], "/api/v1/usuarios/me")
        self.assertEqual(req["cabecalhos"]["Authorization"], "Bearer " + TOKEN)

    def test_nome_escapado_no_markdown(self):
        self.srv.rotas[("GET", "/api/v1/usuarios/me")] = (200, {"nome": "Ana *[x](http://e.com)* $a$ :smile:"})
        at = self.app(relato())
        md = [m.value for m in at.sidebar.markdown if "Knowledge Hub" in m.value][0]
        for perigo in ("\\*", "\\[", "\\]", "\\(", "\\$", "\\:"):
            self.assertIn(perigo, md)
        self.assertNotIn("[x](", md)

    def test_token_recusado(self):
        self.srv.rotas[("GET", "/api/v1/usuarios/me")] = (401, {"detail": "x"})
        at = self.app(relato())
        self.assertIn("Knowledge Hub: token recusado. Conecte de novo.", [w.value for w in at.sidebar.warning])

    def test_indisponivel(self):
        self.configurar(url_sem_servidor(), TOKEN)
        at = self.app(relato())
        self.assertIn("Knowledge Hub: indisponível.", [w.value for w in at.sidebar.warning])
        self.assertFalse(at.exception)

    def test_url_invalida_nao_derruba_a_tela_nem_mostra_o_valor(self):
        self.configurar("http://exemplo.com:9999", TOKEN)
        at = self.app(relato())
        self.assertFalse(at.exception)
        self.assertIn("Knowledge Hub: configuração inválida.", [w.value for w in at.sidebar.warning])
        self.assertNotIn("exemplo.com", textos(at))
        self.assertNotIn(TOKEN, textos(at))
        self.assertIsNotNone(botao(at, "Confirmar e Salvar"))
        self.assertEqual(self.srv.requisicoes, [])

    def test_token_com_formato_invalido(self):
        self.configurar(self.srv.url, "token com espaco\nquebra")
        at = self.app(relato())
        self.assertFalse(at.exception)
        self.assertIn("Knowledge Hub: configuração inválida.", [w.value for w in at.sidebar.warning])
        self.assertNotIn("token com espaco", textos(at))
        self.assertEqual(self.srv.requisicoes, [])

    def test_envio_com_configuracao_invalida(self):
        at = self.app(relato())
        self.configurar("http://exemplo.com:9999", TOKEN)
        self.enviar(at)
        self.assertFalse(at.exception)
        self.assertIn("Configuração do Knowledge Hub inválida", [e.value for e in at.error][0])
        self.assertNotIn("exemplo.com", textos(at))
        self.assertFalse(botao(at, ENVIAR).disabled)
        self.assertEqual(self.posts(), [])

    def test_resultado_guardado_por_60_segundos(self):
        at = self.app(relato())
        at.run()
        at.run()
        contas = [r for r in self.srv.requisicoes if r["caminho"] == "/api/v1/usuarios/me"]
        self.assertEqual(len(contas), 1)
        at.session_state["kh_conta"]["em"] -= 61
        at.run()
        contas = [r for r in self.srv.requisicoes if r["caminho"] == "/api/v1/usuarios/me"]
        self.assertEqual(len(contas), 2)

    def test_token_nao_fica_no_session_state(self):
        at = self.app(relato())
        self.enviar(at)
        guardado = json.dumps({k: str(v) for k, v in at.session_state.filtered_state.items()})
        self.assertNotIn(TOKEN, guardado)
        self.assertNotIn("segredo", guardado)


class Envio(Base):
    def test_envia_valores_editados_sem_confirmar(self):
        at = self.app(relato())
        self.assertEqual(at.radio[0].value, "Só eu")
        at.text_area[0].set_value("Texto REVISADO na tela.")
        at.selectbox[0].set_value("crítica")
        [t for t in at.text_input if t.label == "URL afetada"][0].set_value("https://novo.exemplo/x")
        at.run()
        self.enviar(at)
        self.assertEqual(len(self.posts()), 1)
        req = self.posts()[0]
        corpo = json.loads(req["corpo"])
        self.assertEqual(corpo["conteudo"], "Texto REVISADO na tela.")
        self.assertEqual(corpo["visibilidade"], "privado")
        self.assertEqual(corpo["chave_externa"], "audio-transcriber:2026-12-14_abcd1234.json")
        self.assertEqual(corpo["metadados"]["prioridade"], "crítica")
        self.assertEqual(corpo["metadados"]["url"], "https://novo.exemplo/x")
        self.assertEqual(req["cabecalhos"]["Authorization"], "Bearer " + TOKEN)
        self.assertNotIn("autor_id", corpo)
        self.assertNotIn("fonte", corpo)
        self.assertNotEqual(at.session_state["report"]["status"], "Corrigido")  # não confirmou nada

    def test_todos_os_usuarios_vira_publico(self):
        at = self.app(relato())
        at.radio[0].set_value("Todos os usuários")
        at.run()
        self.enviar(at)
        self.assertEqual(json.loads(self.posts()[0]["corpo"])["visibilidade"], "publico")

    def test_sucesso_desabilita_botao_e_mantem_mensagem_e_edicoes(self):
        at = self.app(relato())
        at.text_area[0].set_value("Edição ainda não confirmada.")
        at.run()
        self.enviar(at)
        self.assertTrue(botao(at, ENVIAR).disabled)
        self.assertIn("Relato enviado ao Knowledge Hub.", [s.value for s in at.success])
        self.assertEqual(at.text_area[0].value, "Edição ainda não confirmada.")
        at.run()  # novo rerun: mensagem, botão e edições continuam
        self.assertTrue(botao(at, ENVIAR).disabled)
        self.assertIn("Relato enviado ao Knowledge Hub.", [s.value for s in at.success])
        self.assertEqual(at.text_area[0].value, "Edição ainda não confirmada.")
        self.assertEqual(len(self.posts()), 1)

    def test_confirmar_e_salvar_depois_do_envio_mantem_tudo(self):
        at = self.app(relato())
        self.enviar(at)
        botao(at, "Confirmar e Salvar").click()
        at.run()
        self.assertTrue(botao(at, ENVIAR).disabled)
        self.assertIn("Relato enviado ao Knowledge Hub.", [s.value for s in at.success])

    def test_repetido_tambem_desabilita(self):
        self.srv.rotas[("POST", "/api/v1/relatos")] = (200, {"id": 7})
        at = self.app(relato())
        self.enviar(at)
        self.assertTrue(botao(at, ENVIAR).disabled)
        self.assertIn(
            "Este relato já tinha sido enviado. Para corrigir, edite no Knowledge Hub.", [i.value for i in at.info]
        )

    def test_falha_mantem_relato_e_permite_repetir(self):
        self.srv.rotas[("POST", "/api/v1/relatos")] = (503, {"detail": "boom"})
        at = self.app(relato())
        at.text_area[0].set_value("Edição que não pode sumir.")
        at.run()
        self.enviar(at)
        self.assertIn(
            "Knowledge Hub indisponível. O relato continua salvo neste computador; tente de novo.",
            [e.value for e in at.error],
        )
        self.assertFalse(botao(at, ENVIAR).disabled)
        self.assertEqual(at.text_area[0].value, "Edição que não pode sumir.")
        self.assertIn("report", at.session_state)
        self.srv.rotas[("POST", "/api/v1/relatos")] = (201, {"id": 7})
        self.enviar(at)
        self.assertTrue(botao(at, ENVIAR).disabled)
        self.assertEqual(len(self.posts()), 2)
        self.assertEqual(json.loads(self.posts()[1]["corpo"])["conteudo"], "Edição que não pode sumir.")
        self.assertFalse(at.error)

    def test_outros_erros_do_servidor(self):
        casos = {
            401: "O Knowledge Hub recusou o token. Conecte de novo.",
            422: "O Knowledge Hub não aceitou os dados do relato. Confira o texto e a URL.",
        }
        for status, msg in casos.items():
            with self.subTest(status=status):
                self.srv.rotas[("POST", "/api/v1/relatos")] = (status, {"detail": "segredo-interno"})
                at = self.app(relato())
                self.enviar(at)
                self.assertIn(msg, [e.value for e in at.error])
                self.assertNotIn("segredo-interno", textos(at))
                self.assertFalse(botao(at, ENVIAR).disabled)

    def test_texto_vazio_nao_e_enviado(self):
        at = self.app(relato())
        at.text_area[0].set_value("   ")
        at.run()
        self.enviar(at)
        self.assertEqual(self.posts(), [])
        self.assertIn("O relato está vazio; não há o que enviar.", [e.value for e in at.error])

    def test_sem_vazar_url_token_ou_excecao(self):
        self.configurar(url_sem_servidor(), TOKEN)
        at = self.app(relato())
        self.enviar(at)
        tudo = textos(at) + " ".join(str(e.value) for e in at.exception)
        for proibido in ("127.0.0.1", "localhost", TOKEN, "Traceback", "Connection", "HTTPConnectionPool"):
            self.assertNotIn(proibido, tudo)
        self.assertFalse(at.exception)


class TrocaDeRelato(Base):
    def test_novo_relato_limpa_envio_e_volta_para_so_eu(self):
        at = self.app(relato())
        at.radio[0].set_value("Todos os usuários")
        at.run()
        self.enviar(at)
        self.assertTrue(botao(at, ENVIAR).disabled)
        botao(at, "Novo relato").click()
        at.run()
        self.assertNotIn("report", at.session_state)
        self.assertNotIn("kh_envio", at.session_state)
        self.assertNotIn("kh_visibilidade", at.session_state)  # a escolha "Todos os usuários" não sobrevive
        # o relato seguinte começa em "Só eu", com o botão habilitado. (Uma nova AppTest: depois de
        # "Novo relato" o AppTest do Streamlit 1.56 falha em qualquer run seguinte, mesmo sem token.)
        at2 = self.app(relato("data\\reports\\2026-12-15_proximo01.json", "Próximo."))
        self.assertEqual(at2.radio[0].value, "Só eu")
        self.assertFalse(botao(at2, ENVIAR).disabled)
        self.enviar(at2)
        self.assertEqual(json.loads(self.posts()[-1]["corpo"])["visibilidade"], "privado")

    def test_estruturar_outro_relato_limpa_envio_e_visibilidade(self):
        at = self.app(relato())
        at.radio[0].set_value("Todos os usuários")
        at.run()
        self.enviar(at)
        # volta para a tela de transcrição e estrutura outro texto
        del at.session_state["report"]
        at.session_state["transcript"] = "Outro texto qualquer."
        at.run()
        [b for b in at.button if b.label == "Estruturar Relato"][0].click()
        at.run()
        self.assertEqual(at.session_state["report"]["file"], "data\\reports\\2026-12-15_outro0002.json")
        self.assertEqual(at.radio[0].value, "Só eu")
        self.assertFalse(botao(at, ENVIAR).disabled)
        self.assertNotIn("Relato enviado ao Knowledge Hub.", [s.value for s in at.success])
        self.enviar(at)
        self.assertEqual(json.loads(self.posts()[-1]["corpo"])["visibilidade"], "privado")

    def test_estado_do_envio_pertence_ao_relato(self):
        at = self.app(relato())
        self.enviar(at)
        at.session_state["report"] = relato("data\\reports\\2026-12-15_outro0002.json", "Outro.")
        at.run()
        self.assertFalse(botao(at, ENVIAR).disabled)
        self.assertNotIn("Relato enviado ao Knowledge Hub.", [s.value for s in at.success])


if __name__ == "__main__":
    unittest.main()
