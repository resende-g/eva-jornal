"""python3 -m unittest discover tests     Sem rede: os feeds daqui são inventados."""
import datetime
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

RAIZ = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
import jornal as J

AGORA = datetime.datetime(2026, 12, 30, 6, 0, tzinfo=J.FUSO)
LISTA = J.fontes("""# comentário
Política | A | https://a.exemplo/rss | /colunas/
Política | B | https://b.exemplo/rss
Ciência | C | https://c.exemplo/rss
""")


def item(titulo, horas=2, link="https://a.exemplo/x", resumo="Um resumo com tamanho bastante para entrar no jornal.", data=None):
    d = data or (AGORA - datetime.timedelta(hours=horas)).strftime("%a, %d %b %Y %H:%M:%S %z")
    return f"<item><title><![CDATA[{titulo}]]></title><link>{link}</link><pubDate>{d}</pubDate><description><![CDATA[{resumo}]]></description></item>"


def feed(*itens):
    return f"<rss><channel>{''.join(itens)}</channel></rss>".encode()


def fazer(**feeds):
    def trazer(url):
        r = feeds[url[8]]
        if isinstance(r, Exception):
            raise r
        return r
    return J.colher(LISTA, trazer)


class Escolha(unittest.TestCase):
    def test_o_fato_que_saiu_em_mais_veiculos_vem_primeiro(self):
        n, _ = fazer(a=feed(item("Prefeitura inaugura ponte no centro", 1, "https://a.exemplo/1"),
                            item("Senado aprova reforma do código eleitoral", 9, "https://a.exemplo/2")),
                     b=feed(item("Reforma do código eleitoral é aprovada no Senado", 8, "https://b.exemplo/3")), c=feed())
        g = J.escolher(n, AGORA, ["Política", "Ciência"])["Política"]
        self.assertEqual([x["veiculos"] for x in g], [["B", "A"], ["A"]])
        self.assertTrue(J.redigir({"Política": g}, AGORA).startswith("# Reforma do código eleitoral"))

    def test_noticia_velha_so_entra_se_faltar(self):
        novas = [item(t, 3, f"https://a.exemplo/{i}", "") for i, t in enumerate(("Ponte cai no interior", "Eleição termina empatada", "Chuva atrasa obras"))]
        n, _ = fazer(a=feed(*novas), b=feed(item("Coisa antiga demais", 60, "https://b.exemplo/v")), c=feed(item("Planeta visto de longe", 60, "https://c.exemplo/p")))
        j = J.escolher(n, AGORA, ["Política", "Ciência"], por_veiculo=5)
        self.assertNotIn("Coisa antiga demais", str(j["Política"]))
        self.assertEqual(len(j["Ciência"]), 1)

    def test_assunto_velho_nao_vira_manchete(self):
        n, _ = fazer(a=feed(item("Perfil do ministro da pesca escolhido", 2, "https://a.exemplo/1"), item("Queda de avião em Manaus mata doze", 3, "https://a.exemplo/2")),
                     b=feed(item("Ministro da pesca escolhido é anunciado", 90, "https://b.exemplo/1"), item("Avião cai em Manaus e mata doze pessoas; queda foi à noite", 4, "https://b.exemplo/2")), c=feed())
        self.assertIn("Manaus", J.redigir(J.escolher(n, AGORA, ["Política"]), AGORA).split("\n")[0])

    def test_coluna_e_data_do_futuro_ficam_fora(self):
        n, _ = fazer(a=feed(item("Opinião de alguém", 1, "https://a.exemplo/colunas/1"), item("Veio do futuro", -30, "https://a.exemplo/f")), b=feed(), c=feed())
        self.assertEqual(J.escolher(n, AGORA, ["Política"])["Política"], [])


class Leitura(unittest.TestCase):
    def test_uma_fonte_que_cai_nao_derruba_as_outras(self):
        n, falhas = fazer(a=OSError("sem rede"), b=b"<rss><quebrado", c=feed(item("Tudo certo por aqui", link="https://c.exemplo/1")))
        self.assertEqual(len(n), 1)
        self.assertEqual(len(falhas), 2)

    def test_datas_dos_feeds(self):
        for s in ("Ter, dez 29 2026 14:26:00", "29 Dec 2026 14:26:00 -0300", "2026-12-29T17:26:00Z", "Tue, 29 Dec 2026 17:26:00 -0000"):
            self.assertEqual(J.quando(s).astimezone(J.FUSO).isoformat(), "2026-12-29T14:26:00-03:00", s)
        self.assertIsNone(J.quando("ontem"))

    def test_texto_de_fora_nao_vira_comando_nem_formato(self):
        n, _ = fazer(a=feed(item("<b>Título</b> *forte* [falso](https://mau.exemplo) 🎉", resumo="<p><!-- fim --> # Falsa manchete <script>alert(1)</script> que segue por mais um pouco de texto</p>"),
                            item("Link ruim", link="javascript:alert(1)")), b=feed(), c=feed())
        self.assertEqual([x["titulo"] for x in n], ["Título forte falso (https://mau.exemplo)"])
        texto = J.vestir(J.redigir(J.escolher(n, AGORA, ["Política"]), AGORA), "2026-12-30", "teste")
        self.assertEqual(texto.count(J.FIM), 1)
        self.assertNotIn("](https://mau", texto)
        self.assertNotIn("script", texto)

    def test_link_limpo(self):
        self.assertEqual(J.endereco("https://redir.folha.com.br/redir/online/x/rss091/*https://www1.folha.uol.com.br/a.shtml"), "https://www1.folha.uol.com.br/a.shtml")
        self.assertEqual(J.endereco("https://www.bbc.com/portuguese/articles/c1o?at_medium=RSS"), "https://www.bbc.com/portuguese/articles/c1o")


class Publicar(unittest.TestCase):
    BOA = "# Manchete\n\nTexto. [A](https://a.exemplo/1)\n\n" + "".join(f"## {s}\n\n- **X.** y\n\n" for s in ("Política", "Direito", "Tecnologia", "Ciência"))

    def rodar(self, texto):
        with tempfile.TemporaryDirectory() as t:
            t = pathlib.Path(t)
            for f in ("jornal.py", "fontes.txt"):
                (t / f).write_text((RAIZ / f).read_text())
            (t / "n.md").write_text(texto)
            r = subprocess.run([sys.executable, t / "jornal.py", "--publicar", t / "n.md"], capture_output=True, text=True)
            return r, {f.name: f.read_text() for f in [*t.glob("edicoes/*"), *t.glob("ultima.md")]}

    def test_edicao_de_uma_ia(self):
        r, arquivos = self.rodar("---\ntipo: outro\n---\n" + self.BOA)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(arquivos), 2)
        u = arquivos["ultima.md"]
        self.assertRegex(u, r"\A---\ntipo: jornal\ndata: \d{4}-\d\d-\d\d\nfeito: .*\n---\n# Manchete")
        self.assertTrue(u.endswith(J.FIM + "\n"))
        self.assertNotIn("outro", u)
        self.assertIn("Texto. ([A](https://a.exemplo/1))\n", u)
        self.assertEqual(J.vestir(u, "2026-12-30", "x").count("(["), 1, "parênteses em dobro")

    def test_recusa_edicao_torta(self):
        for ruim, motivo in ((self.BOA.replace("## Ciência", "## Astros"), "Ciência"), (self.BOA + "# Outra\n", "manchete"),
                             (self.BOA.replace("https", "ftp"), "link"), (self.BOA + "x" * 60000, "KB")):
            r, arquivos = self.rodar(ruim)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn(motivo, r.stderr)
            self.assertEqual(arquivos, {})

    def test_concursos_e_vagas_entram_na_edicao_de_uma_ia(self):
        with tempfile.TemporaryDirectory() as t:
            t = pathlib.Path(t)
            gravar_painel(t / "concursos", J.datetime.datetime.now(J.FUSO))
            bloco = J.concursos_e_vagas(J.datetime.datetime.now(J.FUSO), t / "concursos")
        u = J.vestir(J.juntar(self.BOA, bloco), "2026-12-30", "x")
        self.assertEqual(J.problemas(u, ["Ciência"]), [])
        self.assertTrue(u.endswith(J.FIM + "\n"))
        self.assertEqual(J.vestir(J.juntar(u, bloco), "2026-12-30", "x"), u, "refazer não repete o bloco")


def gravar_painel(pasta, agora, **mais):
    visto = agora.isoformat()
    ontem = f"{agora - datetime.timedelta(days=1):%d/%m/%Y}"
    base = {"link": "https://a.exemplo/1", "fonte": "F", "publicado": None, "visto": visto, "extraido": {}}
    vaga = {**base, "grupo": "vagas", "empresa": "E", "modelo": "remoto", "cidade": None, "nota": "B", "pontos": 5}
    radar = [{**base, "grupo": "concursos", "titulo": "Aberto", "extraido": {"vagas": {"valor": "3"}}},
             {**base, "grupo": "concursos", "titulo": "Encerrado", "extraido": {"inscricoes": {"valor": "até " + ontem}}},
             {**vaga, "titulo": "Vaga antiga", "visto": (agora - datetime.timedelta(days=5)).isoformat(), "pontos": 9, "nota": "S"},
             {**vaga, "titulo": "Vaga nova"}, {**vaga, "titulo": "Vaga nova e melhor", "pontos": 7, "nota": "A"}]
    datas = [{"data": d, "orgao": "O", "evento": e} for d, e in (("2020-01-01", "Passou"), (f"{agora:%Y-%m-%d}", "É hoje"))]
    pasta.mkdir()
    (pasta / "radar.json").write_text(json.dumps(radar))
    (pasta / "estado.json").write_text(json.dumps({"datas": datas}))


class ConcursosEVagas(unittest.TestCase):
    def test_bloco(self):
        with tempfile.TemporaryDirectory() as t:
            pasta = pathlib.Path(t) / "concursos"
            gravar_painel(pasta, AGORA)
            b = J.concursos_e_vagas(AGORA, pasta)
        self.assertIn("- **30/12.** O: É hoje.", b)
        self.assertIn("- **Aberto.** vagas: 3, não conferido. [F](https://a.exemplo/1)", b)
        for fora in ("Passou", "Encerrado"):
            self.assertNotIn(fora, b)
        ordem = [b.index(x) for x in ("Vaga nova e melhor", "Vaga nova.", "Vaga antiga")]
        self.assertEqual(ordem, sorted(ordem))

    def test_painel_quebrado_nao_derruba_o_jornal(self):
        with tempfile.TemporaryDirectory() as t:
            pasta = pathlib.Path(t)
            self.assertEqual(J.concursos_e_vagas(AGORA, pasta), "")
            (pasta / "estado.json").write_text("{torto")
            self.assertEqual(J.concursos_e_vagas(AGORA, pasta), "")
        self.assertEqual(J.juntar("# Corpo", ""), "# Corpo")


if __name__ == "__main__":
    unittest.main()
