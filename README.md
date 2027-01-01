# Jornal da Eva

O jornal do dia da Eva, a tela inicial de um Kindle: as principais notícias de política, direito, tecnologia e ciência, em Markdown.

- **`ultima.md`**: a edição mais nova. É o arquivo que a Eva busca.
- **`edicoes/AAAA-MM-DD.md`**: todas as edições.
- **`fontes.txt`**: os feeds RSS, por seção.

As notícias são dos veículos citados. Aqui ficam o título ou o fato, um resumo curto e o link.

## Fazer uma edição sem IA

Só precisa de Python 3.9 ou mais novo. Não há conta, chave nem nada para instalar.

```sh
python3 jornal.py --mostrar      # monta e mostra
python3 jornal.py                # monta e grava
```

No fim entram os prazos de concursos e as vagas do dia, do [painel](concursos/README.md). Se o painel falhar, o jornal sai sem essa parte.

O programa junta as matérias que falam do mesmo fato. O que saiu em mais veículos vem primeiro.

## Fazer uma edição com qualquer IA, ou à mão

```sh
python3 jornal.py --candidatas              # as notícias do dia, agrupadas, com os links
python3 jornal.py --publicar minha.md       # confere e grava
```

As regras do texto estão em [`EDITOR.md`](EDITOR.md).

## Quem faz todo dia

O GitHub, sozinho e sem IA (`.github/workflows/jornal.yml`). Ele lê os feeds, monta a edição e grava. Tenta dez vezes, das 18h23 da véspera às 12h07: a primeira que rodar no dia faz a edição, as outras não mexem. Não precisa de computador ligado, conta nem chave.

Horários de Salvador. São vários, e desde a véspera, porque o GitHub pode atrasar horas ou pular um deles.

Uma IA pode escrever por cima, com as regras do `EDITOR.md`. É opcional: sem ela, vale a edição por RSS.

Para fazer à mão, sem instalar nada: no GitHub, **Actions > Jornal do dia > Run workflow**. Marque a caixa para trocar a edição de hoje por uma nova. Se der erro, é ali que ele aparece.

## O formato

```
---
tipo: jornal
data: 2026-12-30
feito: por RSS, sem IA
---
# Manchete

Texto da manchete. ([Veículo](https://...))

## Política

- **Título.** Resumo. ([Veículo](https://...))

<!-- fim -->
```

A última linha diz que o arquivo chegou inteiro. O `jornal.py` põe o cabeçalho e essa linha.

## O painel de concursos

O mesmo repositório faz, com feeds e regras, um painel público de concursos e vagas. Está tudo em [`concursos/`](concursos/README.md).

## Testes

```sh
python3 -m unittest discover tests    # os do painel precisam de: pip install pyyaml
```
