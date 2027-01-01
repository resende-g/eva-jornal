#!/usr/bin/env python3
"""O jornal do dia da Eva, feito de RSS. Só Python 3.9 ou mais novo: sem IA, sem conta, sem instalar nada.

  python3 jornal.py                     monta a edição de hoje e grava em edicoes/ e em ultima.md
  python3 jornal.py --se-faltar         o mesmo, mas não mexe se a edição de hoje já existe
  python3 jornal.py --candidatas        mostra as notícias do dia, já agrupadas, para alguém escolher
  python3 jornal.py --publicar a.md     confere e grava uma edição escrita por outra pessoa ou por uma IA
  python3 jornal.py --mostrar           monta e só mostra, sem gravar

Como escolhe sem IA: junta as matérias que falam do mesmo fato pelas palavras do título. Fato que saiu
em mais veículos vem primeiro; depois, o mais novo. Cada seção leva até cinco, sem repetir veículo demais.
As fontes estão em fontes.txt.

No fim vão as partes Concursos e Vagas, com o que o concursos.py gravou em concursos/. Se aquilo faltar ou
estiver quebrado, o jornal sai sem elas.
"""
import argparse
import concurrent.futures
import datetime
import email.utils
import html
import json
import pathlib
import re
import sys
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET

AQUI = pathlib.Path(__file__).resolve().parent
FUSO = datetime.timezone(datetime.timedelta(hours=-3))  # Salvador, sem horário de verão
POR_SECAO, POR_VEICULO = 5, 2
JANELA = 28            # horas. Se uma seção tiver pouco, olha até JANELA_LARGA
JANELA_LARGA = 96
LIMITE = 48 * 1024     # a Eva lê até 64 KB
FIM = "<!-- fim -->"   # a Eva só aceita o arquivo que chegou até aqui
MESES = {m: i + 1 for i, m in enumerate("jan fev mar abr mai jun jul ago set out nov dez".split())}
VAZIAS = set("""a ao aos as à às ante após até com contra da das de dela dele do dos e é em entre era essa esse esta este
eu foi foram há isso já lhe mais mas na nas no nos não o os ou para pela pelas pelo pelos por pode podem qual quais quando que
quem se sem ser será seu seus são sobre sua suas também tem têm ter um uma vai vão veja entenda saiba como diz dizem afirma novo
nova novos novas ano anos dia dias hoje após assista leia brasil brasileiro brasileira governo federal""".split())


NAO_E_NOTICIA = re.compile(r"(?i)^(vídeos?|fotos?|áudio|ao vivo|podcast|quiz|opinião|charge)\b\s*[:|]")


# ---- ler

def fontes(texto):
    saida = []
    for linha in texto.splitlines():
        linha = linha.strip()
        if linha and not linha.startswith("#"):
            partes = [p.strip() for p in linha.split("|")]
            saida.append({"secao": partes[0], "nome": partes[1], "url": partes[2],
                          "pular": partes[3].split() if len(partes) > 3 else []})
    return saida


def baixar(url):
    pedido = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; leitor de RSS)",
                                                  "Accept": "application/rss+xml, application/xml, text/xml, */*"})
    with urllib.request.urlopen(pedido, timeout=25) as r:
        return r.read(6_000_000)


def quando(s):
    """As datas dos feeds vêm de quatro jeitos. Sem data não dá para saber se é de hoje: devolve None."""
    s = (s or "").strip()
    m = re.match(r"\w+,\s+(\w{3})\s+(\d+)\s+(\d{4})\s+(\d+):(\d+)", s)  # STJ: "Ter, dez 29 2026 14:26:00"
    if m and m[1].lower() in MESES:
        return datetime.datetime(int(m[3]), MESES[m[1].lower()], int(m[2]), int(m[4]), int(m[5]), tzinfo=FUSO)
    try:
        d = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        try:
            d = email.utils.parsedate_to_datetime(s)
        except (TypeError, ValueError, IndexError):
            return None
    return d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)


def limpo(s):
    """Texto puro: sem HTML, sem emoji e sem os sinais que o Markdown entende."""
    s = html.unescape(html.unescape(s or ""))
    s = re.sub(r"(?is)<(script|style|figure|figcaption)\b.*?</\1>", " ", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = "".join(c for c in s if unicodedata.category(c) not in ("So", "Cs", "Co", "Cn", "Cf", "Cc") or c in "\n\t°")
    s = re.sub(r"[*_`\[\]<>#|~=\\]+", " ", s)
    return re.sub(r"\s+([,.;:!?])", r"\1", re.sub(r"\s+", " ", s)).strip()


def resumo(item, titulo):
    """A linha fina, ou o começo do primeiro parágrafo: até duas frases curtas. O resto está no link."""
    for campo in ("subtitle", "description", "summary", "encoded"):
        bruto = item.get(campo) or ""
        paragrafos = re.findall(r"(?is)<p\b[^>]*>(.*?)</p>", html.unescape(bruto) if "&lt;p" in bruto else bruto) or [bruto]
        for p in paragrafos:
            t = re.sub(r"\s*(Leia mais|Leia também|Continue lendo|The post|O post)\b.*$", "", limpo(p))
            if len(t) < 40 or t.lower().rstrip(".") == titulo.lower().rstrip("."):
                continue
            curto = ""
            for frase in re.split(r"(?<=[.!?])\s+(?=[A-ZÀ-Ú“\"0-9])", t):
                if curto and len(curto) + len(frase) > 240:
                    break
                curto = (curto + " " + frase).strip()
            if len(curto) > 300:
                curto = curto[:300].rsplit(" ", 1)[0].rstrip(",;:") + "..."
            return curto if curto[-1] in ".!?”\"" else curto + "."
    return ""


def endereco(s):
    s = (s or "").strip().split("*http")[-1]          # Folha: redir.folha.com.br/...*https://...
    s = s if s.startswith("http") else "http" + s
    s = re.sub(r"[?&](utm_|at_)[^#]*", "", s)
    return s if re.match(r"https?://[\w.-]+/[^\s()<>\"]*$", s) else None


def ler(fonte, bruto):
    noticias = []
    for e in ET.fromstring(bruto).iter():
        if e.tag.split("}")[-1] not in ("item", "entry"):
            continue
        item = {}
        for c in e:
            nome = c.tag.split("}")[-1]
            item.setdefault(nome, "".join(c.itertext()) or c.get("href") or "")
        titulo, link = limpo(item.get("title")), endereco(item.get("link"))
        data = quando(item.get("pubDate") or item.get("date") or item.get("published") or item.get("updated"))
        if not titulo or not link or not data or any(p in link for p in fonte["pular"]) or NAO_E_NOTICIA.search(titulo):
            continue
        noticias.append({"secao": fonte["secao"], "veiculo": fonte["nome"], "titulo": titulo.rstrip("."),
                         "link": link, "data": data, "resumo": resumo(item, titulo)})
    return noticias


def colher(lista, trazer=baixar):
    """Lê todas as fontes. Uma que falhe não derruba o jornal."""
    noticias, falhas = [], []

    def uma(f):
        try:
            achadas = ler(f, trazer(f["url"]))
            return achadas, None if achadas else "veio vazia"
        except Exception as erro:  # rede, XML torto, o que for
            return [], f"{type(erro).__name__}: {erro}"

    with concurrent.futures.ThreadPoolExecutor(8) as varios:
        for f, (achadas, falha) in zip(lista, varios.map(uma, lista)):
            noticias += achadas
            if falha:
                falhas.append(f"{f['secao']} / {f['nome']}: {falha}")
    return noticias, falhas


# ---- escolher

def palavras(titulo):
    s = "".join(c for c in unicodedata.normalize("NFD", titulo.lower()) if unicodedata.category(c) != "Mn")
    sem = {"".join(c for c in unicodedata.normalize("NFD", v) if unicodedata.category(c) != "Mn") for v in VAZIAS}
    return {p[:6] for p in re.findall(r"[a-z0-9]{2,}", s) if p not in sem}


def mesmo_fato(a, b):
    """a e b = (palavras do título, palavras do título e do resumo)."""
    comuns = len(a[0] & b[0])
    if comuns >= 3 and comuns / max(1, min(len(a[0]), len(b[0]))) >= .5:
        return True
    # títulos diferentes para o mesmo fato: o resumo desempata
    todas = len(a[1] & b[1])
    return comuns >= 2 and todas >= 7 and todas / max(1, min(len(a[1]), len(b[1]))) >= .4


def agrupar(noticias):
    grupos = []
    for n in sorted(noticias, key=lambda n: n["data"], reverse=True):
        p = palavras(n["titulo"]), palavras(n["titulo"] + " " + n["resumo"])
        for g in grupos:
            if any(n["link"] == o["link"] or mesmo_fato(p, q) for o, q in zip(g["noticias"], g["palavras"])):
                break
        else:
            g = {"noticias": [], "palavras": []}
            grupos.append(g)
        g["noticias"].append(n)
        g["palavras"].append(p)
    for g in grupos:
        # quem conta a história é a matéria com resumo; entre elas, a mais nova
        g["noticias"].sort(key=lambda n: (not n["resumo"], -n["data"].timestamp()))
        secoes = [n["secao"] for n in g["noticias"]]
        g["secao"] = max(dict.fromkeys(secoes), key=secoes.count)
        g["veiculos"] = list(dict.fromkeys(n["veiculo"] for n in g["noticias"]))
        g["data"] = max(n["data"] for n in g["noticias"])
        # só o que saiu agora dá peso: assunto da semana passada não vira manchete por causa de uma matéria nova
        recentes = [n for n in g["noticias"] if (g["data"] - n["data"]).total_seconds() < JANELA * 3600]
        g["nota"] = 3 * (len({n["veiculo"] for n in recentes}) - 1) + min(len(recentes), 4) + (2 if g["noticias"][0]["resumo"] else 0)
    return grupos


def escolher(noticias, agora, secoes, quantas=POR_SECAO, por_veiculo=POR_VEICULO):
    horas = lambda g: (agora - g["data"]).total_seconds() / 3600
    # um relógio de site adiantado não vira notícia do futuro
    grupos = [g for g in agrupar(n for n in noticias if (n["data"] - agora).total_seconds() < 3 * 3600)]
    jornal = {}
    for secao in secoes:
        jornal[secao], conta = [], {}
        minhas = [g for g in grupos if g["secao"] == secao]
        for de, ate in ((-9, JANELA), (JANELA, JANELA_LARGA)):
            if len(jornal[secao]) >= 3:
                break
            for g in sorted((g for g in minhas if de <= horas(g) < ate), key=lambda g: (-g["nota"] + horas(g) / 12)):
                v = g["noticias"][0]["veiculo"]
                if len(jornal[secao]) < quantas and conta.get(v, 0) < por_veiculo:
                    jornal[secao].append(g)
                    conta[v] = conta.get(v, 0) + 1
    return jornal


# ---- escrever

def ligacoes(g, maximo=3):
    primeiro = {}
    for n in g["noticias"]:
        primeiro.setdefault(n["veiculo"], n["link"])
    return ", ".join(f"[{v}]({l})" for v, l in list(primeiro.items())[:maximo])


def ponto(s):
    return s if s[-1] in ".!?" else s + "."


def redigir(jornal, agora):
    todas = [g for gs in jornal.values() for g in gs]
    if not todas:
        return None
    capa = max(todas, key=lambda g: (g["nota"], g["data"]))
    n = capa["noticias"][0]
    linhas = [f"# {n['titulo']}", "", f"{n['resumo'] or 'Leia no link.'} {ligacoes(capa)}", ""]
    for secao, gs in jornal.items():
        resto = [g for g in gs if g is not capa]
        if resto:
            linhas += [f"## {secao}", ""]
            for g in resto:
                n = g["noticias"][0]
                linhas.append(f"- **{ponto(n['titulo'])}** {n['resumo']} {ligacoes(g)}".replace("  ", " "))
            linhas.append("")
    linhas.append(f"Edição montada por RSS, sem IA, às {agora.hour}h{agora.minute:02d}.")
    return "\n".join(linhas)


def concursos_e_vagas(agora, pasta=AQUI / "concursos", quantos=5):
    """As partes Concursos e Vagas: os próximos prazos e os itens do radar, os novos primeiro. Nunca derruba o jornal."""
    try:
        hoje = f"{agora:%Y-%m-%d}"
        dia = lambda d: f"{d[8:10]}/{d[5:7]}"
        estado = json.loads((pasta / "estado.json").read_text(encoding="utf-8"))
        radar = json.loads((pasta / "radar.json").read_text(encoding="utf-8"))

        def encerrado(i):
            fins = re.findall(r"(\d\d)/(\d\d)/(\d{4})", i["extraido"].get("inscricoes", {}).get("valor", ""))
            return bool(fins) and "-".join(reversed(fins[-1])) < hoje

        def melhores(grupo):
            idade = lambda d: (agora.date() - datetime.date.fromisoformat(d[:10])).days
            itens = [i for i in radar if i["grupo"] == grupo and idade(i["publicado"] or i["visto"]) <= 30 and not encerrado(i)]
            # os de ontem para cá vêm antes; depois, a nota; por fim, o mais recente. O sort mantém a ordem do radar
            return sorted(itens, key=lambda i: (idade(i["visto"]) > 1, -i.get("pontos", 0)))[:quantos]

        def linha(i, *partes):
            return f"- **{ponto(i['titulo'])}** {ponto(', '.join(p for p in partes if p))} [{i['fonte']}]({i['link']})"

        datas = [d for d in estado["datas"] if d["data"] >= hoje][:quantos]
        linhas = ["## Concursos", ""] + [f"- **{dia(d['data'])}.** {d['orgao']}: {ponto(d['evento'])}" for d in datas]
        rotulos = (("vagas", "vagas: "), ("salario", "salário: "), ("inscricoes", "inscrições: "))
        for i in melhores("concursos"):
            linhas.append(linha(i, *(r + i["extraido"][k]["valor"] for k, r in rotulos if k in i["extraido"]), "não conferido"))
        linhas += ["", "## Vagas", ""]
        for i in melhores("vagas"):
            salario = i["extraido"].get("salario", {}).get("valor")
            linhas.append(linha(i, i["empresa"], i["modelo"], i["cidade"], salario, f"nota automática {i['nota']}"))
        if linhas[-1] == "":
            linhas.append("Nenhuma vaga hoje.")
        return "\n".join(linhas)
    except Exception as erro:  # arquivo que falta, JSON torto, campo que mudou
        print(f"jornal sem concursos e vagas: {type(erro).__name__}: {erro}", file=sys.stderr)
        return ""


def juntar(corpo, bloco):
    """Põe o bloco no fim, antes da linha 'Edição montada'. Se o corpo já trouxer um, troca."""
    if not bloco:
        return corpo
    corpo = re.sub(r"(?ms)^## (Concursos|Vagas)\s*$.*?(?=^## |^Edição montada|^<!-- fim|\Z)", "", corpo)
    antes, montada, resto = corpo.partition("\nEdição montada")
    return f"{antes.replace(FIM, '').rstrip()}\n\n{bloco}\n{montada}{resto}"


def vestir(corpo, dia, feito):
    """Põe o cabeçalho e a marca do fim. O corpo é só o Markdown."""
    corpo = re.sub(r"\A---\n.*?\n---\n", "", corpo.replace("\r\n", "\n").lstrip("\ufeff\n "), flags=re.S)
    corpo = corpo.replace(FIM, "").strip()
    # no Kindle o link vira só o nome do veículo: entre parênteses, ele não se confunde com o texto
    corpo = re.sub(r"(?m) (\[[^\]\n]+\]\(https?://[^)\s]+\)(?:, \[[^\]\n]+\]\(https?://[^)\s]+\))*)\.?$", r" (\1)", corpo)
    return f"---\ntipo: jornal\ndata: {dia}\nfeito: {feito}\n---\n{corpo}\n\n{FIM}\n"


def problemas(texto, secoes):
    p = []
    if len(texto.encode()) > LIMITE:
        p.append(f"tem mais de {LIMITE // 1024} KB")
    if len(re.findall(r"(?m)^# \S", texto)) != 1:
        p.append("precisa de uma manchete, e só uma, numa linha começada por '# '")
    faltam = [s for s in secoes if not re.search(rf"(?m)^## {re.escape(s)}\s*$", texto)]
    if faltam:
        p.append("falta a seção " + ", ".join(faltam))
    if not re.search(r"\]\(https?://", texto):
        p.append("não tem nenhum link para as fontes")
    return p


def gravar(texto, dia, pasta=AQUI):
    (pasta / "edicoes").mkdir(exist_ok=True)
    (pasta / "edicoes" / f"{dia}.md").write_text(texto, encoding="utf-8")
    ultimas = sorted((pasta / "edicoes").glob("????-??-??.md"))
    (pasta / "ultima.md").write_text(ultimas[-1].read_text(encoding="utf-8"), encoding="utf-8")


def candidatas(jornal):
    linhas = []
    for secao, gs in jornal.items():
        linhas.append(f"== {secao}")
        for g in gs:
            n = g["noticias"][0]
            linhas += [f"* {n['titulo']}", f"  {g['data'].astimezone(FUSO):%d/%m %Hh%M} | {', '.join(g['veiculos'])}"]
            linhas += [f"  {n['resumo']}"] if n["resumo"] else []
            linhas += [f"  {o['veiculo']}: {o['link']}" for o in g["noticias"][:4]]
    return "\n".join(linhas)


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--se-faltar", action="store_true")
    a.add_argument("--candidatas", action="store_true")
    a.add_argument("--mostrar", action="store_true")
    a.add_argument("--publicar", metavar="ARQUIVO")
    a.add_argument("--feito", default="escolhida e resumida por uma IA", help="como a edição publicada foi feita")
    o = a.parse_args()
    agora = datetime.datetime.now(FUSO)
    dia = f"{agora:%Y-%m-%d}"
    lista = fontes((AQUI / "fontes.txt").read_text(encoding="utf-8"))
    secoes = list(dict.fromkeys(f["secao"] for f in lista))

    if o.publicar:
        texto = vestir(juntar(pathlib.Path(o.publicar).read_text(encoding="utf-8"), concursos_e_vagas(agora)), dia, limpo(o.feito))
        ruins = problemas(texto, secoes)
        if ruins:
            sys.exit("Não publiquei: " + "; ".join(ruins) + ".")
        gravar(texto, dia)
        return print(f"Edição de {dia} gravada, com {len(texto.encode()) // 1024} KB.")
    if o.se_faltar and (AQUI / "edicoes" / f"{dia}.md").exists():
        return print(f"A edição de {dia} já existe.")

    noticias, falhas = colher(lista)
    for f in falhas:
        print("fonte com problema:", f, file=sys.stderr)
    if o.candidatas:
        return print(candidatas(escolher(noticias, agora, secoes, 14, 5)))
    corpo = redigir(escolher(noticias, agora, secoes), agora)
    if not corpo:
        sys.exit("Nenhuma fonte respondeu: a edição de hoje não foi feita.")
    texto = vestir(juntar(corpo, concursos_e_vagas(agora)), dia, "por RSS, sem IA")
    if o.mostrar:
        return print(texto)
    gravar(texto, dia)
    print(f"Edição de {dia} gravada, com {len(texto.encode()) // 1024} KB.")


if __name__ == "__main__":
    main()
