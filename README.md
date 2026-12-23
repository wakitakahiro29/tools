# tools

| file | すること | shortcut |
|---|---|---|
| `md2pptx.py` | Markdown から PowerPoint を作る（md と同じ folder にできる） | md を開いて `Ctrl+Alt+S` |
| `ctx.py` | list（txt）に書いた file を bundle して clipboard に入れる。Word・Excel・PowerPoint・PDF・notebook も読める | txt を開いて `Ctrl+Alt+C` |
| `dbmap.py` | DB に何が入っているかの地図を Markdown で作る | なし（下を見る） |

list（txt）はどの folder に置いてもよい。中の path は project の root から書く（VS Code の「Copy Relative Path」をそのまま paste できる）。

## DB の地図

1. `tools/local/db.txt` を作り、`名前 = 接続先の URL` を書く（例は `dbmap.py` の先頭）
2. `python tools/dbmap.py` で、全 table の一覧 `tools/local/db/名前/index.md` ができる
3. `index.md` を chat に渡して「〇〇の data はどの table？」と聞く
4. `python tools/dbmap.py price.daily` で、その table の列・期間・値の例ができる

## 準備

1. この repository を、project の `tools/` に置く
2. `python -m pip install python-pptx jupytext openpyxl pdfplumber sqlalchemy`（pandoc がなければ `pypandoc_binary` も）
3. `vscode/tasks.json` の中身を、VS Code の「Tasks: Open User Tasks」（選ばせる画面が出たら Others）で開く file に貼る
4. `vscode/keybindings.json` の中身を、VS Code の「Preferences: Open Keyboard Shortcuts (JSON)」に足す

会社の PowerPoint template を使うときは、`tools/local/template.pptx` に置く。

## update

自分の file（`db.txt`、`template.pptx`、`db/`、`context.md`）は全部 `local/` に入る。
`local/` だけ残して、ほかは新しい version に replace してよい。`local/` は commit されない。
