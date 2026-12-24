"""md_to_pptx.py と md_to_docx.py が一緒に使うもの（pandoc を動かす、md の前処理）"""
import re, shutil, subprocess, sys
from urllib.parse import quote

FORMAT = "markdown+lists_without_preceding_blankline+east_asian_line_breaks+autolink_bare_uris"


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


def draw_mermaid(text):
    """mermaid を画像に変える。描けない図は code のまま残る"""
    if "mermaid" not in text:
        return text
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


def walk(node, f):
    if isinstance(node, list):
        for x in node:
            walk(x, f)
    elif isinstance(node, dict):
        if "t" in node:
            f(node)
        walk(node.get("c"), f)


def br(node):
    """<br> を改行にする"""
    if node["t"] == "RawInline" and re.fullmatch(r"<br\s*/?>", node["c"][1].strip(), re.I):
        node["t"] = "LineBreak"
        del node["c"]
