"""Markdown -> PowerPoint。使い方: python md_to_pptx.py slides.md [-t template.pptx] [-o out.pptx]

pandoc  : 見出し・文章・箇条書き・数式・code・notes・template を担当
この file: 表と画像の配置、文字の縮小、あふれた分の「続き」slide を担当
"""
import argparse, copy, io, json, re, shutil, subprocess, sys, tempfile, unicodedata
from pathlib import Path
from urllib.parse import quote, unquote

from lxml import etree
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_THEME_COLOR
from pptx.enum.text import MSO_ANCHOR
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsdecls, qn
from pptx.util import Emu, Inches, Pt

# ---- 見た目の設定 ----------------------------------------------------------
# 次の5つは template がないときだけ使う
FONT = "Meiryo"           # 日本語
FONT_LATIN = "Segoe UI"   # 英数字
MONO = "Consolas"
TITLE_PT = 28
BODY_PT = [20, 18, 16]    # 本文 level 1, 2, 3 の大きさ
COLORS = dict(dk1="22262E", lt1="FFFFFF", dk2="1B2B4B", lt2="EEF2F7",   # 文字, 背景, 紺, 薄い青
              accent1="2B6CB0", accent2="D9822B", accent3="3B8E7E",
              accent4="8A5AA6", accent5="B5483A", accent6="7A869A", hlink="2B6CB0", folHlink="8A5AA6")

TABLE_RATIO = 0.8         # 表の文字の大きさ = 本文 × これ（入らなければ TABLE_MIN まで縮める）
TABLE_MAX = 18
TABLE_MIN = 10
CAPTION_PT = 12
MIN_SCALE = 0.7           # 本文をどこまで縮めるか。これで入らなければ次の slide へ
IMAGE_MIN = 0.4           # 画像に最低限あげる高さ（本文の領域に対する割合）
GAP = Pt(10)
INSET = Pt(7.2)            # 文章の box の内側の余白
# ---------------------------------------------------------------------------

FORMAT = "markdown+lists_without_preceding_blankline+east_asian_line_breaks+autolink_bare_uris"
TOKEN = re.compile(r"⟦(OBJ|CELL)(\d+)⟧")
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
A14 = "{http://schemas.microsoft.com/office/drawing/2010/main}"
TALL = ("Meiryo", "メイリオ")  # 行の高さが大きい font（1.5 倍）
LAYOUT_JA = {  # 日本語版 PowerPoint の layout 名 -> pandoc が探す名前
    "タイトルスライド": "Title Slide", "タイトルとコンテンツ": "Title and Content",
    "セクション見出し": "Section Header", "2つのコンテンツ": "Two Content", "比較": "Comparison",
    "タイトル付きのコンテンツ": "Content with Caption", "白紙": "Blank",
}


def warn(msg):
    print("注意:", msg, file=sys.stderr)


def find_pandoc():
    exe = shutil.which("pandoc")
    if exe:
        return exe
    try:
        import pypandoc
        return pypandoc.get_pandoc_path()
    except (ImportError, OSError):
        sys.exit("pandoc が見つかりません。python -m pip install pypandoc_binary で入ります。")


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, **kw)
    if r.returncode:
        sys.exit("pandoc error:\n" + r.stderr.decode("utf-8", "replace"))
    if r.stderr:
        warn(r.stderr.decode("utf-8", "replace").strip())
    return r.stdout


# ===== 1. Markdown の前処理 =================================================
def draw_mermaid(text):
    """mermaid を画像に変える。描けない図は code のまま残る"""
    if "mermaid" not in text:
        return text
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
    from mermaid import replace
    return replace(text, lambda png: quote(png.as_posix(), safe="/:"), warn)[0]


def fix_markdown(text):
    """表の前の空行忘れと、画像 path の \\ を直す（code block の中は触らない）"""
    out, fence = [], None
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"\s*(```+|~~~+)", line)
        if m:
            if fence is None:
                fence = m[1]
            elif m[1].startswith(fence):
                fence = None
        elif fence is None:
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            is_head = "|" in line and re.fullmatch(r"\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*", nxt) and "|" in nxt
            if is_head and out and out[-1].strip():
                out.append("")
            line = re.sub(r"(!\[[^\]]*\]\()([^)]*)", lambda k: k[1] + k[2].replace("\\", "/"), line)
        out.append(line)
    return "\n".join(out) + "\n"


# ===== 2. pandoc の AST から表と画像を抜き、目印を残す ======================
class Extractor:
    def __init__(self):
        self.objs, self.cells = [], []

    def cell(self, inlines):
        self.cells.append(inlines)
        return len(self.cells) - 1

    def add(self, obj):
        self.objs.append(obj)
        return {"t": "Para", "c": [{"t": "Str", "c": f"⟦OBJ{len(self.objs) - 1}⟧"}]}

    def image(self, node, caption=None):
        attr, alt, (src, _t) = node["c"]
        width = dict(attr[2]).get("width", "")
        width = float(width[:-1]) / 100 if re.fullmatch(r"[\d.]+%", width) else None
        caption = caption or alt             # ![ここ](x.png) を caption にする
        return self.add(dict(kind="image", src=unquote(src), width=width,
                             caption=self.cell(caption) if caption else None))

    def table(self, node):
        _, cap, specs, head, bodies, foot = node["c"]
        rows = list(head[1])
        n_head = len(rows)
        for b in bodies:
            rows += b[2] + b[3]
        rows += foot[1]
        grid = [[self.cell(flatten(c[4])) for c in r[1]] for r in rows]
        if n_head and not any(flatten(c[4]) for r in head[1] for c in r[1]):
            grid, n_head = grid[n_head:], 0
        if any(c[2] > 1 or c[3] > 1 for r in rows for c in r[1]):
            warn("結合された cell は、結合なしで出力します")
        caption = flatten(cap[1])
        return self.add(dict(kind="table", rows=grid, head=n_head, ncol=len(specs),
                             align=[s[0]["t"] for s in specs],
                             caption=self.cell(caption) if caption else None))

    def pull(self, node, found):
        """list などの奥にある表と画像を取り出す"""
        if isinstance(node, list):
            keep = []
            for x in node:
                t = x.get("t") if isinstance(x, dict) else None
                if t == "Image":
                    found.append(self.image(x))
                elif t == "Table":
                    found.append(self.table(x))
                elif t == "Figure":
                    found += self.figure(x)
                else:
                    keep.append(self.pull(x, found))
            return keep
        if isinstance(node, dict) and "c" in node:
            node["c"] = self.pull(node["c"], found)
        return node

    def figure(self, node):
        images = []
        walk(node["c"][2], lambda n: images.append(n) if n["t"] == "Image" else None)
        cap = flatten(node["c"][1][1])
        return [self.image(im, cap if i == len(images) - 1 else None) for i, im in enumerate(images)]

    def blocks(self, blocks):
        out = []
        for b in blocks:
            t = b["t"]
            if t == "Table":
                out.append(self.table(b))
            elif t == "Figure":
                out += self.figure(b)
            elif t == "Div":
                if "notes" not in b["c"][0][1]:
                    b["c"][1] = self.blocks(b["c"][1])
                out.append(b)
            elif t in ("Para", "Plain"):       # 文中の画像: 前の文 / 画像 / 後の文 に分ける
                buf = []
                for x in b["c"] + [None]:
                    if x is None or x["t"] == "Image":
                        buf = strip(buf)
                        if buf:
                            out.append({"t": t, "c": buf})
                        buf = []
                        if x:
                            out.append(self.image(x))
                    else:
                        buf.append(x)
            elif t == "Header":
                out.append(b)
            else:
                found = []
                out.append(self.pull(b, found))
                out += found
        return out


def walk(node, f):
    if isinstance(node, list):
        for x in node:
            walk(x, f)
    elif isinstance(node, dict):
        if "t" in node:
            f(node)
        walk(node.get("c"), f)


def strip(inl):
    blank = ("Space", "SoftBreak", "LineBreak")
    while inl and inl[0]["t"] in blank:
        inl = inl[1:]
    while inl and inl[-1]["t"] in blank:
        inl = inl[:-1]
    return inl


def flatten(blocks):
    """cell の中身を1つの段落にする"""
    out = []
    for b in blocks:
        if b["t"] in ("Para", "Plain"):
            part = [y for x in b["c"] for y in (x["c"][1] if x["t"] == "Image" else [x])]
        elif b["t"] in ("BulletList", "OrderedList"):
            part = []
            for item in b["c"] if b["t"] == "BulletList" else b["c"][1]:
                part += ([{"t": "LineBreak"}] if part else []) + [{"t": "Str", "c": "・"}] + flatten(item)
        else:
            part = []
            walk(b, lambda n: part.append(n) if n["t"] in ("Str", "Space", "Code", "Math") else None)
        if part:
            out += ([{"t": "LineBreak"}] if out else []) + part
    return out


def br(node):
    """<br> を改行にする"""
    if node["t"] == "RawInline" and re.fullmatch(r"<br\s*/?>", node["c"][1].strip(), re.I):
        node["t"] = "LineBreak"
        del node["c"]


def fix_headers(doc):
    """# は章、## は slide。## がなければ # が slide"""
    bl = doc["blocks"]
    lv = [b["c"][0] for b in bl if b["t"] == "Header"]
    if 2 not in lv:
        return 1
    if lv.count(1) == 1 and bl[0]["t"] == "Header" and bl[0]["c"][0] == 1 and "title" not in doc["meta"]:
        doc["meta"]["title"] = {"t": "MetaInlines", "c": bl.pop(0)["c"][2]}
        if bl[0]["t"] != "Header":          # title の直後の文章は、同じ title の slide にする
            bl.insert(0, {"t": "Header", "c": [2, ["", [], []], copy.deepcopy(doc["meta"]["title"]["c"])]})
    for b, nxt in zip(bl, bl[1:]):          # 章のすぐ下に文章があれば、普通の slide にする
        if b["t"] == "Header" and b["c"][0] == 1 and nxt["t"] != "Header":
            b["c"][0] = 2
    return 2


# ===== 3. template の準備 ===================================================
def set_fill(parent, color):
    for tag in ("a:solidFill", "a:gradFill", "a:noFill"):
        for e in parent.findall(qn(tag)):
            parent.remove(e)
    clr = f'<a:schemeClr val="{color}"/>' if color != "gray" else \
        '<a:schemeClr val="tx1"><a:lumMod val="65000"/><a:lumOff val="35000"/></a:schemeClr>'
    parent.insert(0, parse_xml(f'<a:solidFill {nsdecls("a")}>{clr}</a:solidFill>'))


def default_design(prs):
    """pandoc の標準 template を、16:9 の落ち着いた design に作り替える"""
    master = prs.slide_master
    k = 12192000 / prs.slide_width
    prs.slide_width, prs.slide_height = 12192000, 6858000
    for owner in (master, *prs.slide_layouts):
        for x in owner.placeholders:
            if x._element.spPr.xfrm is not None:
                x.left, x.top, x.width, x.height = (int(v * k) for v in (x.left, x.top, x.width, x.height))

    # 色と font
    part = master.part.part_related_by(RT.THEME)
    theme = etree.fromstring(part.blob)
    scheme = theme.find(f".//{qn('a:clrScheme')}")
    for name, rgb in COLORS.items():
        e = scheme.find(qn("a:" + name))
        for c in list(e):
            e.remove(c)
        etree.SubElement(e, qn("a:srgbClr"), val=rgb)
    for tag in ("a:majorFont", "a:minorFont"):
        fnt = theme.find(f".//{qn(tag)}")
        fnt.find(qn("a:latin")).set("typeface", FONT_LATIN)
        fnt.find(qn("a:ea")).set("typeface", FONT)
        for e in fnt.findall(qn("a:font")):
            if e.get("script") == "Jpan":
                e.set("typeface", FONT)
    part._blob = etree.tostring(theme, xml_declaration=True, encoding="UTF-8", standalone=True)

    # 文字の style
    styles = master._element.find(qn("p:txStyles"))
    t = styles.find(f"{qn('p:titleStyle')}/{qn('a:lvl1pPr')}")
    t.set("algn", "l")
    d = t.find(qn("a:defRPr"))
    d.set("sz", str(TITLE_PT * 100))
    d.set("b", "1")
    set_fill(d, "tx2")
    for i in range(9):
        pr = styles.find(f"{qn('p:bodyStyle')}/{qn(f'a:lvl{i + 1}pPr')}")
        if pr is None:
            continue
        pt = BODY_PT[min(i, len(BODY_PT) - 1)]
        pr.set("marL", str(Pt(18 * (i + 1))))
        pr.set("indent", str(-Pt(18)))
        for e in list(pr):
            if e.tag in (qn("a:lnSpc"), qn("a:spcBef"), qn("a:spcAft"), qn("a:buClr"), qn("a:buChar"), qn("a:buFont")):
                pr.remove(e)
        head = parse_xml(f'''<a:x {nsdecls("a")}><a:lnSpc><a:spcPct val="{90000 if FONT in TALL else 110000}"/></a:lnSpc>
            <a:spcBef><a:spcPts val="{600 if i == 0 else 300}"/></a:spcBef>
            <a:buClr><a:schemeClr val="accent1"/></a:buClr><a:buFont typeface="Arial"/>
            <a:buChar char="{"•" if i % 2 == 0 else "–"}"/></a:x>''')
        for n, e in enumerate(list(head)):
            pr.insert(n, e)
        pr.find(qn("a:defRPr")).set("sz", str(pt * 100))

    def move(owner, idx, x, y, w, h, anchor=None, **font):
        for s in owner.placeholders:
            ty = s.placeholder_format.type
            same = s.placeholder_format.idx == idx if owner is not master else str(ty).startswith(("TITLE", "BODY")[idx])
            if not same:
                continue
            s.left, s.top, s.width, s.height = Inches(x), Inches(y), Inches(w), Inches(h)
            body = s._element.txBody
            if anchor:
                body.find(qn("a:bodyPr")).set("anchor", anchor)
            if font:
                lst = body.find(qn("a:lstStyle"))
                new = parse_xml(f'''<a:lstStyle {nsdecls("a")}><a:lvl1pPr marL="0" indent="0" algn="l"><a:buNone/>
                    <a:defRPr sz="{font["pt"] * 100}" b="{font.get("bold", 0)}" cap="none"><a:solidFill>
                    <a:schemeClr val="{font["color"]}"/></a:solidFill></a:defRPr></a:lvl1pPr></a:lstStyle>''')
                body.replace(lst, new)

    def background(owner, color):
        c = owner._element.cSld
        for e in c.findall(qn("p:bg")):
            c.remove(e)
        c.insert(0, parse_xml(f'''<p:bg {nsdecls("p", "a")}><p:bgPr><a:solidFill><a:schemeClr val="{color}"/>
            </a:solidFill><a:effectLst/></p:bgPr></p:bg>'''))

    # 配置
    title, body = (0.6, 0.4, 12.13, 0.9), (0.6, 1.5, 12.13, 5.25)
    move(master, 0, *title, "ctr")
    move(master, 1, *body)
    for lay in prs.slide_layouts:
        if lay.name == "Title Slide":
            background(lay, "tx2")
            move(lay, 0, 0.9, 1.7, 11.5, 2.1, "b", pt=40, bold=1, color="bg1")
            move(lay, 1, 0.9, 4.0, 11.5, 1.5, "t", pt=20, color="bg2")
            continue
        if lay.name == "Section Header":
            background(lay, "bg2")
            move(lay, 0, 0.9, 2.6, 11.5, 1.6, "ctr", pt=36, bold=1, color="tx2")
            move(lay, 1, 0.9, 4.3, 11.5, 1.2, "t", pt=20, color="tx1")
        elif lay.name in ("Title and Content", "Two Content", "Comparison", "Title Only"):
            move(lay, 0, *title)
            if lay.name == "Title and Content":
                move(lay, 1, *body)
            if lay.name == "Two Content":
                move(lay, 1, 0.6, 1.5, 5.87, 5.25)
                move(lay, 2, 6.87, 1.5, 5.87, 5.25)
                for s in lay.placeholders:      # 列だけ文字が大きくなるのを防ぐ
                    if s.placeholder_format.idx in (1, 2):
                        body_ = s._element.txBody
                        body_.replace(body_.find(qn("a:lstStyle")), etree.Element(qn("a:lstStyle")))
        # slide 番号（placeholder ではなく layout に直接書くので、全 slide に出る）
        lay.shapes._spTree.append(parse_xml(f'''<p:sp {nsdecls("p", "a")}><p:nvSpPr><p:cNvPr id="90" name="Page"/>
            <p:cNvSpPr txBox="1"/><p:nvPr userDrawn="1"/></p:nvSpPr><p:spPr><a:xfrm><a:off x="{Inches(11.73)}" y="{Inches(6.95)}"/>
            <a:ext cx="{Inches(1)}" cy="{Inches(0.3)}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>
            <p:txBody><a:bodyPr anchor="ctr"/><a:lstStyle/><a:p><a:pPr algn="r"/>
            <a:fld id="{{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}}" type="slidenum"><a:rPr lang="ja-JP" sz="1100">
            <a:solidFill><a:schemeClr val="accent6"/></a:solidFill></a:rPr><a:t>‹#›</a:t></a:fld></a:p></p:txBody></p:sp>'''))


def prepare_reference(pandoc, template, path):
    if template:
        prs = Presentation(str(template))
        for lay in prs.slide_layouts:
            key = unicodedata.normalize("NFKC", lay.name).replace(" ", "")
            if key in LAYOUT_JA:
                lay._element.cSld.set("name", LAYOUT_JA[key])
    else:
        prs = Presentation(io.BytesIO(run([pandoc, "--print-default-data-file", "reference.pptx"])))
        default_design(prs)
    prs.part._element.get_or_add_sldIdLst()  # これがない template だと pandoc が slide を登録しない
    prs.save(path)


# ===== 4. 文字の大きさの見積もり ============================================
def width_em(s):
    return sum(1.0 if unicodedata.east_asian_width(c) in "WF" else 0.55 for c in s)


def p_lines(p):
    """段落の文字を、改行ごとに分けて返す"""
    out = [""]
    for e in p.iter():
        if e.tag in (qn("a:t"), M + "t"):
            out[-1] += e.text or ""
        elif e.tag == qn("a:br"):
            out.append("")
    return out


def n_lines(p, pt, width):
    per = max(width / Pt(1) / pt, 1)
    n = sum(max(1, -(-width_em(s) // per)) for s in p_lines(p))
    tall = any(True for _ in p.iter(M + "f", M + "nary"))
    return n + (0.8 if tall else 0)


def lead(prs):
    """template の日本語 font から、1行の高さ（文字の大きさの何倍か）を決める"""
    theme = etree.fromstring(prs.slide_master.part.part_related_by(RT.THEME).blob)
    minor = theme.find(f".//{qn('a:minorFont')}")
    names = {minor.find(qn("a:ea")).get("typeface")}
    if names == {""}:
        names = {e.get("typeface") for e in minor.findall(qn("a:font")) if e.get("script") == "Jpan"}
    return 1.5 if names & set(TALL) else 1.25


class Styles:
    """master と layout から、本文 level ごとの文字の大きさを読む"""
    def __init__(self, prs, shape):
        self.lst = etree.Element(qn("a:lstStyle"))
        body = prs.slide_master._element.find(f"{qn('p:txStyles')}/{qn('p:bodyStyle')}")
        for lvl in body:
            self.lst.append(copy.deepcopy(lvl))
        self.size, self.mar, self.line = [18] * 9, [0] * 9, [1.0] * 9
        self.lead = lead(prs)
        sources = [body]
        try:
            lay = shape._base_placeholder
            sources += [s._element.txBody.find(qn("a:lstStyle")) for s in (lay._base_placeholder, lay) if s is not None]
        except AttributeError:
            pass
        for src in sources:
            for i in range(9):
                pr = src.find(qn(f"a:lvl{i + 1}pPr")) if src is not None else None
                if pr is None:
                    continue
                self.mar[i] = int(pr.get("marL", self.mar[i]))
                ln = pr.find(f"{qn('a:lnSpc')}/{qn('a:spcPct')}")
                if ln is not None:
                    self.line[i] = int(ln.get("val").rstrip("%")) / 100000
                d = pr.find(qn("a:defRPr"))
                if d is not None and d.get("sz"):
                    self.size[i] = int(d.get("sz")) / 100
                    self.lst.find(f"{qn(f'a:lvl{i + 1}pPr')}/{qn('a:defRPr')}").set("sz", d.get("sz"))

    def height(self, p, scale, width):
        pr = p.find(qn("a:pPr"))
        lvl = int(pr.get("lvl", 0)) if pr is not None else 0
        mar = int(pr.get("marL", self.mar[lvl])) if pr is not None else self.mar[lvl]
        pt = self.size[lvl] * scale
        return int(Pt(pt) * (self.lead * self.line[lvl] * n_lines(p, pt, width - mar - Pt(16)) + 0.35))


def unwrap_math(slide):
    """pandoc は数式のある shape を mc:AlternateContent で包む。作業中は外しておく"""
    for alt in list(slide._element.iter(MC + "AlternateContent")):
        kids = list(alt.find(MC + "Choice"))
        parent, i = alt.getparent(), alt.getparent().index(alt)
        parent.remove(alt)
        for k in reversed(kids):
            parent.insert(i, k)


def wrap_math(slide):
    """数式のある shape を包みなおす（PowerPoint が要求する形）"""
    for shp in list(slide.shapes._spTree):
        if next(shp.iter(A14 + "m"), None) is None:
            continue
        alt = etree.Element(MC + "AlternateContent", nsmap={"mc": MC[1:-1]})
        shp.addprevious(alt)
        choice = etree.SubElement(alt, MC + "Choice", nsmap={"a14": A14[1:-1]})
        choice.set("Requires", "a14")
        choice.append(shp)


# ===== 5. slide に置く ======================================================
class Builder:
    def __init__(self, prs, objs, cells, base):
        self.prs, self.objs, self.cells, self.base = prs, objs, cells, base
        self.cache = {}
        self.lead = lead(prs)

    # --- 部品 ---
    def para(self, slide, cell, pt, align=None, color=None, bold=False):
        """pandoc が作った段落（数式や太字を含む）を copy する"""
        src_part, p = self.cells[cell]
        p = copy.deepcopy(p)
        old = p.find(qn("a:pPr"))
        if old is not None:
            p.remove(old)
        pr = etree.Element(qn("a:pPr"), marL="0", indent="0")
        if align:
            pr.set("algn", align)
        if self.lead > 1.3:
            etree.SubElement(etree.SubElement(pr, qn("a:lnSpc")), qn("a:spcPct"), val="90000")
        etree.SubElement(pr, qn("a:buNone"))
        p.insert(0, pr)
        for r in list(p.iter(qn("a:r"), qn("a:br"), qn("a:fld"), M + "r")):
            rpr = r.find(qn("a:rPr"))
            if rpr is None:
                rpr = etree.Element(qn("a:rPr"))
                r.insert(1 if r.tag == M + "r" and r.find(M + "rPr") is not None else 0, rpr)
            rpr.set("sz", str(int(pt * 100)))
            if bold:
                rpr.set("b", "1")
            if color and r.find(f"{qn('a:rPr')}/{qn('a:hlinkClick')}") is None:
                set_fill(rpr, color)
        self.relink(p, src_part, slide.part)
        return p

    @staticmethod
    def relink(p, src, dst):
        if src is dst:
            return
        for h in p.iter(qn("a:hlinkClick")):
            rid = h.get(qn("r:id"))
            if rid and rid in src.rels and src.rels[rid].is_external:
                h.set(qn("r:id"), dst.relate_to(src.rels[rid].target_ref, RT.HYPERLINK, is_external=True))
            else:
                h.getparent().remove(h)

    def textbox(self, slide, box, paras, lst=None, scale=1, anchor=None):
        x, y, w, h = map(int, box)
        tb = slide.shapes.add_textbox(x, y, w, h)
        body = tb.text_frame._txBody
        tb.text_frame.word_wrap = True
        for p in body.findall(qn("a:p")):
            body.remove(p)
        if lst is not None:
            old = body.find(qn("a:lstStyle"))
            if old is not None:
                body.remove(old)
            body.insert(1, copy.deepcopy(lst))
        for p in paras:
            body.append(p)
        set_scale(body, scale)
        return tb

    def picture(self, obj):
        """(画像の data, 幅, 高さ) を返す。読めなければ None"""
        src = obj["src"]
        if src not in self.cache:
            path, res = self.base / src, None
            try:
                im = Image.open(path)
                im.load()
                data = path.read_bytes()
                if im.format not in ("PNG", "JPEG", "GIF", "BMP", "TIFF"):
                    buf = io.BytesIO()
                    im.save(buf, "PNG")
                    data = buf.getvalue()
                res = (data, *im.size)
            except FileNotFoundError:
                warn(f"画像がありません: {src}")
            except Exception:
                warn(f"画像を読めません（SVG・PDF・URL は PNG にしてください）: {src}")
            self.cache[src] = res
        return self.cache[src]

    def caption_h(self, obj, width):
        if obj["caption"] is None:
            return 0
        return int(Pt(CAPTION_PT) * 1.35 * n_lines(self.cells[obj["caption"]][1], CAPTION_PT, width)) + Pt(8)

    # --- 画像 ---
    def image_h(self, row, W):
        """この幅で置いたときの自然な高さ"""
        w = (W - GAP * (len(row) - 1)) / len(row)
        return max(self.fit(o, w, 10 ** 9)[1] + self.caption_h(o, w) for o in row)

    def fit(self, obj, w, h):
        pic = self.picture(obj)
        pw, ph = pic[1:] if pic else (4, 1)
        w = w * min(obj["width"] or 1, 1)
        if pic:
            w = min(w, pw * Pt(1))          # 小さい画像を大きく伸ばしすぎない
        k = min(w / pw, h / ph)
        return int(pw * k), int(ph * k)

    def draw_images(self, slide, row, x, y, W, H, top_align=False):
        w = (W - GAP * (len(row) - 1)) // len(row)
        cap = max(self.caption_h(o, w) for o in row)
        for i, o in enumerate(row):
            x0 = x + i * (w + GAP)
            pw, ph = self.fit(o, w, max(H - cap, Pt(20)))
            top = y + (Pt(6) if top_align else max(H - cap - ph, 0) // 2)
            left = x0 + (w - pw) // 2
            pic = self.picture(o)
            if pic:
                shp = slide.shapes.add_picture(io.BytesIO(pic[0]), left, top, pw, ph)
                shp._element.nvPicPr.cNvPr.set("descr", Path(o["src"]).name)
            else:
                box = slide.shapes.add_textbox(left, top, pw, ph)
                box.text_frame.word_wrap = True
                box.text_frame.text = f"[画像を読めません] {o['src']}"
                box.line.width = Pt(1)
                box.line.color.rgb = RGBColor(200, 0, 0)
            if o["caption"] is not None:
                self.textbox(slide, (x0, top + ph, w, self.caption_h(o, w)),
                             [self.para(slide, o["caption"], CAPTION_PT, "ctr", "gray")])

    # --- 表 ---
    def table_plan(self, obj, pt, W):
        """列の幅と行の高さを、中身の長さから決める"""
        pad = Pt(22)
        nat, low = [0] * obj["ncol"], [0] * obj["ncol"]
        for row in obj["rows"]:
            for j, c in enumerate(row[:obj["ncol"]]):
                lines = p_lines(self.cells[c][1])
                words = [w for s in lines for w in re.findall(r"[!-~]+", s)] + ["ああ"]
                nat[j] = max(nat[j], max(map(width_em, lines)) * 1.1 * Pt(pt) + pad)
                low[j] = max(low[j], max(map(width_em, words)) * 1.1 * Pt(pt) + pad)
        nat = [max(a, b) for a, b in zip(nat, low)]
        if sum(nat) <= W:
            W = min(W, max(sum(nat) * 1.5, W * 0.6))   # 小さい表を横に伸ばしすぎない
            cols = [n * W / sum(nat) for n in nat]
        elif sum(low) >= W:
            cols = [n * W / sum(low) for n in low]
        else:
            k = (W - sum(low)) / (sum(nat) - sum(low))
            cols = [b + (a - b) * k for a, b in zip(nat, low)]
        cols = [int(c) for c in cols]
        rows = [int(Pt(pt) * 1.35 * max([n_lines(self.cells[c][1], pt, cols[j] - pad)
                                        for j, c in enumerate(r[:obj["ncol"]])] or [1]) + Pt(10)) for r in obj["rows"]]
        return cols, rows

    def table_h(self, obj, pt, W):
        return self.caption_h(obj, W) + sum(self.table_plan(obj, pt, W)[1])

    def draw_table(self, slide, obj, pt, x, y, W):
        cap = self.caption_h(obj, W)
        if cap:
            self.textbox(slide, (x, y, W, cap), [self.para(slide, obj["caption"], CAPTION_PT, "l", "gray")])
        cols, rows = self.table_plan(obj, pt, W)
        gf = slide.shapes.add_table(len(rows), len(cols), int(x), int(y + cap), sum(cols), sum(rows))
        tbl = gf.table
        tbl.first_row, tbl.horz_banding = obj["head"] > 0, False
        tbl._tbl.tblPr.find(qn("a:tableStyleId")).text = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"  # style なし
        for j, c in enumerate(cols):
            tbl.columns[j].width = Emu(c)
        for i, h in enumerate(rows):
            tbl.rows[i].height = Emu(h)
        for j in range(len(cols)):
            a = {"AlignLeft": "l", "AlignRight": "r", "AlignCenter": "ctr"}.get(obj["align"][j])
            if a is None:                    # 指定がなければ、数字だけの列は右に揃える
                vals = ["".join(p_lines(self.cells[r[j]][1])).strip() for r in obj["rows"][obj["head"]:] if j < len(r)]
                vals = [v for v in vals if v]
                num = vals and all(re.fullmatch(r"[-+−△▲(]?[¥$]?[\d,.]+\)?\s*(%|bp|bps|円|億円)?|[-–—]", v) for v in vals)
                year = vals and all(re.fullmatch(r"(19|20)\d\d", v) for v in vals)
                a = "r" if num and not year and any(re.search(r"\d", v) for v in vals) else "l"
            for i, r in enumerate(obj["rows"]):
                cell = tbl.cell(i, j)
                cell.margin_left = cell.margin_right = Pt(10)
                cell.margin_top = cell.margin_bottom = Pt(4)
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                if j < len(r):
                    body = cell._tc.get_or_add_txBody()
                    for p in body.findall(qn("a:p")):
                        body.remove(p)
                    body.append(self.para(slide, r[j], pt, a, "tx2" if i < obj["head"] else None, i < obj["head"]))
                self.rule(cell, i, len(rows), obj["head"])

    @staticmethod
    def rule(cell, i, n, head):
        """横線だけの表にする。header の下は太く、行の間は細く"""
        pr = cell._tc.get_or_add_tcPr()
        for tag, edge in (("a:lnT", i), ("a:lnB", i + 1)):
            strong = edge == head and head > 0
            color = '<a:schemeClr val="accent1"/>' if strong else \
                '<a:schemeClr val="bg1"><a:lumMod val="82000"/></a:schemeClr>'
            fill = "<a:noFill/>" if edge == 0 else f"<a:solidFill>{color}</a:solidFill>"
            pr.append(parse_xml(f'<{tag} {nsdecls("a")} w="{Pt(1.5) if strong else Pt(0.75)}">{fill}</{tag}>'))
        if i < head:
            cell.fill.solid()
            cell.fill.fore_color.theme_color = MSO_THEME_COLOR.BACKGROUND_2

    # --- 1つの領域に、書いた順に上から置く ---
    def seg_h(self, seg, scale, W, H):
        kind, v = seg
        if kind == "text":
            return sum(self.st.height(p, scale, W) for p in v) + Pt(8)
        if kind == "table":
            return self.table_h(v, self.table_pt(scale), W - 2 * INSET) + Pt(4)
        return min(self.image_h(v, W), H * IMAGE_MIN)

    def table_pt(self, scale):
        return max(TABLE_MIN, round(min(self.st.size[0] * TABLE_RATIO, TABLE_MAX) * scale * 2) / 2)

    def place(self, slide, box, segs, holder, can_split, src):
        """入った分を置き、入らなかった分を返す"""
        x, y, W, H = map(int, box)
        # 文章1つ + 縦長の画像1つ なら左右に並べる
        if (sorted(k for k, _ in segs) == ["images", "text"] and W > Pt(430)):
            img = next(v for k, v in segs if k == "images")
            pw, ph = self.fit(img[0], W, 10 ** 9)
            if len(img) == 1 and self.picture(img[0]) and pw / ph < 1.5:
                half = (W - 2 * GAP) // 2
                text = next(s for s in segs if s[0] == "text")
                if self.seg_h(text, MIN_SCALE, half, H) <= H:
                    first = segs[0][0] == "text"
                    self.place(slide, (x if first else x + half + 2 * GAP, y, half, H), [text], holder, False, src)
                    self.draw_images(slide, img, x + half + 2 * GAP if first else x, y, half, H - Pt(6), True)
                    return []
        total = lambda ss, s: sum(self.seg_h(g, s, W, H) for g in ss) + GAP * (len(ss) - 1)
        scale, rest = 1.0, []
        while total(segs, scale) > H and scale > MIN_SCALE + 0.01:
            scale -= 0.05
        if total(segs, scale) > H:
            if can_split:
                segs, rest = self.split(segs, scale, W, H, total)
            else:
                warn(f"文字か表が多すぎて、はみ出しているかもしれません: {src}")
        if not segs:
            return rest
        # 残った高さを画像に分ける
        images = [g for g in segs if g[0] == "images"]
        free = H - total(segs, scale)
        extra = {}
        for n, g in enumerate(images):
            want = self.image_h(g[1], W) - self.seg_h(g, scale, W, H)
            extra[id(g)] = max(0, min(want, free / (len(images) - n)))
            free -= extra[id(g)]
        only_text = len(segs) == 1 and segs[0][0] == "text"
        for g in segs:
            h = int(self.seg_h(g, scale, W, H) + extra.get(id(g), 0))
            if g[0] == "text":
                if holder is not None:        # 最初の文章は pandoc の placeholder をそのまま使う
                    body = holder._element.txBody
                    for p in g[1]:
                        body.append(p)
                    set_scale(body, scale)
                    if not only_text or (x, W) != (holder.left, holder.width):
                        holder.left, holder.top, holder.width, holder.height = x, y, W, H if only_text else h
                    holder = None
                else:
                    self.textbox(slide, (x, y, W, h), g[1], self.st.lst, scale)
            elif g[0] == "table":
                self.draw_table(slide, g[1], self.table_pt(scale), x + INSET, y, W - 2 * INSET)
            else:
                self.draw_images(slide, g[1], x, y, W, h)
            y += h + GAP
        if holder is not None:
            holder._element.getparent().remove(holder._element)
        return rest

    def split(self, segs, scale, W, H, total):
        put, rest = [], list(segs)
        while rest:
            g = rest[0]
            if total(put + [g], scale) <= H:
                put.append(rest.pop(0))
                continue
            room = H - (total(put, scale) + GAP if put else 0)
            if g[0] == "text":
                k, used = 0, Pt(8)
                for p in g[1]:
                    used += self.st.height(p, scale, W)
                    if used > room:
                        break
                    k += 1
                k = k or (0 if put else 1)
                if k:
                    put.append(("text", g[1][:k]))
                    rest[0:1] = [("text", g[1][k:])] if g[1][k:] else []
            elif g[0] == "table":
                t = g[1]
                hs = self.table_plan(t, self.table_pt(scale), W - 2 * INSET)[1]
                used, k = self.caption_h(t, W) + sum(hs[:t["head"]]), t["head"]
                while k < len(hs) and used + hs[k] <= room:
                    used += hs[k]
                    k += 1
                if k - t["head"] < 2 and put:  # 1行だけ残るなら、表ごと次へ
                    break
                k = max(k, t["head"] + 1)
                put.append(("table", {**t, "rows": t["rows"][:k]}))
                more = t["rows"][k:]
                rest[0:1] = [("table", {**t, "rows": t["rows"][:t["head"]] + more})] if more else []
            elif not put:
                put.append(rest.pop(0))
            break
        return put, rest

    # --- slide 全体 ---
    def continuation(self, slide):
        prs = self.prs
        new = prs.slides.add_slide(slide.slide_layout)
        for s in list(new.placeholders):
            if new.shapes.title is None or s._element is not new.shapes.title._element:
                s._element.getparent().remove(s._element)
        for s in slide.placeholders:
            if s.placeholder_format.idx in (10, 11, 12) or str(s.placeholder_format.type).split(" ")[0] in ("DATE", "FOOTER", "SLIDE_NUMBER"):
                new.shapes._spTree.append(copy.deepcopy(s._element))
        if new.shapes.title is not None and slide.shapes.title is not None:
            text = "".join(p_lines(slide.shapes.title._element.txBody)).strip()
            ja = any(unicodedata.east_asian_width(c) in "WF" for c in text)
            mark = "（続き）" if ja else " (cont.)"
            new.shapes.title.text = text if text.endswith(mark) else text + mark
        ids = prs.slides._sldIdLst
        ids.insert([s.slide_id for s in prs.slides].index(slide.slide_id) + 1, ids[-1])
        return new

    def slide(self, slide):
        for s in list(slide.placeholders):   # 空の subtitle などは消す
            if s.has_text_frame and not "".join(p_lines(s._element.txBody)).strip() \
                    and s.placeholder_format.idx not in (0, 10, 11, 12):
                s._element.getparent().remove(s._element)
        holders = [s for s in slide.placeholders
                   if s.has_text_frame and s.placeholder_format.idx not in (0, 10, 11, 12)
                   and slide.slide_layout.name not in ("Title Slide", "Section Header")]
        for s in holders:
            body = s._element.txBody
            segs = []
            for p in body.findall(qn("a:p")):
                m = TOKEN.fullmatch("".join(p_lines(p)).strip())
                body.remove(p)
                if m:
                    o = self.objs[int(m[2])]
                    if o["kind"] == "image":
                        if segs and segs[-1][0] == "images":
                            segs[-1][1].append(o)
                        else:
                            segs.append(("images", [o]))
                    elif o["rows"]:
                        segs.append(("table", o))
                elif "".join(p_lines(p)).strip():
                    if segs and segs[-1][0] == "text":
                        segs[-1][1].append(p)
                    else:
                        segs.append(("text", [p]))
            if not segs:
                s._element.getparent().remove(s._element)
                continue
            self.st = Styles(self.prs, s)
            box = (s.left, s.top, s.width, s.height)
            title = slide.shapes.title.text_frame.text if slide.shapes.title is not None else "(title なし)"
            rest = self.place(slide, box, segs, s, len(holders) == 1, title)
            cur = slide
            while rest:
                nxt = self.continuation(cur)
                for _, v in (g for g in rest if g[0] == "text"):
                    for p in v:
                        self.relink(p, cur.part, nxt.part)
                cur = nxt
                rest = self.place(cur, box, rest, None, True, title)


def set_scale(body, scale):
    """PowerPoint の「はみ出す場合だけ自動調整する」を使って縮める"""
    pr = body.find(qn("a:bodyPr"))
    for tag in ("a:normAutofit", "a:spAutoFit", "a:noAutofit"):
        for e in pr.findall(qn(tag)):
            pr.remove(e)
    e = etree.Element(qn("a:normAutofit"))
    if scale < 0.99:
        e.set("fontScale", str(int(round(scale * 100)) * 1000))
    warp = pr.find(qn("a:prstTxWarp"))
    pr.insert(0 if warp is None else 1, e)


# ===== 6. 全体の流れ ========================================================
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("md", type=Path)
    ap.add_argument("-t", "--template", type=Path, help="PowerPoint の template")
    ap.add_argument("-o", "--output", type=Path)
    a = ap.parse_args()
    out = a.output or a.md.with_suffix(".pptx")
    template = a.template
    if template is None:                     # md と同じ folder、次に utility/local/ の template.pptx
        found = [p for d in (a.md.parent, Path(__file__).resolve().parent.parent / "local") if (p := d / "template.pptx").exists()]
        template = found[0] if found else None
    pandoc = find_pandoc()

    doc = json.loads(run([pandoc, "-f", FORMAT, "-t", "json"],
                         input=fix_markdown(draw_mermaid(a.md.read_text(encoding="utf-8-sig"))).encode("utf-8")))
    if not doc["blocks"]:
        sys.exit("Markdown が空です")
    walk(doc["blocks"], br)
    level = fix_headers(doc)
    ex = Extractor()
    doc["blocks"] = ex.blocks(doc["blocks"])
    # cell と caption は、最後の slide に全部書かせてから copy し、その slide は消す
    if ex.cells:
        doc["blocks"].append({"t": "HorizontalRule"})
        for i, inl in enumerate(ex.cells):
            doc["blocks"] += [{"t": "Para", "c": [{"t": "Str", "c": f"⟦CELL{i}⟧"}]}]
            if inl:
                doc["blocks"].append({"t": "Para", "c": inl})

    with tempfile.TemporaryDirectory() as tmp:
        ref, raw = Path(tmp) / "ref.pptx", Path(tmp) / "raw.pptx"
        prepare_reference(pandoc, template, ref)
        run([pandoc, "-f", "json", "-t", "pptx", "--slide-level", str(level), "--reference-doc", str(ref), "-V", f"monofont={MONO}",
             "-o", str(raw)], input=json.dumps(doc).encode("utf-8"))
        prs = Presentation(str(raw))

    for s in prs.slides:
        unwrap_math(s)
    cells = {}
    if ex.cells:
        last = prs.slides[len(prs.slides) - 1]
        key = None
        for shape in last.placeholders:
            for p in shape._element.txBody.findall(qn("a:p")):
                m = TOKEN.fullmatch("".join(p_lines(p)).strip())
                if m:
                    key = int(m[2])
                    cells[key] = (last.part, etree.fromstring(f'<a:p xmlns:a="{p.nsmap["a"]}"/>'))
                elif key is not None:
                    cells[key] = (last.part, p)
        ids = prs.slides._sldIdLst
        prs.part.drop_rel(ids[-1].rId)
        ids.remove(ids[-1])

    b = Builder(prs, ex.objs, cells, a.md.parent)
    for s in list(prs.slides):
        b.slide(s)
    for s in prs.slides:
        for n, e in enumerate(s.shapes._spTree.iter(qn("p:cNvPr")), 1):
            e.set("id", str(n))
        wrap_math(s)
    try:
        prs.save(str(out))
    except PermissionError:
        sys.exit(f"{out.name} が PowerPoint で開かれています。閉じてからもう一度実行してください。")
    print(f"{out}（{len(prs.slides)} slides）")


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    sys.stderr.reconfigure(errors="replace")
    main()
