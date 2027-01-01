# Painel de concursos

Atualiza-se sozinho todo dia, no GitHub, com feeds, APIs públicas e regras. Sem IA.

- **Página:** https://resende-g.github.io/eva-jornal/concursos/
- **Feed:** https://resende-g.github.io/eva-jornal/concursos/feed.xml

Os endereços passam a valer quando o GitHub Pages for ligado: **Settings > Pages > Source: GitHub Actions**.

## Adicionar ou editar um concurso

1. Abra `curadoria.yaml` no GitHub e toque no lápis.
2. Para um concurso novo, copie um bloco que começa em `- id:` e troque os valores. Ou use **Promover para a curadoria**, na página, e cole o esqueleto no fim da lista `concursos`.
3. Datas são `AAAA-MM-DD`. Texto com `: ` no meio precisa de aspas.
4. Salve na `main`. A página se atualiza em alguns minutos.

Se algo estiver errado, a execução para, a página antiga continua no ar e o erro diz o campo. Aparece em **Actions > Painel de concursos**.

## Inscrições feitas

O repositório é público, então elas ficam só no seu computador:

```sh
cp concursos/privado.exemplo.yaml concursos/privado.yaml    # e edite
python3 concursos.py --local                                # cria concursos/_local/index.html
```

## Ajustar as regras

Tudo em `regras.yaml`: palavras que incluem e excluem concursos, o que pesquisar nas vagas e os pontos da nota S a D. Cada vaga mostra as regras que pesaram. Se uma regra nova recusar um item que ainda está na fonte, ele sai do radar.

## Incluir uma fonte

Uma linha em `fontes.txt`: `grupo | nome | formato | endereço`. Para RSS ou Atom, o formato é `rss`. Para sitemap de notícias, `sitemap`. Depois teste:

```sh
pip install pyyaml
python3 concursos.py --fontes
```

O que já foi testado está em [`FONTES.md`](FONTES.md).

## No Kindle

Todo dia o jornal leva, no fim do `ultima.md` da raiz, até 5 prazos, 5 concursos e 5 vagas. Os novos vêm primeiro. Nada das suas inscrições vai junto.

## Arquivos gerados, para não editar

`radar.json`, `estado.json`, `feed.xml` e `ultima.md`. Só mudam quando há item novo, prazo a 7 dias, curadoria editada ou fonte que caiu ou voltou.
