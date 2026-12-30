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

O programa junta as matérias que falam do mesmo fato. O que saiu em mais veículos vem primeiro.

## Fazer uma edição com qualquer IA, ou à mão

```sh
python3 jornal.py --candidatas              # as notícias do dia, agrupadas, com os links
python3 jornal.py --publicar minha.md       # confere e grava
```

As regras do texto estão em [`EDITOR.md`](EDITOR.md).

## Quem faz todo dia

1. Às 5h17, o GitHub monta a edição por RSS, sem IA (`.github/workflows/jornal.yml`).
2. Perto das 5h50, uma tarefa agendada escreve por cima uma edição escolhida e resumida. Se ela falhar, vale a do passo 1.

Horários de Salvador. O GitHub pode atrasar alguns minutos.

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

## Testes

```sh
python3 -m unittest discover tests
```
