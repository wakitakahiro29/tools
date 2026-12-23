"""複数の file を bundle して clipboard に入れる。使い方: python ctx.py list.txt

list.txt には、1行に1つ path を書く。path は project の root（utility/ の1つ上）から。
VS Code の「Copy Relative Path」を、そのまま paste できる。
Word・Excel・PowerPoint・PDF・notebook も、そのまま書ける（readers.py が Markdown にする）。
同じ content は utility/local/context.md にも残る。
長いときは split して、全部を clipboard history（Win+V）に入れる。

Cline から使うとき（結果を file に書く）:
    python utility/tools/ctx.py --size --out utility/local/out/size-1.md var/ctx.txt   文字数だけ調べる
    python utility/tools/ctx.py --out utility/local/out/ctx-1.md var/ctx.txt           clipboard に入れる
    python utility/tools/ctx.py --paste --out utility/local/out/chat-1.md              clipboard の text を file にする
"""
import argparse, contextlib, io, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
from clip import LIMIT, paste, send
from readers import load

home = Path(__file__).resolve().parent.parent   # utility/
root = home.parent                               # project の root


def bundle(listfile, size_only):
    out, sizes, lost = [], [], []
    for p in load(listfile).split("\n"):
        p = p.strip().strip('"').replace("\\", "/")  # Windows の path も読めるようにする
        if not p:
            continue
        try:
            text = load(root / p)
        except SystemExit as e:
            if not size_only:
                raise
            lost.append(str(e.code))
            continue
        out.append(f'<file path="{p}">\n{text}\n</file>')
        sizes.append((len(text), p))
    text = "\n\n".join(out)
    if size_only:
        print("\n".join(f"{n:>8,} 文字  {p}" for n, p in sizes))
        print(f"{len(text):>8,} 文字  合計（paste {max(1, -(-len(text) // LIMIT))} 回）")
        print("\n".join(lost))
        return
    local = home / "local"
    local.mkdir(exist_ok=True)
    (local / "context.md").write_text(text, encoding="utf-8")
    send(text)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("list", nargs="?")
    ap.add_argument("--size", action="store_true")
    ap.add_argument("--paste", action="store_true")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    if not a.list and not a.paste:
        ap.error("list の txt を書いてください")

    def work():
        if a.paste:
            print(paste() or "clipboard に text がありません")
        else:
            bundle(a.list, a.size)

    if not a.out:
        return work()
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("（run 中）\n", encoding="utf-8")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            work()
        except SystemExit as e:
            print(e.code)
        except Exception as e:
            print(f"error: {type(e).__name__}: {e}")
    a.out.write_text(buf.getvalue().strip() + "\n\n（終わり）\n", encoding="utf-8")


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    main()
