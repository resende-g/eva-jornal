# Jornal da Eva

Repositório público com o jornal do dia. Responda em português do Brasil, simples.

- Para fazer a edição, siga `EDITOR.md`. Commit e push direto na `main`, sem branch nem pull request: é dali que o Kindle lê.
- `ultima.md` e `edicoes/` são gravados por `jornal.py`. Não edite à mão.
- Nada pessoal, nenhuma senha e nenhum endereço de rede.
- Mudou `jornal.py`? Rode `python3 -m unittest discover tests`. O Kindle depende do cabeçalho com `data:` e da última linha, `<!-- fim -->`.
