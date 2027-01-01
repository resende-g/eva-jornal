# Fontes testadas

Teste de 01/01/2027, com `python3 concursos.py --fontes`. O programa lê o `robots.txt` de cada site antes de abrir qualquer página.

## Em uso

| Fonte | Como lê | Itens | Observação |
|---|---|---|---|
| PCI Concursos, Bahia | página da lista | 23 | Não tem RSS. Não diz quando publicou, então aparece "vista em". |
| PCI Concursos, nacional | página da lista | 8 | O mesmo. |
| Gran Cursos, Bahia | API do WordPress | 30 | O feed da categoria redireciona para a página. A API funciona. |
| Gran Cursos | RSS | 30 | |
| JC Concursos | RSS | 28 | O feed tem 30; as ofertas de loja são puladas. |
| Estratégia Concursos | RSS | 10 | O endereço antigo redireciona. O feed está em `/portal/feed/`. |
| Direção Concursos | sitemap de notícias | 11 | Tem `rss.xml`, mas vazio. |
| Qconcursos Folha Dirigida | sitemap de notícias | 147 | Não tem RSS. O sitemap é anunciado no `robots.txt`. |
| FGV | página de concursos | 35 | O RSS existe, mas vem vazio. A página não traz data. |
| Querido Diário, Salvador | API | 10 | Funciona, mas o último diário de Salvador com o termo é de 18/09/2026. Só entra o que tem até 30 dias. |
| Gupy | API do portal | 105 | Somando as 9 buscas. O endereço antigo da API dá 404. |
| Remotar | API | 346 | Somando as 9 buscas. A busca deles é larga; a regra do título filtra. |
| Comunidade Vibe Coders | página da busca pronta | 30 | Não tem feed. Cibersegurança júnior. |

## Fora

| Fonte | Por quê |
|---|---|
| Cebraspe | O `robots.txt` proíbe todo o site. |
| FCC | O `robots.txt` proíbe `/concursos/` e `/rss/`. Sem feed fora dali. |
| Cesgranrio | Recusa o acesso (403). |
| IBADE | O feed existe, mas está vazio. |
| AOCP | Sem feed nem API encontrados. |
| DOU, busca da Imprensa Nacional | O `robots.txt` proíbe `/consulta`. O Ro-DOU é um programa para instalar, que usa essa mesma busca. |
| DOE-BA | O site derrubou a conexão no teste. |
| Escavador | Recusa robôs (403). |
| Jusbrasil | O `robots.txt` não permite. |
| Turivius, Projuris e Aurum | Os feeds funcionam, mas são do blog de marketing, sem vagas. |

Os editais do Cebraspe, da FCC e da Cesgranrio ainda chegam pelos sites de notícia.
