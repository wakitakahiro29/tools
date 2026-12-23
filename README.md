# tools

| file | すること | shortcut |
|---|---|---|
| `md2pptx.py` | Markdown から PowerPoint を作る（md と同じ folder にできる） | md を開いて `Ctrl+Alt+S` |
| `ctx.py` | list（txt）に書いた file を bundle して clipboard に入れる。Word・Excel・PowerPoint・PDF・notebook も読める | txt を開いて `Ctrl+Alt+C` |

## 準備

1. この repository を、project の `tools/` に置く
2. `python -m pip install python-pptx jupytext openpyxl pdfplumber`（pandoc がなければ `pypandoc_binary` も）
3. `vscode/tasks.json` を、project の `.vscode/tasks.json` に copy する
4. `vscode/keybindings.json` の中身を、VS Code の「Preferences: Open Keyboard Shortcuts (JSON)」に足す
