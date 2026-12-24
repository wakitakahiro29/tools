"""Markdown -> Word。mermaid は画像になる。

使い方: python utility/tools/md_to_docx.py report.md [-t template の名前] [-o out.docx]
        同じ folder に report.docx ができる

template は templates/ の中の .docx（pandoc 用）を使う。1つならそれを、2つ以上なら番号で選ぶ。
templates/ は、次の順に探して、最初に見つかったものを使う（tool と同じ階層、その上、project の root 側）:
    utility/tools/templates  utility/templates  utility/local/templates  tools/templates  templates
"""
import argparse, json, re, shutil, sys, tempfile, unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lib"))
from md_common import FORMAT, br, draw_mermaid, find_pandoc, fix_markdown, run, walk

ROOT = HERE.parent.parent
PAGE = 40            # 1行に入る全角の文字数のめやす。表の列の幅を決めるのに使う
PLACES = [HERE / "templates", HERE.parent / "templates", HERE.parent / "local" / "templates",
          ROOT / "tools" / "templates", ROOT / "templates"]


def find_template(name):
    for folder in PLACES:
        found = sorted(p for p in folder.glob("*.docx") if not p.name.startswith("~$"))
        if found:
            break
    else:
        sys.exit("Word の template が見つかりません。探した場所:\n" + "\n".join(f"  {p}" for p in PLACES))
    if name:
        hit = [p for p in found if name.lower() in p.name.lower()]
        exact = [p for p in hit if name.lower() in (p.name.lower(), p.stem.lower())]
        if len(exact or hit) != 1:
            sys.exit(f"「{name}」で template を1つに決められません。あるのは: {', '.join(p.name for p in found)}")
        return (exact or hit)[0]
    if len(found) == 1:
        return found[0]
    print(f"template（{folder}）:")
    for n, p in enumerate(found, 1):
        print(f"  {n}: {p.name}")
    try:
        choice = input("番号（Enter だけ = 1）: ").strip() or "1"
    except EOFError:
        sys.exit("template が2つ以上あります。-t で名前を書いてください")
    if not choice.isdigit() or not 1 <= int(choice) <= len(found):
        sys.exit("その番号はありません")
    return found[int(choice) - 1]


def fit_table(node):
    """列の幅を、中身の長さに合わせて決める"""
    if node["t"] != "Table":
        return
    _, _, specs, head, bodies, foot = node["c"]
    rows = head[1] + [r for b in bodies for r in b[2] + b[3]] + foot[1]
    nat, low = [2.0] * len(specs), [2.0] * len(specs)      # 折り返さない幅と、最低限の幅（全角の文字数）
    for row in rows:
        if any(c[3] > 1 for c in row[1]) or len(row[1]) != len(specs):
            return                                         # 結合のある表は触らない
        for j, cell in enumerate(row[1]):
            text = []
            walk(cell[4], lambda n: text.append({"Space": " ", "SoftBreak": " ", "LineBreak": "\n"}.get(n["t"])
                                                or (n["c"] if n["t"] == "Str" else n["c"][1] if n["t"] in ("Code", "Math") else "")))
            text = "".join(text)
            nat[j] = max([nat[j]] + [em(l) for l in text.split("\n")])
            low[j] = max([low[j]] + [min(em(w), 12) for w in re.findall(r"[!-~]+", text)])
    nat, low = [n + 1.5 for n in nat], [n + 1.5 for n in low]   # cell の内側の余白
    if sum(nat) <= PAGE:
        width = [n / PAGE for n in nat]
    elif sum(low) >= PAGE:
        width = [n / sum(low) for n in low]
    else:
        k = (PAGE - sum(low)) / (sum(nat) - sum(low))
        width = [(b + (a - b) * k) / PAGE for a, b in zip(nat, low)]
    for spec, w in zip(specs, width):
        spec[1] = {"t": "ColWidth", "c": round(w, 4)}


def em(s):
    return sum(1.0 if unicodedata.east_asian_width(c) in "WF" else 0.55 for c in s)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("md", type=Path)
    ap.add_argument("-t", "--template", help="template の名前（一部でもよい）")
    ap.add_argument("-o", "--output", type=Path)
    a = ap.parse_args()
    out = a.output or a.md.with_suffix(".docx")
    template = find_template(a.template)
    pandoc = find_pandoc()

    text = fix_markdown(draw_mermaid(a.md.read_text(encoding="utf-8-sig")))
    doc = json.loads(run([pandoc, "-f", FORMAT, "-t", "json"], input=text.encode("utf-8")))
    walk(doc["blocks"], br)
    walk(doc["blocks"], fit_table)
    with tempfile.TemporaryDirectory() as tmp:
        made = Path(tmp) / "out.docx"
        run([pandoc, "-f", "json", "-t", "docx", "--reference-doc", str(template),
             "--resource-path", str(a.md.resolve().parent), "-o", str(made)], input=json.dumps(doc).encode("utf-8"))
        try:
            shutil.copyfile(made, out)
        except PermissionError:
            sys.exit(f"{out.name} が Word で開かれています。閉じてからもう一度 run してください")
    print(f"{out}（template: {template.name}）")


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    sys.stderr.reconfigure(errors="replace")
    main()
