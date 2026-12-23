"""複数の file を bundle して clipboard に入れる。使い方: python ctx.py list.txt

list.txt には、1行に1つ path を書く（list.txt がある folder から見た path）。
長いときは split して、全部を clipboard history（Win+V）に入れる。
"""
import subprocess, sys, time
from pathlib import Path

LIMIT = 10000  # 1回に paste する文字数


def copy(s):
    subprocess.run("clip", input=s.encode("utf-16"), check=True)


def load(path):
    if path.suffix == ".ipynb":
        import jupytext
        return jupytext.writes(jupytext.read(path), fmt="py:percent")
    return path.read_text(encoding="utf-8")


# 1. list の file を読んで bundle する
base = Path(sys.argv[1]).parent
out = []
for p in Path(sys.argv[1]).read_text(encoding="utf-8").split("\n"):
    p = p.strip()
    if p:
        out.append(f'<file path="{p}">\n{load(base / p)}\n</file>')

text = "\n\n".join(out)
Path("context.md").write_text(text, encoding="utf-8")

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
