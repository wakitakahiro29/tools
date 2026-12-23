"""複数の file を bundle して clipboard に入れる。使い方: python ctx.py list.txt

list.txt には、1行に1つ path を書く。path は project の root（tools/ の1つ上）から。
VS Code の「Copy Relative Path」を、そのまま paste できる。
Word・Excel・PowerPoint・PDF・notebook も、そのまま書ける（readers.py が Markdown にする）。
同じ content は、local/context.md にも残る。
長いときは split して、全部を clipboard history（Win+V）に入れる。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
from clip import send
from readers import load

# 1. list の file を読んで bundle する
root = Path(__file__).resolve().parent.parent
out = []
for p in load(sys.argv[1]).split("\n"):
    p = p.strip().strip('"').replace("\\", "/")  # Windows の path も読めるようにする
    if p:
        out.append(f'<file path="{p}">\n{load(root / p)}\n</file>')

text = "\n\n".join(out)
local = Path(__file__).resolve().parent / "local"
local.mkdir(exist_ok=True)
(local / "context.md").write_text(text, encoding="utf-8")

# 2. clipboard に入れる
send(text)
