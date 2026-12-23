"""いろいろな file を Markdown の text にする。ctx.py から使う。

単独でも使える: python utility/lib/readers.py spec.docx  ->  画面に Markdown を出す
"""
import datetime, re, shutil, subprocess, sys
from pathlib import Path

MAX_ROWS = 200  # Excel の1 sheet から読む行数


def table(rows):
    """行の list を Markdown の表にする"""
    rows = [["" if c is None else re.sub(r"\s*\n\s*", "<br>", str(c).strip()).replace("|", "\\|") for c in r] for r in rows]
    n = max(map(len, rows))
    rows = [r + [""] * (n - len(r)) for r in rows]
    lines = ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join([lines[0], "|" + "---|" * n] + lines[1:])


def read_text(path):
    data = path.read_bytes()
    if b"\0" in data:
        raise ValueError("この形式には対応していません")
    try:
        return data.decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeDecodeError:                 # Excel などが出す Shift_JIS の csv
        return data.decode("cp932").replace("\r\n", "\n")


def read_ipynb(path):
    import jupytext
    return jupytext.writes(jupytext.read(path), fmt="py:percent")


def read_docx(path):
    exe = shutil.which("pandoc")
    if not exe:
        import pypandoc
        exe = pypandoc.get_pandoc_path()
    r = subprocess.run([exe, str(path), "-f", "docx", "-t", "gfm+tex_math_dollars", "--wrap=none"], capture_output=True)
    if r.returncode:
        raise ValueError(r.stderr.decode("utf-8", "replace").strip())
    text = r.stdout.decode("utf-8").replace("\r\n", "\n")
    text = re.sub(r"<img\b[^>]*>|!\[[^\]]*\]\([^)]*\)", "[画像]", text)
    return text.strip()


def read_xlsx(path):
    import openpyxl
    values = openpyxl.load_workbook(path, data_only=True)
    formulas = openpyxl.load_workbook(path)

    def show(v, f):
        if v is None:
            return f                           # 計算結果が保存されていなければ数式を出す
        if isinstance(v, datetime.datetime):
            return v.strftime("%Y-%m-%d" if v.time() == datetime.time() else "%Y-%m-%d %H:%M")
        return f"{v:.10g}" if isinstance(v, float) else v

    out = []
    for ws in values.worksheets:
        wf = formulas[ws.title]
        rows = [[show(a.value, b.value) for a, b in zip(ra, rb)] for ra, rb in zip(ws.iter_rows(), wf.iter_rows())]
        rows = [r for r in rows if any(c not in (None, "") for c in r)]
        if not rows:
            continue
        keep = [j for j in range(max(map(len, rows))) if any(r[j] not in (None, "") for r in rows)]
        rows = [[r[j] for j in keep] for r in rows]
        hidden = "（非表示）" if ws.sheet_state != "visible" else ""
        s = f"## sheet: {ws.title}{hidden}\n\n" + table(rows[:MAX_ROWS])
        if len(rows) > MAX_ROWS:
            s += f"\n\n（全 {len(rows)} 行のうち、最初の {MAX_ROWS} 行だけ）"
            print(f"注意: {path.name} の {ws.title} は長いので、最初の {MAX_ROWS} 行だけ入れました", file=sys.stderr)
        out.append(s)
    return "\n\n".join(out)


M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
NARY = {"∑": "\\sum", "∏": "\\prod", "∫": "\\int", "": "\\int"}


def tex(e):
    """PowerPoint の数式（OMML）を LaTeX にする"""
    tag = e.tag.replace(M, "") if isinstance(e.tag, str) else ""
    part = lambda name: tex(e.find(M + name)) if e.find(M + name) is not None else ""
    prop = lambda name: next((x.get(M + "val", "") for x in e.iter(M + name)), None)
    if tag == "t":
        return e.text or ""
    if tag == "f":
        return f"\\frac{{{part('num')}}}{{{part('den')}}}"
    if tag in ("sSub", "sSup", "sSubSup"):
        return "{" + part("e") + "}" + (f"_{{{part('sub')}}}" if "Sub" in tag else "") + \
            (f"^{{{part('sup')}}}" if tag != "sSub" else "")
    if tag == "rad":
        return (f"\\sqrt[{part('deg')}]" if part("deg") else "\\sqrt") + f"{{{part('e')}}}"
    if tag == "nary":
        chr_ = e.find(f"{M}naryPr/{M}chr")
        op = chr_.get(M + "val", "") if chr_ is not None else ""
        return NARY.get(op, op) + f"_{{{part('sub')}}}^{{{part('sup')}}} " + part("e")
    if tag == "d":
        pr = e.find(M + "dPr")
        ends = [pr.find(M + n) if pr is not None else None for n in ("begChr", "endChr")]
        left, right = (x.get(M + "val", "") if x is not None else c for x, c in zip(ends, "()"))
        return left + ", ".join(tex(x) for x in e.findall(M + "e")) + right
    if tag == "acc":
        c = prop("chr") or "\u0302"            # 指定なしは hat
        name = {"\u0302": "hat", "^": "hat", "\u0303": "tilde", "~": "tilde", "\u0304": "bar", "\u0305": "bar",
                "\u00af": "bar", "\u203e": "bar", "\u0307": "dot", "\u02d9": "dot", "\u0308": "ddot", "\u00a8": "ddot",
                "\u20d7": "vec", "\u2192": "vec"}.get(c)
        return f"\\{name}{{{part('e')}}}" if name else f"\\overset{{{c}}}{{{part('e')}}}"
    if tag == "bar":
        return f"\\bar{{{part('e')}}}"
    return "".join(map(tex, e))


def read_pptx(path):
    from pptx import Presentation
    from pptx.oxml.ns import qn
    mc = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"

    def ptext(p):
        return "".join("\n" if e.tag == qn("a:br") else f"${tex(e)}$" if e.tag == M + "oMath" else e.text or ""
                       for e in p.iter(qn("a:t"), qn("a:br"), M + "oMath"))

    def shapes(node):                          # group と、数式を包む AlternateContent の中も見る
        for e in node:
            if e.tag in (qn("p:grpSp"), mc + "AlternateContent", mc + "Choice"):
                yield from shapes(e)
            elif e.tag in (qn("p:sp"), qn("p:graphicFrame"), qn("p:pic")):
                yield e

    out = []
    for n, slide in enumerate(Presentation(path).slides, 1):
        title, body = "", []
        for e in shapes(slide.shapes._spTree):
            ph = e.find(f"{qn('p:nvSpPr')}/{qn('p:nvPr')}/{qn('p:ph')}")
            kind = ph.get("type") if ph is not None else None
            tbl = next(e.iter(qn("a:tbl")), None)
            if tbl is not None:
                body.append(table([["\n".join(map(ptext, c.iter(qn("a:p")))) for c in r.iter(qn("a:tc"))]
                                   for r in tbl.iter(qn("a:tr"))]))
            elif e.tag == qn("p:pic"):
                body.append("[画像]")
            elif e.tag == qn("p:graphicFrame"):
                body.append("[グラフか図]")
            elif kind in ("title", "ctrTitle"):
                title = " ".join(map(ptext, e.iter(qn("a:p")))).strip()
            elif kind not in ("sldNum", "dt", "ftr"):
                lines = []
                for p in e.iter(qn("a:p")):
                    pr = p.find(qn("a:pPr"))
                    lvl = int(pr.get("lvl", 0)) if pr is not None else 0
                    if ptext(p).strip():
                        lines.append("  " * lvl + "- " + ptext(p).strip())
                if lines:
                    body.append("\n".join(lines))
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            note = slide.notes_slide.notes_text_frame.text.strip()
            if note:
                body.append("notes: " + note)
        out.append("\n\n".join([f"## slide {n}: {title}".rstrip(": ")] + body))
    return "\n\n".join(out)


def read_pdf(path):
    import pdfplumber
    out, empty = [], []
    with pdfplumber.open(path) as pdf:
        for n, page in enumerate(pdf.pages, 1):
            found = [(t.bbox, t.extract()) for t in page.find_tables()]
            found = [(b, r) for b, r in found if len(r) > 1 and max(map(len, r)) > 1]

            def outside(o):                    # 表の中の文字は、表のほうで出す
                if "x0" not in o or "top" not in o:
                    return True
                x, y = (o["x0"] + o["x1"]) / 2, (o["top"] + o["bottom"]) / 2
                return not any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for b, _ in found)

            text = (page.filter(outside).extract_text() or "").strip()
            parts = [p for p in [text] + [table(r) for _, r in found] if p]
            if not parts:
                empty.append(n)
                parts = ["[文字を読めないページ]"]
            out.append("\n\n".join([f"## page {n}"] + parts))
    if empty:
        print(f"注意: {path.name} の page {', '.join(map(str, empty))} は文字を読めません（scan した画像かもしれません）", file=sys.stderr)
    return "\n\n".join(out)


READERS = {".ipynb": read_ipynb, ".docx": read_docx, ".xlsx": read_xlsx, ".xlsm": read_xlsx,
           ".pptx": read_pptx, ".pdf": read_pdf}
OLD = {".doc": "docx", ".xls": "xlsx", ".ppt": "pptx"}


def load(path):
    path = Path(path)
    ext = path.suffix.lower()
    try:
        if ext in OLD:
            raise ValueError(f"古い形式です。{OLD[ext]} で保存しなおしてください")
        return READERS.get(ext, read_text)(path)
    except ImportError as e:
        sys.exit(f"{path} を読むには、次を run してください: python -m pip install {e.name}")
    except FileNotFoundError:
        sys.exit(f"file がありません: {path}")
    except PermissionError:
        sys.exit(f"file を開けません（folder か、ほかの app が使用中です）: {path}")
    except Exception as e:                     # 暗号化された Office file などもここに来る
        sys.exit(f"読めません: {path}\n理由: {e or type(e).__name__}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(load(sys.argv[1]))
