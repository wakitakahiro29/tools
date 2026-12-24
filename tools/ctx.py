"""複数の file を bundle して clipboard に入れる。使い方: python ctx.py list.txt

list.txt には、1行に1つ path を書く。path は project の root（utility/ の1つ上）から。
VS Code の「Copy Relative Path」を、そのまま paste できる。
Word・Excel・PowerPoint・PDF・notebook も、そのまま書ける（readers.py が Markdown にする）。
Confluence の page は、URL をそのまま書く。
「db: mkt:price.daily」と書くと、その DB の table の説明と note が入る。
同じ content は utility/local/context.md にも残る。
長いときは split して、全部を clipboard history（Win+V）に入れる。

Cline から使うとき（clipboard には触らず、content を file に書く）:
    python utility/tools/ctx.py --read --out utility/local/out/ctx-1.md var/ctx.txt
"""
import argparse, contextlib, io, os, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
from clip import send
from readers import load

home = Path(__file__).resolve().parent.parent   # utility/
root = home.parent                               # project の root


def bundle(listfile):
    out = []
    for p in load(listfile).split("\n"):
        p = p.strip().strip('"').replace("\\", "/")  # Windows の path も読めるようにする
        if p.lower().startswith("db:"):
            from dbmap import for_context
            out.append(f'<table name="{p[3:].strip()}">\n{for_context(p[3:].strip())}\n</table>')
        elif p.lower().startswith(("http://", "https://")):
            from confluence import ConfluenceError, connect
            try:
                out.append(f'<page url="{p}">\n{connect().page(p)}\n</page>')
            except ConfluenceError as e:
                sys.exit(f"{p} を読めません: {e}")
        elif p:
            out.append(f'<file path="{p}">\n{load(root / p)}\n</file>')
    return "\n\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("list")
    ap.add_argument("--read", action="store_true", help="clipboard に入れず、--out の file に書く")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    if a.read != bool(a.out):
        ap.error("--read と --out は一緒に使ってください")
    if not a.read:
        text = bundle(a.list)
        local = home / "local"
        local.mkdir(exist_ok=True)
        (local / "context.md").write_text(text, encoding="utf-8")
        return send(text)
    os.environ["UTILITY_NOASK"] = "1"
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("（run 中）\n", encoding="utf-8")
    buf = io.StringIO()                        # 読めない file の知らせも、同じ file に書く
    with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(buf):
        try:
            text = bundle(a.list)
        except SystemExit as e:
            text = str(e.code)
        except Exception as e:
            text = f"error: {type(e).__name__}: {e}"
    a.out.write_text("\n\n".join(t for t in (buf.getvalue().strip(), text, "（終わり）") if t) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    main()
