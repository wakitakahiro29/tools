"""md の中の mermaid を png の画像に変えた md を作る。それを Word にすれば、図が画像で入る。

使い方: python utility/tools/mermaid_to_png.py report.md   →   同じ folder に report_word.md ができる
元の md は変えない。png は utility/local/mermaid/ に入る。
"""
import os, sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
from mermaid import replace


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    md = Path(sys.argv[1]).resolve()
    if md.stem.endswith("_word"):
        sys.exit("これは作られたほうの md です。元の md で run してください")

    def link(png):
        try:
            path = os.path.relpath(png, md.parent)
        except ValueError:                     # Windows で、drive が違うとき
            path = str(png)
        return quote(path.replace("\\", "/"), safe="/:")

    text, n = replace(md.read_text(encoding="utf-8-sig"), link)
    out = md.with_name(md.stem + "_word.md")
    out.write_text(text, encoding="utf-8")
    print(f"{out.name}（図 {n} 個）")


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    main()
