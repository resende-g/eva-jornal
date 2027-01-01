#!/usr/bin/env python3
"""O painel de concursos e vagas, feito de feeds, APIs públicas e um arquivo editado à mão. Sem IA.

  python3 concursos.py                  busca as fontes, aplica as regras e grava radar, estado, feed e ultima.md
  python3 concursos.py --validar        só confere a curadoria e as regras
  python3 concursos.py --fontes         testa as fontes e conta os itens, sem gravar
  python3 concursos.py --pagina PASTA   monta a página pública na pasta
  python3 concursos.py --local          monta a página completa em concursos/_local/, com concursos/privado.yaml

Só grava quando algo mudou: item novo, prazo que entrou nos 7 dias, curadoria editada ou fonte que caiu ou voltou.
Precisa do PyYAML (pip install pyyaml). A leitura de texto, data e link é a do jornal.py.
"""
import argparse
import collections
import concurrent.futures
import datetime
import gzip
import hashlib
import html
import json
import pathlib
import re
import shutil
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import xml.etree.ElementTree as ET
import zoneinfo

import yaml

import jornal as J

PASTA = J.AQUI / "concursos"
FUSO = zoneinfo.ZoneInfo("America/Bahia")
SITE = "https://resende-g.github.io/eva-jornal/concursos/"
ROBO = "painel-concursos-rss"
AVISO = "extraído automaticamente, conferir"
PAUSA = 1.5            # segundos entre dois pedidos ao mesmo site
JANELA = 30            # dias que um item fica no radar
MAXIMO = 80            # itens por grupo no radar
PRAZO_PERTO = 7        # dias
ATOM = "http://www.w3.org/2005/Atom"


class Erro(Exception):
    """Erro de quem editou os arquivos: a mensagem já diz o que arrumar."""


# ---- texto

def simples(s):
    s = unicodedata.normalize("NFD", str(s or "").lower())
    return re.sub(r"\s+", " ", "".join(c for c in s if unicodedata.category(c) != "Mn"))


def tem(termo, texto):
    """Palavra inteira, sem ligar para acento nem maiúscula. O texto já vem de simples()."""
    return re.search(rf"(?<!\w){re.escape(simples(termo))}(?!\w)", texto) is not None


def resumir(s):
    return hashlib.sha1(s.encode()).hexdigest()[:12]


def url_normal(u):
    p = urllib.parse.urlsplit(u)
    q = [(k, v) for k, v in urllib.parse.parse_qsl(p.query) if not re.match(r"utm_|at_|fbclid|gclid|jobBoardSource", k)]
    return p.netloc.lower().removeprefix("www.") + p.path.rstrip("/") + ("?" + urllib.parse.urlencode(sorted(q)) if q else "")


# ---- curadoria

TEXTO, LISTA, DATA, LINK = "texto", "lista de textos", "data", "link"
FORMACAO = {"nome": TEXTO, "vagas": TEXTO, "requisito": TEXTO, "pode": TEXTO}
CONCURSO = {
    "id": TEXTO, "orgao": TEXTO, "cargo": TEXTO, "edital": TEXTO, "banca": TEXTO, "situacao": TEXTO, "elegivel": TEXTO,
    "resumo_elegibilidade": TEXTO, "atencao": TEXTO, "remuneracao": TEXTO, "vagas_total": TEXTO, "jornada": TEXTO, "lotacao": TEXTO,
    "inscricao": {"inicio": DATA, "fim": DATA, "horario": TEXTO, "onde": TEXTO, "link": LINK, "taxa": TEXTO, "pagamento_ate": DATA, "regras": TEXTO},
    "isencao": {"periodo": TEXTO, "quem": LISTA, "resultado": TEXTO},
    "formacoes": [FORMACAO], "requisitos_gerais": LISTA, "etapas": LISTA,
    "datas": [{"data": DATA, "evento": TEXTO}], "ter_em_maos": LISTA, "fontes": [{"nome": TEXTO, "url": LINK}],
}
CURADORIA = {"atualizado": DATA, "concursos": [CONCURSO],
             "fora_do_perfil": [{"nome": TEXTO, "motivo": TEXTO, "url": LINK}],
             "vagas": [{"nivel": TEXTO, "empresa": TEXTO, "cargo": TEXTO, "modelo": TEXTO, "salario": TEXTO, "prazo": TEXTO, "url": LINK}]}


def data_certa(s):
    try:
        return bool(re.fullmatch(r"\d{4}-\d\d-\d\d", s)) and bool(datetime.date.fromisoformat(s))
    except ValueError:
        return False


def conferir(valor, forma, onde):
    """Compara com o esquema e devolve a lista de problemas, em português."""
    if isinstance(forma, dict):
        if not isinstance(valor, dict):
            return [f"{onde}: esperava campos no formato 'nome: valor'"]
        p = [f"{onde}: falta o campo '{c}'" for c in forma if c not in valor]
        p += [f"{onde}: campo desconhecido '{c}' (erro de digitação?)" for c in valor if c not in forma]
        for c in forma:
            if c in valor:
                p += conferir(valor[c], forma[c], f"{onde} > {c}")
        return p
    if isinstance(forma, list):
        if not isinstance(valor, list):
            return [f"{onde}: esperava uma lista, com um '- ' por item"]
        p = []
        for i, v in enumerate(valor, 1):
            nome = v.get("id") or v.get("nome") or v.get("evento") or v.get("cargo") if isinstance(v, dict) else None
            p += conferir(v, forma[0], f"{onde} > {nome or f'item {i}'}")
        return p
    if forma == LISTA:
        certo = isinstance(valor, list) and all(isinstance(v, str) and v.strip() for v in valor)
        return [] if certo else [f"{onde}: esperava uma lista de textos, com um '- ' por item"]
    if not isinstance(valor, str) or not valor.strip():
        return [f"{onde}: está vazio"]
    if "PREENCHER" in valor:
        return [f"{onde}: ainda está com PREENCHER"]
    if forma == DATA and not data_certa(valor):
        return [f"{onde}: '{valor}' não é uma data AAAA-MM-DD que existe"]
    if forma == LINK and not re.match(r"https://\S+$", valor):
        return [f"{onde}: '{valor}' não é um link começado por https://"]
    return []


def ler_yaml(caminho, carregador=yaml.BaseLoader):
    # BaseLoader: tudo é texto. Uma data impossível chega ao validador em vez de estourar dentro do YAML.
    try:
        return yaml.load(caminho.read_text(encoding="utf-8"), carregador)
    except yaml.YAMLError as erro:
        m = getattr(erro, "problem_mark", None)
        raise Erro(f"{caminho.name}: YAML quebrado" + (f" perto da linha {m.line + 1}, coluna {m.column + 1}" if m else "")
                   + f": {getattr(erro, 'problem', erro)}. Texto com ': ' precisa de aspas.")


def validar(c):
    p = conferir(c, CURADORIA, "curadoria")
    privados = [f"curadoria: '{k}' não pode ficar aqui, porque o repositório é público. Mova para concursos/privado.yaml."
                for k in ("inscricao_feita", "nota_do_dia") if re.search(rf"'{k}'", str(c))]
    p = privados + [x for x in p if not re.search(r"desconhecido '(inscricao_feita|nota_do_dia)'", x)]
    if not p:
        ids = [x["id"] for x in c["concursos"]]
        p += [f"curadoria: o id '{i}' aparece {n} vezes" for i, n in collections.Counter(ids).items() if n > 1]
        p += [f"curadoria > {i}: o id só pode ter letras minúsculas, números e hífen" for i in ids if not re.fullmatch(r"[a-z0-9-]+", i)]
        for x in c["concursos"]:
            i = x["inscricao"]
            if i["inicio"] > i["fim"]:
                p.append(f"curadoria > {x['id']} > inscricao: o início ({i['inicio']}) vem depois do fim ({i['fim']})")
            if x["elegivel"] not in ("sim", "não"):
                p.append(f"curadoria > {x['id']} > elegivel: use sim ou não")
    if p:
        raise Erro("A curadoria tem problemas:\n" + "\n".join("  - " + x for x in p))
    return c


def ler_regras(caminho):
    r = ler_yaml(caminho, yaml.SafeLoader)
    try:
        r["concursos"]["incluir"], r["concursos"]["excluir"], r["concursos"]["bancas"]
        v = r["vagas"]
        v["buscas"], v["alvo"], v["pontos"], v["notas"], v["nota_minima"], v["salario_minimo"], v["faixa"]
        for x in v["oab_obrigatoria"] + [d["regex"] for d in v["descontos"]]:
            re.compile(x)
    except (KeyError, TypeError) as erro:
        raise Erro(f"regras.yaml: falta ou está errado o bloco {erro}")
    except re.error as erro:
        raise Erro(f"regras.yaml: expressão inválida: {erro}")
    return r


# ---- prazos

def dias(data, hoje):
    return (datetime.date.fromisoformat(data) - hoje).days


def prazos(c, hoje, ate=None):
    """Os próximos, do mais perto para o mais longe. 'hoje' é o dia em Salvador, não em UTC."""
    todos = [{"id": x["id"], "orgao": x["orgao"], "data": d["data"], "evento": d["evento"], "dias": dias(d["data"], hoje)}
             for x in c["concursos"] for d in x["datas"]]
    return sorted((p for p in todos if p["dias"] >= 0 and (ate is None or p["dias"] <= ate)), key=lambda p: (p["data"], p["id"]))


# ---- buscar

class Rede:
    """Respeita o robots.txt, espera entre pedidos e só baixa de novo o que mudou (ETag e If-Modified-Since)."""

    def __init__(self, cache):
        self.cache, self.robos, self.ultimo = cache, {}, {}
        cache.mkdir(parents=True, exist_ok=True)

    def pedir(self, url, **extra):
        site = urllib.parse.urlsplit(url).netloc
        time.sleep(max(0, self.ultimo.get(site, 0) + PAUSA - time.monotonic()))
        cab = {"User-Agent": f"Mozilla/5.0 (compatible; {ROBO}/1.0; leitor de RSS)", "Accept": "*/*", **extra}
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=cab), timeout=25) as r:
                return r.read(6_000_000), r.headers
        finally:
            self.ultimo[site] = time.monotonic()

    def permitido(self, url):
        site = "{0.scheme}://{0.netloc}".format(urllib.parse.urlsplit(url))
        if site not in self.robos:
            r = urllib.robotparser.RobotFileParser()
            try:
                r.parse(self.pedir(site + "/robots.txt")[0].decode("utf-8", "replace").splitlines())
            except urllib.error.HTTPError as erro:
                if erro.code >= 500:
                    raise
                r.parse([])             # não há robots.txt: nada é proibido
            self.robos[site] = r
        return self.robos[site].can_fetch(ROBO, url)

    def __call__(self, url):
        if not self.permitido(url):
            raise PermissionError("o robots.txt do site não permite")
        corpo, marcas = (self.cache / (resumir(url) + e) for e in (".bin", ".json"))
        extra = json.loads(marcas.read_text()) if corpo.exists() and marcas.exists() else {}
        try:
            bruto, cab = self.pedir(url, **extra)
        except urllib.error.HTTPError as erro:
            if erro.code == 304:
                return corpo.read_bytes()
            raise
        novas = {k: cab[v] for k, v in (("If-None-Match", "ETag"), ("If-Modified-Since", "Last-Modified")) if cab.get(v)}
        if novas:
            corpo.write_bytes(bruto)
            marcas.write_text(json.dumps(novas))
        return bruto


def ler_fontes(texto):
    saida = []
    for linha in texto.splitlines():
        if linha.strip() and not linha.lstrip().startswith("#"):
            p = [x.strip() for x in linha.split("|")]
            if len(p) < 4 or p[0] not in ("concursos", "vagas") or p[2] not in LEITORES:
                raise Erro(f"fontes.txt: não entendi a linha '{linha.strip()}'")
            saida.append({"grupo": p[0], "nome": p[1], "formato": p[2], "url": p[3], "pular": p[4].split() if len(p) > 4 else []})
    return saida


# ---- ler cada formato. Todos devolvem dicionários com título e link; o que a fonte não diz fica de fora

def _filhos(e):
    d = {}
    for c in e.iter():
        d.setdefault(c.tag.split("}")[-1], "".join(c.itertext()) or c.get("href") or "")
    return d


def ler_rss(bruto, _):
    for e in ET.fromstring(bruto).iter():
        if e.tag.split("}")[-1] in ("item", "entry"):
            d = _filhos(e)
            temas = " ".join((c.text or c.get("term") or "") for c in e if c.tag.split("}")[-1] == "category")
            yield {"titulo": d.get("title"), "link": d.get("link"), "resumo": J.resumo(d, J.limpo(d.get("title"))), "texto": temas,
                   "data": J.quando(d.get("pubDate") or d.get("date") or d.get("published") or d.get("updated"))}


def ler_sitemap(bruto, _):
    """Sitemap de notícias: título e data em XML, para buscadores. É o que têm os sites sem RSS."""
    for e in ET.fromstring(bruto):
        d = _filhos(e)
        if d.get("title"):
            yield {"titulo": d["title"], "link": d.get("loc"), "data": J.quando(d.get("publication_date"))}


def ler_wordpress(bruto, _):
    for p in json.loads(bruto):
        yield {"titulo": p["title"]["rendered"], "link": p["link"], "data": J.quando(p["date_gmt"]),
               "resumo": J.resumo({"description": p.get("excerpt", {}).get("rendered", "")}, "")}


def ler_pci(bruto, url):
    """A lista do PCI, por estado. Não diz quando a notícia saiu, só até quando vai a inscrição."""
    estados = urllib.parse.urlsplit(url).fragment
    for parte in re.split(r'<div id="(?=\w+" class="ua")', bruto.decode("utf-8", "replace"))[1:]:
        uf = parte[:parte.index('"')]
        if estados and uf not in estados.split(","):
            continue
        for b in re.split(r'<div class="na"', parte)[1:]:
            a = re.search(r'<a href="([^"]+)" title="([^"]+)"', b)
            cd = re.search(r'(?s)<div class="cd">(.*?)</div>', b)
            ce = re.search(r'(?s)<div class="ce">(.*?)</div>', b)
            if not a:
                continue
            partes = [J.limpo(x) for x in re.split(r"<br\s*/?>", cd[1])] if cd else []
            if len(partes) > 1:
                partes[-1] = ", ".join("nível " + n.strip().lower() for n in partes[-1].split("/"))
            ate = J.limpo(ce[1]) if ce else ""
            yield {"titulo": a[2], "link": a[1], "data": None, "resumo": ". ".join(x for x in partes if x), "uf": uf, "inscricoes": ate}


def ler_fgv(bruto, url):
    """A página de concursos da FGV, porque o RSS dela existe mas vem vazio. Também não traz data."""
    for m in re.finditer(r'(?s)<a href="(/concursos/[^"]+)"[^>]*>(.*?)</a>', bruto.decode("utf-8", "replace")):
        yield {"titulo": m[2], "link": urllib.parse.urljoin(url, m[1]), "data": None, "banca": "FGV"}


def ler_diario(bruto, _):
    """Querido Diário. O trecho do diário não é usado, porque costuma ter nome de gente."""
    for g in json.loads(bruto)["gazettes"]:
        yield {"titulo": f"Diário Oficial de {g['territory_name']} de {'/'.join(g['date'].split('-')[::-1])} cita abertura de inscrições",
               "link": g["url"], "data": J.quando(g["date"] + "T12:00:00+00:00")}


MODELOS = {"remote": "remoto", "hybrid": "híbrido", "on-site": "presencial", "onsite": "presencial"}


def ler_gupy(bruto, _):
    for v in json.loads(bruto)["data"]:
        yield {"titulo": v["name"], "link": v["jobUrl"], "data": J.quando(v["publishedDate"]), "empresa": v.get("careerPageName"),
               "modelo": MODELOS.get(v.get("workplaceType")), "cidade": v.get("city"), "texto": J.limpo(v.get("description"))}


def ler_remotar(bruto, _):
    for v in json.loads(bruto)["data"]:
        s = v.get("jobSalary") or {}
        faixa = [float(x) for x in (s.get("from"), s.get("to")) if x] if s.get("type") == "monthly" and s.get("currency") == "BRL" else []
        pede = " ".join(r.get("description") or "" for r in v.get("jobRequirements") or [])
        yield {"titulo": v["title"], "link": f"https://remotar.com.br/job/{v['id']}", "data": J.quando(v["createdAt"]),
               "empresa": v.get("companyDisplayName") or (v.get("company") or {}).get("name"), "modelo": MODELOS.get(v.get("type")),
               "cidade": v.get("city"), "salario": faixa, "texto": J.limpo(f"{v.get('subtitle')} {v.get('description')} {pede}")}


def ler_vibe(bruto, url):
    """Cartões da Comunidade Vibe Coders: nome, 'empresa · modelo', salário e dia. O ano é o da última vez que esse dia passou."""
    hoje = datetime.datetime.now(FUSO).date()
    for b in re.split(r'<li class="[^"]*cartaoVaga', bruto.decode("utf-8", "replace"))[1:]:
        a = re.search(r'cartaoNome" href="([^"]+)"[^>]*>(.*?)</a>', b)
        sub = re.search(r'cartaoSub">(.*?)</span>', b)
        meta = [J.limpo(x) for x in re.findall(r"<span>([^<]*)</span>", b.split('cartaoMeta">')[-1])]
        if not a:
            continue
        empresa, _, modelo = J.limpo(sub[1] if sub else "").partition(" · ")
        data = None
        for x in meta:
            if re.fullmatch(r"\d\d/\d\d", x):
                d, m = map(int, x.split("/"))
                ano = hoje.year - ((m, d) > (hoje.month, hoje.day))
                data = datetime.datetime(ano, m, d, 12, tzinfo=FUSO)
        reais = next((x for x in meta if x.startswith("BRL") and x.endswith("/mês")), "")
        yield {"titulo": a[2], "link": urllib.parse.urljoin(url, a[1]), "data": data, "empresa": empresa,
               "modelo": next((m for m in MODELOS.values() if m in modelo.lower()), None), "salario": numeros(reais)}


LEITORES = {"rss": ler_rss, "sitemap": ler_sitemap, "wordpress": ler_wordpress, "pci": ler_pci, "fgv": ler_fgv,
            "diario": ler_diario, "gupy": ler_gupy, "remotar": ler_remotar, "vibe": ler_vibe}


def ler(fonte, bruto, url):
    saida = []
    if bruto[:2] == b"\x1f\x8b":      # sitemap .xml.gz
        bruto = gzip.decompress(bruto)
    for n in LEITORES[fonte["formato"]](bruto, url):
        n = {"resumo": "", "texto": "", **n, "fonte": fonte["nome"], "grupo": fonte["grupo"],
             "titulo": J.limpo(n["titulo"]).rstrip("."), "link": J.endereco(n["link"])}
        if n["titulo"] and n["link"] and not any(p in n["link"] for p in fonte["pular"]):
            saida.append(n)
    return saida


def colher(fontes, buscas, trazer):
    """Um site por vez em cada fila, as filas em paralelo. Fonte que falha vira aviso e o resto continua."""
    filas = {}
    for f in fontes:
        filas.setdefault(urllib.parse.urlsplit(f["url"]).netloc, []).append(f)

    def fila(fs):
        saida = []
        for f in fs:
            itens, falha = [], None
            try:
                urls = [f["url"].replace("{busca}", urllib.parse.quote(b)) for b in buscas] if "{busca}" in f["url"] else [f["url"]]
                for u in urls:
                    itens += ler(f, trazer(u), u)
                # o diário da cidade pode não ter nada; as outras, vazias, são sinal de que o site mudou
                if not itens and f["formato"] != "diario":
                    falha = "veio vazia"
            except Exception as erro:  # rede, XML torto, página que mudou
                falha = f"{type(erro).__name__}: {erro}"
            saida.append((f, itens, falha))
        return saida

    with concurrent.futures.ThreadPoolExecutor(8) as varias:
        feitas = {id(f): (i, x) for r in varias.map(fila, filas.values()) for f, i, x in r}
    return [(f, *feitas[id(f)]) for f in fontes]


# ---- extrair, sem supor: guarda o texto como está na fonte

NUMERO = r"\d{1,3}(?:\.\d{3})+(?:,\d\d)?|\d+(?:,\d{1,2})?"
SALARIO = re.compile(rf"(?i)(?:até\s+)?R\$\s?(?:{NUMERO})(?:\s*mil\b)?(?!\s*(?:mi|bi)lh)")
VAGAS = re.compile(r"(?i)(?<![\w.,/])(\d{1,3}(?:\.\d{3})+|\d+(?:,\d)?\s+mil|\d+)\s+(?:novas\s+|oportunidades\s+e\s+)?vagas\b")
DIA = r"\d{1,2}[/.]\d{1,2}(?:[/.]\d{4})?"
INSCRICAO = re.compile(rf"(?i)inscri[çc][õo]es[^.]{{0,60}}?((?:de\s+)?{DIA}\s+(?:a|até)\s+{DIA}|até\s+(?:o dia\s+)?{DIA})")


def numeros(s):
    """'R$ 9,7 mil' vira 9700. Serve para comparar; o que aparece na página é o texto."""
    saida = []
    for n, mil in re.findall(rf"({NUMERO})(\s*mil\b)?", s or ""):
        saida.append(float(n.replace(".", "").replace(",", ".")) * (1000 if mil else 1))
    return saida


def extrair(n, bancas):
    texto = f"{n['titulo']}. {n['resumo']}"
    achado = {}
    for m in SALARIO.finditer(texto):
        if not re.search(r"(?i)(taxa|inscriç\w+|desconto|multa|benef[ií]cio)\D{0,25}$", texto[:m.start()]):
            achado["salario"] = m[0]
            break
    if m := VAGAS.search(texto):
        achado["vagas"] = m[1]
    if n.get("inscricoes") and re.search(DIA, n["inscricoes"]):
        achado["inscricoes"] = "até " + n["inscricoes"] if re.fullmatch(DIA, n["inscricoes"]) else n["inscricoes"]
    elif m := INSCRICAO.search(texto):
        achado["inscricoes"] = m[1]
    limpo = simples(texto)
    if banca := n.get("banca") or next((b for b in bancas if tem(b, limpo)), None):
        achado["banca"] = banca
    return {k: {"valor": v, "aviso": AVISO} for k, v in achado.items()}


# ---- regras

def casa(regra, texto, chave):
    """Uma regra é um termo ou {termo: x, salvo: [y]} (não vale se y aparecer) ou {termo: x, com: [y]} (só vale com y)."""
    termo = regra if isinstance(regra, str) else regra["termo"]
    if not tem(termo, texto):
        return None
    if isinstance(regra, dict):
        outros = any(tem(t, texto) for t in regra.get(chave, []))
        if outros == (chave == "salvo"):
            return None
    return termo


def filtrar_concurso(n, regras):
    """As palavras que fizeram o item entrar, ou None se ele fica fora."""
    texto = simples(f"{n['titulo']}. {n['resumo']} {n['texto']} {n.get('uf', '')}")
    if any(casa(r, texto, "salvo") for r in regras["excluir"]):
        return None
    return [t for t in regras["incluir"] if tem(t, texto)] or None


def classificar(n, r):
    """A nota S a D e as regras que pesaram. Devolve None se a vaga não é da área."""
    titulo, tudo = simples(n["titulo"]), simples(f"{n['titulo']}. {n['texto']}")
    alvo = [t for t in (casa(x, titulo, "com") for x in r["alvo"]) if t]
    if not alvo:
        return None
    p, motivos, corta = r["pontos"], [], []

    def soma(pontos, porque):
        motivos.append([pontos, porque])

    modelo, cidade = n.get("modelo"), n.get("cidade")
    if modelo == "remoto":
        soma(p["remoto"], "remoto")
    elif cidade and simples(cidade) == "salvador":
        soma(p["salvador"], "em Salvador")
    elif modelo and cidade:
        corta.append(f"{modelo} fora de Salvador ({cidade})")
    else:
        soma(0, f"{modelo or 'modelo'} sem {'cidade informada' if modelo else 'informação'}")
    soma(min(p["alvo"] * len(alvo), p["alvo_maximo"]), "área-alvo: " + ", ".join(alvo))
    salario = n.get("salario") or []
    if salario:
        if max(salario) < r["salario_minimo"]:
            corta.append(f"salário abaixo de R$ {r['salario_minimo']}")
        elif max(salario) >= r["faixa"][0] and min(salario) <= r["faixa"][1]:
            soma(p["faixa"], "salário na faixa")
    if any(re.search(x, tudo) for x in r["oab_obrigatoria"]):
        corta.append("OAB obrigatória")
    for g in r.get("bonus", []) + r["descontos"]:
        if re.search(g["regex"], tudo if g.get("onde") == "texto" else titulo):
            soma(g["pontos"], g["nome"])
    total = sum(x for x, _ in motivos)
    nota = "D" if corta else next((k for k, v in r["notas"].items() if total >= v), "D")
    regras = [f"vira D: {x}" for x in corta] + [f"{x:+d} {y}" if x else y for x, y in motivos]
    return {"nota": nota, "pontos": total, "regras": regras, "palavras": alvo}


def avaliar(n, regras):
    """O item como vai para o radar, ou None."""
    item = {"id": resumir(url_normal(n["link"])), "grupo": n["grupo"], "titulo": n["titulo"], "link": n["link"], "fonte": n["fonte"],
            "publicado": f"{n['data'].astimezone(FUSO):%Y-%m-%d}" if n["data"] else None}
    if n["grupo"] == "concursos":
        palavras = filtrar_concurso(n, regras["concursos"])
        if not palavras or J.NAO_E_NOTICIA.search(n["titulo"]):
            return None
        return {**item, "palavras": palavras, "extraido": extrair(n, regras["concursos"]["bancas"])}
    c = classificar(n, regras["vagas"])
    ordem = list(regras["vagas"]["notas"]) + ["D"]
    if not c or ordem.index(c["nota"]) > ordem.index(regras["vagas"]["nota_minima"]):
        return None
    s = n.get("salario") or []
    reais = " a ".join(f"R$ {x:,.0f}".replace(",", ".") for x in sorted(set(s)))
    return {**item, "empresa": n.get("empresa") or None, "modelo": n.get("modelo"), "cidade": n.get("cidade") or None,
            **c, "extraido": {"salario": {"valor": reais, "aviso": AVISO}} if s else {}}


# ---- juntar com o que já se sabia

def digital(item):
    """O mesmo anúncio em dois sites, ou repetido com outro número, tem a mesma digital."""
    return resumir(re.sub(r"[^a-z0-9]+", " ", re.sub(r"^\d+\s*-\s*", "", simples(item["titulo"]))).strip() + "|" + simples(item.get("empresa")))


def recente(item, hoje):
    return dias(item["publicado"] or item["visto"][:10], hoje) > -JANELA


def juntar(radar, estado, achados, regras, agora):
    """Radar novo, mais o que entrou. Item já visto não volta; item que as regras de agora recusam sai."""
    hoje = agora.date()
    atual = {i["id"]: i for i in radar}
    vistos = dict(estado.get("vistos", {}))
    donos = {v["titulo"]: k for k, v in vistos.items()}
    novos = []
    for n in achados:
        chave, item = resumir(url_normal(n["link"])), avaliar(n, regras)
        # o mesmo link pode vir de duas fontes: só a primeira manda nele, senão ele mudaria a cada rodada
        if chave in atual and atual[chave]["fonte"] != n["fonte"]:
            continue
        if not item:
            if chave in atual:
                del atual[chave]
                vistos.pop(chave, None)
            continue
        if chave in atual:
            atual[chave] = {**item, "visto": atual[chave]["visto"]}
            continue
        item["visto"] = agora.isoformat(timespec="minutes")
        if chave in vistos or donos.get(digital(item), chave) != chave or not recente(item, hoje):
            continue
        atual[chave] = item
        donos[digital(item)] = chave
        vistos[chave] = {"titulo": digital(item), "visto": f"{hoje}"}
        novos.append(item)
    return list(atual.values()), vistos, novos


def arrumar(radar, hoje):
    """Tira o que venceu e ordena. Só roda quando já há o que gravar, para o dia parado não gerar commit."""
    saida = []
    for grupo in ("concursos", "vagas"):
        itens = [i for i in radar if i["grupo"] == grupo and recente(i, hoje)]
        itens.sort(key=lambda i: i["id"])
        itens.sort(key=lambda i: (i["publicado"] or i["visto"][:10], i.get("pontos", 0)), reverse=True)
        saida += itens[:MAXIMO]
    return saida


def marcas(c):
    """Uma digital por campo de cada concurso, para dizer depois o que mudou."""
    return {x["id"]: {k: resumir(json.dumps(v, ensure_ascii=False, sort_keys=True)) for k, v in x.items()} for x in c["concursos"]}


def mudancas(antes, depois, c, agora):
    nomes, saida = {x["id"]: x["orgao"] for x in c["concursos"]}, []
    for i in depois:
        if i not in antes:
            saida.append((i, f"{nomes[i]}: entrou na curadoria"))
        elif campos := [k for k in depois[i] if depois[i][k] != antes[i].get(k)]:
            saida.append((i, f"{nomes[i]}: mudou {', '.join(k.replace('_', ' ') for k in campos)}"))
    saida += [(i, f"{i}: saiu da curadoria") for i in antes if i not in depois]
    return [{"id": i, "texto": t, "quando": agora.isoformat(timespec="minutes")} for i, t in saida]


def atualizar(curadoria, regras, radar, estado, colhidas, agora):
    """O coração do programa, sem rede nem disco. Devolve (radar, estado) ou None se nada mudou."""
    hoje, quando = agora.date(), agora.isoformat(timespec="minutes")
    velhas = estado.get("falhas", {})
    # enquanto a fonte está fora, vale o primeiro erro: senão cada mensagem diferente seria um commit
    falhas = {f["nome"]: velhas.get(f["nome"]) or {"desde": quando, "erro": x[:160]} for f, _, x in colhidas if x}
    junto, vistos, novos = juntar(radar, estado, [n for _, itens, _ in colhidas for n in itens], regras, agora)
    agora_ = marcas(curadoria)
    mudou = mudancas(estado.get("curadoria", {}), agora_, curadoria, agora)
    ja = estado.get("prazos", {})
    perto = {f"{p['id']}|{p['data']}|{p['evento']}": ja.get(f"{p['id']}|{p['data']}|{p['evento']}", quando)
             for p in prazos(curadoria, hoje, PRAZO_PERTO)}
    if junto == radar and falhas == velhas and not mudou and set(perto) <= set(ja):
        return None
    vistos = {k: v for k, v in vistos.items() if dias(v["visto"], hoje) > -400}
    return arrumar(junto, hoje), {"vistos": dict(sorted(vistos.items())), "falhas": falhas, "curadoria": agora_, "prazos": perto,
                                  "datas": [{k: p[k] for k in ("data", "orgao", "evento")} for p in prazos(curadoria, hoje)],   # o jornal lê
                                  "mudancas": (mudou + estado.get("mudancas", []))[:20]}


# ---- escrever

def dia_br(s):
    return "/".join(s[:10].split("-")[::-1])


NOMES = {"salario": "Salário", "vagas": "vagas", "inscricoes": "inscrições", "banca": "banca"}


def detalhes(i):
    partes = [f"{i['fonte']}, {'publicado em ' + dia_br(i['publicado']) if i['publicado'] else 'visto em ' + dia_br(i['visto'])}"]
    if i["grupo"] == "vagas":
        partes += [f"Classificação automática {i['nota']} ({'; '.join(i['regras'])})"]
        partes += [x for x in (i["empresa"], i["modelo"], i["cidade"]) if x]
    else:
        partes += ["Palavras: " + ", ".join(i["palavras"])]
    if i["extraido"]:
        partes += ["; ".join(f"{NOMES[k]}: {v['valor']}" for k, v in i["extraido"].items()) + f" ({AVISO})"]
    return ". ".join(partes) + "."


def fazer_feed(curadoria, radar, estado):
    orgaos = {x["id"]: x["orgao"] for x in curadoria["concursos"]}
    entradas = []
    for i in radar:
        rotulo = f"Vaga {i['nota']}" if i["grupo"] == "vagas" else "Concurso"
        entradas.append((i["visto"], f"item/{i['id']}", f"{rotulo}: {i['titulo']}", i["link"], "Não conferido. " + detalhes(i)))
    for chave, quando in estado["prazos"].items():
        c, data, evento = chave.split("|", 2)
        entradas.append((quando, "prazo/" + resumir(chave), f"Prazo em {dia_br(data)}: {orgaos[c]}", f"{SITE}#{c}", f"{evento}, em {dia_br(data)}."))
    for m in estado["mudancas"]:
        entradas.append((m["quando"], "mudanca/" + resumir(m["quando"] + m["texto"]), "Curadoria: " + m["texto"], f"{SITE}#{m['id']}", m["texto"] + "."))
    for nome, f in estado["falhas"].items():
        entradas.append((f["desde"], "falha/" + resumir(f["desde"] + nome), f"Fonte com problema: {nome}", SITE, f["erro"]))
    entradas.sort(key=lambda e: (e[0], e[1]), reverse=True)
    ET.register_namespace("", ATOM)
    raiz = ET.Element(f"{{{ATOM}}}feed", {"{http://www.w3.org/XML/1998/namespace}lang": "pt-BR"})

    def por(pai, nome, texto=None, **atributos):
        e = ET.SubElement(pai, f"{{{ATOM}}}{nome}", atributos)
        e.text = texto

    segundos = lambda q: datetime.datetime.fromisoformat(q).isoformat(timespec="seconds")
    por(raiz, "title", "Concursos e editais")
    por(raiz, "subtitle", "Prazos, mudanças na curadoria e novidades dos feeds, sem IA")
    por(raiz, "id", SITE)
    por(raiz, "link", rel="self", type="application/atom+xml", href=SITE + "feed.xml")
    por(raiz, "link", rel="alternate", type="text/html", href=SITE)
    por(raiz, "updated", segundos(entradas[0][0]))
    a = ET.SubElement(raiz, f"{{{ATOM}}}author")
    por(a, "name", "Painel de concursos")
    for quando, chave, titulo, link, texto in entradas[:100]:
        e = ET.SubElement(raiz, f"{{{ATOM}}}entry")
        por(e, "title", titulo)
        por(e, "id", f"tag:resende-g.github.io,2027:concursos/{chave}")
        por(e, "link", rel="alternate", href=link)
        por(e, "updated", segundos(quando))
        por(e, "summary", texto)
    ET.indent(raiz)
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(raiz, encoding="unicode") + "\n"


def fazer_texto(curadoria, radar, estado, agora):
    hoje = agora.date()
    linhas = ["# Concursos e vagas", "", "## Próximos prazos", ""]
    linhas += [f"- **{dia_br(p['data'])}.** {p['orgao']}: {p['evento']}." for p in prazos(curadoria, hoje)[:8]] or ["Nenhum prazo pela frente."]
    recentes = [i for i in radar if dias(i["visto"][:10], hoje) > -3]
    for grupo, nome in (("concursos", "Concursos: novidades não conferidas"), ("vagas", "Vagas: novidades não conferidas")):
        itens = [i for i in recentes if i["grupo"] == grupo]
        linhas += ["", f"## {nome}", ""]
        linhas += [f"- **{J.ponto(i['titulo'])}** {detalhes(i)} [{i['fonte']}]({i['link']})" for i in itens[:15]] or ["Nada novo."]
        if len(itens) > 15:
            linhas.append(f"- E mais {len(itens) - 15} na página.")
    if novas := [m for m in estado["mudancas"] if dias(m["quando"][:10], hoje) > -7]:
        linhas += ["", "## Mudanças na curadoria", ""] + [f"- {m['texto']}." for m in novas]
    if estado["falhas"]:
        linhas += ["", "## Fontes com problema", ""] + [f"- {n}, desde {dia_br(f['desde'])}: {J.limpo(f['erro'])}" for n, f in estado["falhas"].items()]
    return J.vestir("\n".join(linhas), f"{hoje}", "por feeds e regras, sem IA").replace("tipo: jornal", "tipo: concursos", 1)


def fazer_pagina(destino, curadoria, radar, estado, agora, privado=None):
    destino.mkdir(parents=True, exist_ok=True)
    dados = {**curadoria, "atualizado": f"{agora:%Y-%m-%d}", "curadoria_de": curadoria["atualizado"], "radar": radar,
             "falhas": {n: f["desde"] for n, f in estado.get("falhas", {}).items()}}
    if privado:
        feitas = privado.get("inscricoes") or {}
        if sobra := set(feitas) - {c["id"] for c in curadoria["concursos"]}:
            raise Erro(f"privado.yaml: não existe concurso com o id {', '.join(sorted(sobra))}")
        dados["nota_do_dia"] = privado.get("nota_do_dia", "")
        dados["concursos"] = [{**c, **({"inscricao_feita": feitas[c["id"]]} if c["id"] in feitas else {})} for c in curadoria["concursos"]]
    (destino / "dados.json").write_text(json.dumps(dados, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    modelo = (PASTA / "pagina" / "index.html").read_text(encoding="utf-8")
    dentro = json.dumps(dados, ensure_ascii=False).replace("<", "\\u003c")
    if modelo.count("/*DADOS*/null") != 1:
        raise Erro("pagina/index.html: falta a marca /*DADOS*/null")
    (destino / "index.html").write_text(modelo.replace("/*DADOS*/null", dentro), encoding="utf-8")
    for a in (PASTA / "pagina").iterdir():
        if a.name != "index.html":
            shutil.copy(a, destino / a.name)
    for a in ("feed.xml", "ultima.md"):
        if (PASTA / a).exists():
            shutil.copy(PASTA / a, destino / a)


# ---- tudo junto

def ler_json(caminho, vazio):
    return json.loads(caminho.read_text(encoding="utf-8")) if caminho.exists() else vazio


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--validar", action="store_true")
    a.add_argument("--fontes", action="store_true")
    a.add_argument("--pagina", metavar="PASTA")
    a.add_argument("--local", action="store_true")
    o = a.parse_args()
    agora = datetime.datetime.now(FUSO)
    curadoria, regras = validar(ler_yaml(PASTA / "curadoria.yaml")), ler_regras(PASTA / "regras.yaml")
    fontes = ler_fontes((PASTA / "fontes.txt").read_text(encoding="utf-8"))
    if o.validar:
        return print(f"Tudo certo: {len(curadoria['concursos'])} concursos e {len(fontes)} fontes.")
    radar, estado = ler_json(PASTA / "radar.json", []), ler_json(PASTA / "estado.json", {})
    if o.pagina:
        fazer_pagina(pathlib.Path(o.pagina), curadoria, radar, estado, agora)
        return print("Página pública em", o.pagina)
    if o.local:
        if not (PASTA / "privado.yaml").exists():
            raise Erro("Falta concursos/privado.yaml. Copie de concursos/privado.exemplo.yaml.")
        fazer_pagina(PASTA / "_local", curadoria, radar, estado, agora, ler_yaml(PASTA / "privado.yaml") or {})
        return print("Abra no navegador:", PASTA / "_local" / "index.html")

    colhidas = colher(fontes, regras["vagas"]["buscas"], Rede(PASTA / ".cache"))
    for f, itens, falha in colhidas:
        if o.fontes:
            passam = sum(bool(avaliar(n, regras)) for n in itens)
            print(f"{f['grupo']:9} | {f['nome']:28} | {len(itens):4} itens | {passam:3} passam nas regras | {falha or 'ok'}")
        elif falha:
            print("fonte com problema:", f["nome"], falha, file=sys.stderr)
    if o.fontes:
        return
    novo = atualizar(curadoria, regras, radar, estado, colhidas, agora)
    if not novo:
        return print("Nada mudou.")
    radar, estado = novo
    for nome, valor in (("radar.json", radar), ("estado.json", estado)):
        (PASTA / nome).write_text(json.dumps(valor, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (PASTA / "feed.xml").write_text(fazer_feed(curadoria, radar, estado), encoding="utf-8")
    (PASTA / "ultima.md").write_text(fazer_texto(curadoria, radar, estado, agora), encoding="utf-8")
    print(f"Gravado: {len(radar)} itens no radar, {len(estado['falhas'])} fontes com problema.")


if __name__ == "__main__":
    try:
        main()
    except Erro as erro:
        sys.exit(str(erro))
