"""md の中の mermaid を png にする。Node は使わず、PC にある Edge（か Chrome）を裏で動かして描く。

mermaid の本体（vendor/mermaid.min.js）は手元の file を使うので、図の中身が外に送られることはない。
"""
import hashlib, json, os, re, shutil, subprocess, tempfile
from pathlib import Path

LIB = Path(__file__).resolve().parent
JS = LIB / "vendor" / "mermaid.min.js"
OUT = LIB.parent / "local" / "mermaid"

SCALE = 3            # 画面の何倍の細かさで描くか
MAX_W, MAX_H = 600, 850   # Word の1 page に入る大きさ（px、96 px = 1 inch）
FONT = "Meiryo, 'Segoe UI', sans-serif"
THEME = dict(fontFamily=FONT, fontSize="15px", primaryColor="#EEF2F7", primaryBorderColor="#2B6CB0",
             primaryTextColor="#22262E", lineColor="#1B2B4B", secondaryColor="#FFFFFF", tertiaryColor="#F7F9FC",
             **{f"pie{i}": c for i, c in enumerate(("#2B6CB0", "#D9822B", "#3B8E7E", "#8A5AA6", "#B5483A", "#7A869A", "#7FB2E5", "#F0B878"), 1)},
             pieSectionTextColor="#FFFFFF", pieStrokeColor="#FFFFFF", pieOuterStrokeColor="#FFFFFF", pieOpacity="1")

EDGE = 24            # 図を置き始める位置。その外の左上に、できたかどうかの印を描く
PAGE = """<!DOCTYPE html><meta charset="utf-8">
<style>html,body{margin:0;background:#fff;overflow:hidden}
#mark{position:fixed;left:0;top:0;width:10px;height:10px;background:#0f0}
#box{position:absolute;left:EDGEpx;top:EDGEpx;white-space:pre;font:14px FONT}
#box svg{max-width:none!important;display:block;overflow:visible}</style>
<div id="mark"></div><div id="box"></div>
<script src="JS"></script>
<script>
(async () => {
  const box = document.getElementById("box"), mark = document.getElementById("mark");
  try {
    const wide = {useMaxWidth: false};
    mermaid.initialize({startOnLoad: false, securityLevel: "strict", theme: "base", themeVariables: THEME,
      flowchart: wide, sequence: wide, gantt: {useMaxWidth: false, useWidth: 760}, state: wide, class: wide, er: wide, pie: wide, journey: wide,
      timeline: wide, mindmap: wide, gitGraph: wide, quadrantChart: wide, xyChart: wide, sankey: wide, block: wide});
    await document.fonts.ready;
    const {svg} = await mermaid.render("d", CODE);
    box.innerHTML = svg;
    const s = box.querySelector("svg"), v = s.viewBox.baseVal;
    if (v && v.width) { s.setAttribute("width", v.width); s.setAttribute("height", v.height); }
    mark.style.background = "#00f";
  } catch (e) {
    document.querySelectorAll("body > div:not(#mark):not(#box)").forEach(x => x.remove());
    box.textContent = String(e.message || e);
    mark.style.background = "#f00";
  }
})();
</script>"""


class MermaidError(Exception):
    pass


def browser():
    found = [Path(os.environ[v]) / p for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA") if v in os.environ
             for p in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe")]
    found += [Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
              Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")]
    for p in found:
        if p.exists():
            return str(p)
    for name in ("msedge", "google-chrome", "chromium"):
        if shutil.which(name):
            return shutil.which(name)
    raise MermaidError("Edge も Chrome も見つかりません")


def shoot(html, w, h, scale, tmp):
    """html を開いて、画面を png にする"""
    from PIL import Image
    png = tmp / "shot.png"
    png.unlink(missing_ok=True)
    cmd = [browser(), "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run", "--disable-extensions",
           "--disable-background-networking", "--disable-component-update", "--disable-sync",
           f"--user-data-dir={tmp / 'profile'}", f"--force-device-scale-factor={scale}", f"--window-size={w},{h}",
           "--virtual-time-budget=20000", f"--screenshot={png}", html.as_uri()]
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        cmd.insert(1, "--no-sandbox")
    try:
        r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=90)
    except subprocess.TimeoutExpired:
        raise MermaidError("Edge が90秒で終わりませんでした")
    if not png.exists():
        raise MermaidError("Edge が画像を作れませんでした。会社の設定で、裏での実行が止められているかもしれません\n"
                           + r.stderr.decode("utf-8", "replace")[-500:])
    with Image.open(png) as im:
        return im.convert("RGB")


def find_box(im, scale):
    """図のある範囲（白でない所）"""
    from PIL import Image, ImageChops
    e = int((EDGE - 8) * scale)                # 枠線が少しはみ出しても切れないように、余裕を見る
    part = im.crop((e, e, im.width, im.height))
    b = ImageChops.difference(part, Image.new("RGB", part.size, "white")).getbbox()
    pad = int(3 * scale)
    return (b[0] + e - pad, b[1] + e - pad, min(b[2] + e + pad, im.width), min(b[3] + e + pad, im.height)) if b else None


def render(code):
    """mermaid の code を png にして、その path を返す。同じ図は、前に作ったものを使う"""
    js = JS.read_bytes()
    key = hashlib.sha256(repr((code, SCALE, MAX_W, MAX_H, sorted(THEME.items()), len(js))).encode()).hexdigest()[:12]
    out = OUT / f"{key}.png"
    if out.exists():
        return out
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        tmp = Path(d)
        html = tmp / "page.html"
        page = PAGE
        for k, v in (("EDGE", str(EDGE)), ("FONT", FONT), ("THEME", json.dumps(THEME)), ('"JS"', json.dumps(JS.as_uri())),
                     ("CODE", json.dumps(code).replace("</", "<\\/"))):
            page = page.replace(k, v)
        html.write_text(page, encoding="utf-8")
        w, h = 1600, 1600
        while True:                            # まず等倍で描いて、図の大きさを知る
            im = shoot(html, w, h, 1, tmp)
            mark, box = im.getpixel((4, 4)), find_box(im, 1)
            if mark[0] > 200 and mark[2] < 60:
                raise MermaidError("mermaid の書き方に間違いがあります: " + message(code, html, tmp))
            if mark[2] < 200 or not box:
                raise MermaidError("図が時間内に描けませんでした")
            if (box[2] < im.width - 5 and box[3] < im.height - 200) or w >= 12000:
                break
            w, h = w * 2, h * 2
        need_w, need_h = box[2] + EDGE, box[3] + EDGE
        scale = min(SCALE, 12000 / max(need_w, need_h))
        im = shoot(html, max(need_w, 600), need_h + 200, scale, tmp)   # 次に、細かく描く
        im = im.crop(find_box(im, scale))
    css_w, css_h = im.width / scale, im.height / scale
    fit = min(1, MAX_W / css_w, MAX_H / css_h)          # Word で page からはみ出さない大きさを、dpi で伝える
    if fit < 0.5:
        print("注意: 大きい図なので、Word では文字が小さくなります。横に長いなら flowchart LR を TD に変えるか、図を分けてください")
    dpi = 96 * scale / fit
    im.save(out, dpi=(dpi, dpi))
    return out


def message(code, html, tmp):
    """error の文を、Edge の page から取り出す"""
    cmd = [browser(), "--headless=new", "--disable-gpu", f"--user-data-dir={tmp / 'profile'}",
           "--virtual-time-budget=20000", "--dump-dom", html.as_uri()]
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        cmd.insert(1, "--no-sandbox")
    try:
        dom = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=90).stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return ""
    import html as h
    m = re.search(r'<div id="box">(.*?)</div>', dom, re.S)
    return "\n" + h.unescape(m[1]).strip() if m else ""


def replace(text, link, warn=print):
    """md の mermaid の block を ![題名](png) に変える。link は path から md に書く文字を作る関数。(text, 図の数) を返す"""
    out, n, block = [], 0, None
    for line in text.splitlines():
        if block is None:
            m = re.match(r"(\s*)(`{3,}|~{3,})\s*(\{\.mermaid[^}]*\}|mermaid\b.*)$", line)
            other = re.match(r"\s*(`{3,}|~{3,})", line)
            if m:
                block = dict(indent=m[1], fence=m[2], lines=[line], end=True)
            else:
                out.append(line)
                if other:
                    block = dict(indent="", fence=other[1], lines=[], end=False)
            continue
        close = re.match(r"\s*(`{3,}|~{3,})\s*$", line)
        done = close and close[1].startswith(block["fence"])
        if not block["end"]:                   # mermaid ではない code block は、そのまま
            out.append(line)
            block = None if done else block
            continue
        block["lines"].append(line)
        if not done:
            continue
        cut = len(block["indent"])
        code = "\n".join(l[cut:] if not l[:cut].strip() else l for l in block["lines"][1:-1])
        try:
            title = re.search(r"^---\s*\n.*?^title:\s*(.+?)\s*$.*?^---\s*$", code, re.S | re.M)
            title = title[1].strip("\"'") if title else ""
            png = render(re.sub(r"^title:.*\n", "", code, count=1, flags=re.M) if title else code)
            out += ["", f"{block['indent']}![{title}]({link(png)})", ""]
            n += 1
        except MermaidError as e:
            warn(f"図にできないので、code のまま残します（{block['lines'][1].strip()[:40] if len(block['lines']) > 2 else ''}）: {e}")
            out += block["lines"]
        block = None
    if block and block["end"]:
        out += block["lines"]
    return "\n".join(out) + "\n", n
