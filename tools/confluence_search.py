"""Confluence の page を探して読む（読むだけ）。

探す: python utility/tools/confluence_search.py --out utility/local/out/cf-1.md VaR 保有期間
      全部の word が入っている page を、合う順に出す。--space KEY で場所を絞れる
読む: python utility/tools/confluence_search.py --out utility/local/out/cf-2.md --page 123456 789012
      page の id か URL。何個でも書ける

--out がなければ画面に出す。--out の file は、最後の行が「（終わり）」なら完了。
"""
import argparse, os, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
from confluence import ConfluenceError, connect


def work(a):
    cf = connect()
    if a.page:
        parts = []
        for ref in a.words:
            try:
                parts.append(cf.page(ref))
            except ConfluenceError as e:
                parts.append(f"# {ref}\n\n読めません: {e}")
        return "\n\n---\n\n".join(parts)
    hits = cf.search(a.words, a.space)
    if not hits:
        return "見つかりません。word を減らすか、別の言い方（英語、略語）で探してください"
    return "\n".join(f"- [{h['id']}] {h['title']}（{h['space']}、更新 {h['date']}）\n  {h['excerpt']}\n  {h['url']}" for h in hits)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("words", nargs="+", help="探す word。--page のときは page の id か URL")
    ap.add_argument("--page", action="store_true", help="page を読む")
    ap.add_argument("--space", help="この space（key）だけを探す")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    if a.out:
        os.environ["UTILITY_NOASK"] = "1"
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text("（run 中）\n", encoding="utf-8")
    try:
        text = work(a)
    except ConfluenceError as e:
        text = str(e)
    except SystemExit as e:
        text = str(e.code)
    except Exception as e:
        text = f"error: {type(e).__name__}: {e}"
    if a.out:
        a.out.write_text(text + "\n\n（終わり）\n", encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    main()
