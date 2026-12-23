"""複数の file を bundle して clipboard に入れる。使い方: python ctx.py list.txt

list.txt には、1行に1つ path を書く。path は project の root（tools/ の1つ上）から。
VS Code の「Copy Relative Path」を、そのまま paste できる。
Word・Excel・PowerPoint・PDF・notebook も、そのまま書ける（readers.py が Markdown にする）。
同じ content は、local/context.md にも残る。
長いときは split して、全部を clipboard history（Win+V）に入れる。
"""
import subprocess, sys, time
from pathlib import Path

from readers import load

LIMIT = 10000  # 1回に paste する文字数


def copy(s):
    subprocess.run("clip", input=s.encode("utf-16"), check=True)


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

# 2. split して clipboard history に入れる
parts = [text[i:i + LIMIT] for i in range(0, len(text), LIMIT)]
n = len(parts)
for k in range(n, 0, -1):  # 後ろから copy して、1 を一番上にする
    part = parts[k - 1]
    if k < n:
        part = f"資料 {k}/{n} です。まだ続くので「OK」とだけ答えて。\n\n{part}"
    elif n > 1:
        part = f"資料 {k}/{n} です。これで全部です。\n\n{part}"
    copy(part)
    print(f"{k}/{n} copied")
    time.sleep(1)  # 速すぎると history に残らないことがある
