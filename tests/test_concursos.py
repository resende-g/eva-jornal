"""Sem rede: os feeds são amostras reais, recortadas, em tests/fixtures/."""
import copy
import datetime
import gzip
import io
import pathlib
import re
import sys
import tempfile
import unittest
import urllib.error
import xml.etree.ElementTree as ET
from unittest import mock

RAIZ = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
import concursos as C

AMOSTRAS = RAIZ / "tests" / "fixtures"
AGORA = datetime.datetime(2027, 1, 1, 6, 0, tzinfo=C.FUSO)
REGRAS = C.ler_regras(C.PASTA / "regras.yaml")
CURADORIA = C.validar(C.ler_yaml(C.PASTA / "curadoria.yaml"))


def amostra(arquivo, formato, url="https://site.exemplo/", grupo="concursos", pular=()):
    return C.ler({"nome": "Fonte", "grupo": grupo, "formato": formato, "pular": pular}, (AMOSTRAS / arquivo).read_bytes(), url)


def nota(titulo="Concurso da Bahia", link="https://a.exemplo/1", **mais):
    return {"titulo": titulo, "link": link, "fonte": "Fonte", "grupo": "concursos", "resumo": "", "texto": "", "data": AGORA, **mais}


def vaga(titulo="Analista de Segurança da Informação", **mais):
    return nota(titulo, grupo="vagas", **mais)


def colhidas(*itens, falha=None, nome="Fonte"):
    return [({"nome": nome, "grupo": "concursos"}, list(itens), falha)]


class Leitura(unittest.TestCase):
    def test_rss(self):
        n = amostra("rss_estrategia.xml", "rss")
        self.assertEqual(len(n), 3)
        self.assertTrue(n[0]["titulo"].startswith("Discursiva Procon-ES"))
        self.assertEqual(n[0]["data"].astimezone(C.FUSO).date(), datetime.date(2026, 12, 31))

    def test_pular_pelo_link(self):
        todos, sem = amostra("rss_jc.xml", "rss"), amostra("rss_jc.xml", "rss", pular=["/ofertas/"])
        self.assertEqual(len(todos) - len(sem), 1)

    def test_sitemap_e_sitemap_compactado(self):
        self.assertEqual(len(amostra("sitemap_direcao.xml", "sitemap")), 2)
        bruto = gzip.compress((AMOSTRAS / "sitemap_folha.xml").read_bytes())
        n = C.ler({"nome": "F", "grupo": "concursos", "formato": "sitemap", "pular": []}, bruto, "https://x.exemplo/")
        self.assertEqual(len(n), 3)   # a capa do site não tem título e fica fora

    def test_wordpress(self):
        n = amostra("wordpress_gran.json", "wordpress")[0]
        self.assertEqual(n["link"], "https://blog.grancursosonline.com.br/concurso-bacen/")
        self.assertIn("finalmente foi publicado", n["resumo"])

    def test_pci_so_do_estado_pedido(self):
        ba = amostra("pci.html", "pci", "https://www.pciconcursos.com.br/concursos/nordeste/#BA")
        self.assertEqual({n["uf"] for n in ba}, {"BA"})
        self.assertEqual(len(ba), 3)
        self.assertIn("nível superior", ba[0]["resumo"])
        self.assertIsNone(ba[0]["data"])
        self.assertEqual(len(amostra("pci.html", "pci", "https://www.pciconcursos.com.br/concursos/nordeste/")), 4)

    def test_fgv(self):
        self.assertIn("https://conhecimento.fgv.br/concursos/bcb26", [n["link"] for n in amostra("fgv.html", "fgv", "https://conhecimento.fgv.br/concursos")])

    def test_diario_nao_leva_o_trecho_com_nomes(self):
        n = amostra("diario.json", "diario")[0]
        self.assertIn("06/11/2026", n["titulo"])
        self.assertNotIn("pessoa", str(n))

    def test_vagas(self):
        g = amostra("gupy.json", "gupy", grupo="vagas")
        self.assertEqual([n["modelo"] for n in g], ["remoto", "presencial"])
        r = amostra("remotar.json", "remotar", grupo="vagas")
        self.assertEqual((r[0]["empresa"], r[0]["modelo"], r[0]["salario"]), ("InterOp", "remoto", []))
        v = amostra("vibe.html", "vibe", "https://vagas.exemplo/vagas/para/x.md", "vagas")
        self.assertEqual((v[1]["salario"], v[1]["modelo"]), ([1700, 1874], "presencial"))
        self.assertTrue(v[2]["link"].startswith("https://vagas.exemplo/vagas/"))


class Extracao(unittest.TestCase):
    def valores(self, titulo, resumo="", **mais):
        return {k: v["valor"] for k, v in C.extrair(nota(titulo, resumo=resumo, **mais), REGRAS["concursos"]["bancas"]).items()}

    def test_acha_o_que_esta_escrito(self):
        v = self.valores("Concurso X: 2.700 vagas e até R$ 9,7 mil", "A banca é a FCC. Inscrições de 11/01 a 19/02/2027.")
        self.assertEqual(v, {"vagas": "2.700", "salario": "até R$ 9,7 mil", "banca": "FCC", "inscricoes": "de 11/01 a 19/02/2027"})

    def test_nao_supoe(self):
        self.assertEqual(self.valores("Concurso TJ BA: edital em planejamento"), {})
        self.assertEqual(self.valores("Edital sai", "A taxa é de R$ 100,00. O orçamento é de R$ 3 milhões."), {})

    def test_todo_campo_leva_o_aviso(self):
        for v in C.extrair(nota("Concurso com 10 vagas e R$ 5.000,00"), []).values():
            self.assertEqual(v["aviso"], "extraído automaticamente, conferir")


class Filtro(unittest.TestCase):
    def passa(self, titulo, resumo=""):
        return C.filtrar_concurso(nota(titulo, resumo=resumo), REGRAS["concursos"])

    def test_inclui_sem_ligar_para_acento(self):
        self.assertEqual(self.passa("SELECAO NIVEL SUPERIOR em salvador"), ["nível superior", "Salvador"])

    def test_palavra_inteira(self):
        self.assertIsNone(self.passa("Prefeitura de Bauru abre seleção"))     # BA não casa com Bauru

    def test_exclui(self):
        self.assertIsNone(self.passa("Concurso na Bahia exige OAB"))
        self.assertIsNone(self.passa("Concurso na Bahia", "nível fundamental"))
        self.assertTrue(self.passa("Concurso na Bahia", "nível fundamental, nível superior"))


class Nota(unittest.TestCase):
    def nota(self, *a, **k):
        return C.classificar(vaga(*a, **k), REGRAS["vagas"])

    def test_remoto_junior_da_area(self):
        r = self.nota("Analista de Cibersegurança Júnior", modelo="remoto")
        self.assertEqual((r["nota"], r["pontos"]), ("A", 7))
        self.assertEqual(r["regras"], ["+3 remoto", "+2 área-alvo: cibersegurança", "+2 nível inicial"])

    def test_salvador_soma_e_fora_vira_d(self):
        self.assertEqual(self.nota(modelo="presencial", cidade="Salvador")["nota"], "B")
        for m in ("presencial", "híbrido"):
            r = self.nota(modelo=m, cidade="São Paulo")
            self.assertEqual((r["nota"], r["regras"][0]), ("D", f"vira D: {m} fora de Salvador (São Paulo)"))

    def test_salario(self):
        self.assertEqual(self.nota(modelo="remoto", salario=[1700, 1874])["nota"], "D")
        self.assertEqual(self.nota(modelo="remoto", salario=[3000, 4000])["nota"], "A")

    def test_oab_obrigatoria_mas_nao_qualquer_mencao(self):
        self.assertEqual(self.nota("Analista LGPD", modelo="remoto", texto="OAB ativa")["nota"], "D")
        self.assertEqual(self.nota("Analista LGPD", modelo="remoto", texto="Desejável conhecer eventos da OAB")["nota"], "B")

    def test_descontos(self):
        for t in ("Analista de Segurança da Informação Sênior", "Coordenador de Segurança da Informação", "Especialista em Segurança da Informação"):
            self.assertEqual(self.nota(t, modelo="remoto")["nota"], "D", t)
        r = self.nota(modelo="remoto", texto="Ter 5 anos de experiência")
        self.assertIn("-2 pede 4 anos ou mais", r["regras"])

    def test_fora_da_area(self):
        self.assertIsNone(self.nota("Auxiliar de segurança noturno", modelo="remoto"))
        self.assertIsNone(self.nota("Tutor de Medicina", modelo="remoto"))
        self.assertTrue(self.nota("Tutor de Programação", modelo="remoto"))


class Duplicatas(unittest.TestCase):
    def rodar(self, *itens, antes=None, agora=AGORA, curadoria=CURADORIA, falha=None):
        radar, estado = antes or ([], {})
        return C.atualizar(curadoria, REGRAS, radar, estado, colhidas(*itens, falha=falha), agora)

    def test_mesmo_link_com_rastreio_e_mesmo_titulo(self):
        radar, _ = self.rodar(nota(link="https://www.a.exemplo/1/?utm_source=x"), nota(link="https://a.exemplo/1"),
                              nota("Concurso da BAHIA!", "https://b.exemplo/9"))
        self.assertEqual(len(radar), 1)

    def test_vaga_igual_de_outra_empresa_nao_e_duplicata(self):
        radar, _ = self.rodar(vaga(link="https://a.exemplo/1", empresa="A", modelo="remoto"), vaga(link="https://a.exemplo/2", empresa="B", modelo="remoto"))
        self.assertEqual(len(radar), 2)

    def test_dia_sem_novidade_nao_grava(self):
        um = self.rodar(nota())
        self.assertIsNone(self.rodar(nota(), antes=um, agora=AGORA + datetime.timedelta(hours=3)))
        self.assertIsNone(self.rodar(antes=um, agora=AGORA + datetime.timedelta(hours=3)))

    def test_item_velho_sai_e_nao_volta(self):
        um = self.rodar(nota())
        depois = AGORA + datetime.timedelta(days=40)
        radar, estado = self.rodar(nota("Outro na Bahia", "https://a.exemplo/2", data=depois), antes=um, agora=depois)
        self.assertEqual([i["titulo"] for i in radar], ["Outro na Bahia"])
        self.assertIsNone(self.rodar(nota(), antes=(radar, estado), agora=depois))

    def test_fonte_que_cai_e_volta(self):
        um = self.rodar(nota())
        radar, caiu = self.rodar(antes=um, falha="URLError: fora do ar")
        self.assertEqual(len(radar), 1)
        self.assertIn("Fonte", caiu["falhas"])
        self.assertIsNone(self.rodar(antes=(radar, caiu), falha="TimeoutError: outra mensagem"))
        self.assertIn("Fonte com problema: Fonte", C.fazer_feed(CURADORIA, radar, caiu))
        self.assertIn("fora do ar", C.fazer_texto(CURADORIA, radar, caiu, AGORA))
        self.assertEqual(self.rodar(nota(), antes=(radar, caiu))[1]["falhas"], {})

    def test_mudanca_na_curadoria(self):
        um = self.rodar(nota())
        nova = copy.deepcopy(CURADORIA)
        nova["concursos"][0]["inscricao"]["taxa"] = "R$ 1,00"
        _, estado = self.rodar(nota(), antes=um, curadoria=nova)
        self.assertEqual(estado["mudancas"][0]["texto"], "Banco Central do Brasil — BCB: mudou inscricao")

    def test_uma_fonte_quebrada_nao_para_as_outras(self):
        fontes = C.ler_fontes("concursos | Boa | rss | https://boa.exemplo/\nconcursos | Ruim | rss | https://ruim.exemplo/")

        def trazer(url):
            if "ruim" in url:
                raise OSError("caiu")
            return (AMOSTRAS / "rss_jc.xml").read_bytes()
        boa, ruim = C.colher(fontes, [], trazer)
        self.assertEqual((len(boa[1]), boa[2], ruim[1], ruim[2]), (3, None, [], "OSError: caiu"))


class Prazos(unittest.TestCase):
    def test_o_dia_e_o_de_salvador(self):
        # 1h da manhã do dia 2 em UTC ainda é dia 1º em Salvador
        agora = datetime.datetime(2027, 1, 2, 1, 0, tzinfo=datetime.timezone.utc).astimezone(C.FUSO)
        p = C.prazos(CURADORIA, agora.date())[0]
        self.assertEqual((p["data"], p["dias"]), ("2027-01-04", 3))

    def test_ate_sete_dias(self):
        hoje = datetime.date(2027, 1, 4)
        self.assertEqual({p["dias"] for p in C.prazos(CURADORIA, hoje, 7)}, {0, 1, 2, 7})

    def test_prazo_que_entra_na_semana_e_novidade(self):
        radar, estado = C.atualizar(CURADORIA, REGRAS, [], {}, colhidas(), AGORA)
        self.assertIsNone(C.atualizar(CURADORIA, REGRAS, radar, estado, colhidas(), AGORA + datetime.timedelta(days=1)))
        _, e = C.atualizar(CURADORIA, REGRAS, radar, estado, colhidas(), AGORA + datetime.timedelta(days=3))
        self.assertTrue(any(k.startswith("pge-ba-2026|2027-01-11") for k in e["prazos"]))


class Validacao(unittest.TestCase):
    def erro(self, mexer):
        c = copy.deepcopy(CURADORIA)
        mexer(c)
        with self.assertRaises(C.Erro) as e:
            C.validar(c)
        return str(e.exception)

    def test_mensagens_claras(self):
        casos = [
            (lambda c: c["concursos"][0]["inscricao"].update(fim="2027-02-30"), "bcb-2026 > inscricao > fim: '2027-02-30' não é uma data"),
            (lambda c: c["concursos"][1]["datas"][0].update(data="04/01/2027"), "não é uma data AAAA-MM-DD"),
            (lambda c: c["concursos"][0].pop("banca"), "bcb-2026: falta o campo 'banca'"),
            (lambda c: c["concursos"][0].update(bnca="x"), "campo desconhecido 'bnca'"),
            (lambda c: c["concursos"][0].update(cargo=""), "cargo: está vazio"),
            (lambda c: c["concursos"][0].update(cargo="PREENCHER"), "ainda está com PREENCHER"),
            (lambda c: c["concursos"][0].update(id="anpd-2026"), "aparece 2 vezes"),
            (lambda c: c["concursos"][0]["inscricao"].update(inicio="2027-03-01"), "vem depois do fim"),
            (lambda c: c["concursos"][0]["inscricao"].update(link="fgv.br"), "não é um link"),
            (lambda c: c["concursos"][0].update(inscricao_feita={"cargo": "x"}), "Mova para concursos/privado.yaml"),
        ]
        for mexer, esperado in casos:
            self.assertIn(esperado, self.erro(mexer))

    def test_yaml_quebrado_diz_a_linha(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "c.yaml"
            p.write_text("a: b\nc: d: e\n")
            with self.assertRaisesRegex(C.Erro, "linha 2"):
                C.ler_yaml(p)


class Saidas(unittest.TestCase):
    def setUp(self):
        self.radar, self.estado = C.atualizar(CURADORIA, REGRAS, [], {}, colhidas(nota("Concurso <b> & 'x' na Bahia"), nota(
            "</script><script>alert(1)</script> Bahia", "https://a.exemplo/2")), AGORA)

    def test_feed_atom(self):
        raiz = ET.fromstring(C.fazer_feed(CURADORIA, self.radar, self.estado))
        a = "{%s}" % C.ATOM
        entradas = raiz.findall(a + "entry")
        for e in [raiz, *entradas]:
            for campo in ("id", "title", "updated"):
                self.assertTrue(e.find(a + campo).text)
            self.assertTrue(datetime.datetime.fromisoformat(e.find(a + "updated").text).tzinfo)
        ids = [e.find(a + "id").text for e in entradas]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(any("Prazo em 04/01/2027" in e.find(a + "title").text for e in entradas))

    def test_o_jornal_consegue_ler_o_feed(self):
        n = C.J.ler({"secao": "X", "nome": "Painel", "pular": []}, C.fazer_feed(CURADORIA, self.radar, self.estado).encode())
        self.assertGreater(len(n), 5)

    def test_texto_no_formato_do_jornal(self):
        t = C.fazer_texto(CURADORIA, self.radar, self.estado, AGORA)
        self.assertTrue(t.startswith("---\ntipo: concursos\ndata: 2027-01-01\n"))
        self.assertTrue(t.endswith("<!-- fim -->\n"))

    def test_pagina_publica_sem_dado_privado_e_sem_script_de_fora(self):
        with tempfile.TemporaryDirectory() as d:
            C.fazer_pagina(pathlib.Path(d), CURADORIA, self.radar, self.estado, AGORA)
            t = (pathlib.Path(d) / "index.html").read_text()
            self.assertNotIn('"inscricao_feita":', t)
            self.assertNotRegex(t, r"\(71\)|Tel\.")
            self.assertNotIn("</script><script>alert", t)
            self.assertEqual(t.count("</script>"), 1)
            privado = {"inscricoes": {"bcb-2026": {"cargo": "Auditor", "registrado_em": "2027-01-01", "obs": ""}}}
            C.fazer_pagina(pathlib.Path(d), CURADORIA, self.radar, self.estado, AGORA, privado)
            self.assertIn('"inscricao_feita":', (pathlib.Path(d) / "index.html").read_text())


class Internet(unittest.TestCase):
    def test_robots_cache_e_304(self):
        pedidos = []

        class Resposta(io.BytesIO):
            headers = {"ETag": '"abc"'}

        def abrir(pedido, timeout):
            pedidos.append(pedido)
            if pedido.full_url.endswith("robots.txt"):
                return Resposta(b"User-agent: *\nDisallow: /fechado/")
            if pedido.get_header("If-none-match") == '"abc"':
                raise urllib.error.HTTPError(pedido.full_url, 304, "igual", {}, None)
            return Resposta(b"corpo")
        with tempfile.TemporaryDirectory() as d, mock.patch.object(C, "PAUSA", 0), mock.patch("urllib.request.urlopen", abrir):
            rede = C.Rede(pathlib.Path(d))
            self.assertEqual([rede("https://a.exemplo/x"), rede("https://a.exemplo/x")], [b"corpo", b"corpo"])
            self.assertEqual(len(pedidos), 3)     # um robots.txt e duas idas à página
            with self.assertRaises(PermissionError):
                rede("https://a.exemplo/fechado/y")
            self.assertTrue(all(C.ROBO in p.get_header("User-agent") for p in pedidos))

    def test_nao_chama_ia(self):
        codigo = (RAIZ / "concursos.py").read_text() + (C.PASTA / "fontes.txt").read_text()
        self.assertIsNone(re.search(r"(?i)anthropic|openai|gemini|api[_-]?key", codigo))


if __name__ == "__main__":
    unittest.main()
