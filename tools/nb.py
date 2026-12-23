"""Cline が、人のように notebook を使うための tool。cell を足して、そこだけ run して、結果を見て、また足す。

    python utility/tools/nb.py open var/a.ipynb utility/local/out/nb-1.txt
        notebook を Python の形（# %% で cell を区切る）にする。場所は utility/local/nb/var/a.py。
        notebook がまだなければ、新しく作るための file ができる
    python utility/tools/nb.py step var/a.ipynb utility/local/out/nb-2.txt
        その .py の、新しい cell と変えた cell だけを run して、notebook に保存する。変数は前のものが残っている
    python utility/tools/nb.py run  var/a.ipynb utility/local/out/nb-3.txt
        変数を全部消して、上から全部 run する（最後の確認）
    python utility/tools/nb.py save var/a.ipynb utility/local/out/nb-4.txt
        run しないで、notebook に戻すだけ
    python utility/tools/nb.py stop var/a.ipynb utility/local/out/nb-5.txt
        裏で動いている Python を止める（使わなければ2時間で自動で止まる）

変換は jupytext。get_engine でつないだ DB は SELECT だけ。
"""
import base64, difflib, hashlib, os, re, shutil, subprocess, sys
from pathlib import Path

HOME = Path(__file__).resolve().parent.parent
ROOT = HOME.parent
WORK = HOME / "local" / "nb"
TIMEOUT = 1800     # 1つの cell の秒数
IDLE = 2 * 3600    # 使わないまま、この秒数がたったら Python を止める
MAX_CELL = 3000    # 1つの cell の出力の文字数

NEW = '''# %% [markdown]
# # 題名

# %%
import sys; sys.path.append("{lib}")
'''


def fingerprint(nb):
    return hashlib.sha256(repr([(c.cell_type, c.source) for c in nb.cells]).encode()).hexdigest()


def open_nb(path, py, mark):
    import jupytext
    if path.exists():
        nb = jupytext.read(path)
        py.write_text(jupytext.writes(nb, fmt="py:percent"), encoding="utf-8")
        mark.write_text(fingerprint(nb))
        return f"{py.relative_to(ROOT).as_posix()} を直してください（{len(nb.cells)} cells）"
    lib = os.path.relpath(HOME / "lib", path.parent).replace("\\", "/")
    py.write_text(NEW.format(lib=lib), encoding="utf-8")
    mark.write_text("new")
    return f"新しい notebook です。{py.relative_to(ROOT).as_posix()} に書いてください"


# ===== 裏で動き続ける Python（kernel） ======================================
WATCH = """
def _watch():
    import os, threading, time
    ip, last = get_ipython(), [time.time(), False]
    ip.events.register("pre_run_cell", lambda *a: last.__setitem__(1, True))
    ip.events.register("post_run_cell", lambda *a: last.__setitem__(slice(None), [time.time(), False]))
    def loop():
        while last[1] or time.time() - last[0] < {idle}:
            time.sleep(30)
        os._exit(0)
    threading.Thread(target=loop, daemon=True).start()
_watch(); del _watch
"""


def connect(conn):
    """動いている kernel につなぐ。なければ None"""
    from jupyter_client import BlockingKernelClient
    if not conn.exists():
        return None
    kc = BlockingKernelClient(connection_file=str(conn))
    try:
        kc.load_connection_file()
        kc.start_channels()
        kc.wait_for_ready(timeout=10)
        return kc
    except Exception:
        kc.stop_channels()
        stop(conn)
        return None


def start(conn, folder):
    from jupyter_client import KernelManager
    env = {**os.environ, "UTILITY_READONLY": "1", "UTILITY_NOASK": "1"}
    km = KernelManager(kernel_name="python3", connection_file=str(conn.with_suffix(".tmp")))
    km.start_kernel(independent=True, cwd=str(folder), env=env,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    shutil.copy(km.connection_file, conn)      # 元の file は、この command が終わると消される
    conn.with_suffix(".pid").write_text(str(km.provisioner.pid))
    kc = km.client()
    kc.start_channels()
    kc.wait_for_ready(timeout=60)
    kc.execute(WATCH.format(idle=IDLE), silent=True, store_history=False, reply=True, timeout=30)
    return kc


def stop(conn):
    """番号（pid）で止める。計算中で返事がなくても止まる"""
    import psutil
    pid = conn.with_suffix(".pid")
    stopped = False
    try:
        p = psutil.Process(int(pid.read_text()))
        if "ipykernel_launcher" in " ".join(p.cmdline()):    # 番号が別の program に使い回されていたら、触らない
            p.kill()
            p.wait(10)
            stopped = True
    except (FileNotFoundError, ValueError, psutil.Error):
        pass
    conn.unlink(missing_ok=True)
    pid.unlink(missing_ok=True)
    return stopped


def run_cell(kc, cell):
    """1つの cell を run して、出力を cell に入れる。error なら False"""
    from nbformat.v4 import output_from_msg
    cell.outputs, ok, clear = [], True, False

    def hook(msg):
        nonlocal ok, clear
        kind, body = msg["msg_type"], msg["content"]
        if kind == "clear_output":
            clear = True
            return
        if kind == "update_display_data":
            kind = msg["msg_type"] = msg["header"]["msg_type"] = "display_data"
        if kind not in ("stream", "display_data", "execute_result", "error"):
            return
        if clear:
            cell.outputs, clear = [], False
        last = cell.outputs[-1] if cell.outputs else None
        if kind == "stream" and last is not None and last.output_type == "stream" and last.name == body["name"]:
            last.text += body["text"]
        else:
            cell.outputs.append(output_from_msg(msg))
        ok = ok and kind != "error"

    reply = kc.execute_interactive(cell.source, allow_stdin=False, output_hook=hook, timeout=TIMEOUT)
    cell.execution_count = reply["content"].get("execution_count")
    return ok and reply["content"]["status"] == "ok"


def failed(cell):
    return any(o.output_type == "error" for o in cell.outputs)


def put_back(path, py, mark, how, out):
    """how: save = 戻すだけ、step = 新しい cell だけ run、run = 上から全部 run"""
    import jupytext, nbformat
    if not py.exists() or not mark.exists():
        return "先に open してください"
    nb = jupytext.reads(py.read_text(encoding="utf-8-sig"), fmt="py:percent")
    old = jupytext.read(path) if path.exists() else None
    if (fingerprint(old) if old else "new") != mark.read_text():
        keep = py.with_suffix(".mine.py")
        shutil.copy(py, keep)
        return ("止めました。open したあとに、人が notebook を変えています。\n"
                f"あなたの変更は {keep.relative_to(ROOT).as_posix()} に残しました。open しなおして、もう一度入れてください")
    for c in nb.cells:
        if c.cell_type == "code":
            c.outputs, c.execution_count = [], None
    if old:
        shutil.copy(path, py.with_suffix(".bak.ipynb"))      # 1つ前を残す
        nb.metadata = old.metadata
        key = lambda c: (c.cell_type, c.source)              # 変わっていない cell は、前の出力をそのまま使う
        match = difflib.SequenceMatcher(None, [key(c) for c in old.cells], [key(c) for c in nb.cells], autojunk=False)
        for i, j, n in match.get_matching_blocks():
            for k in range(n):
                nb.cells[j + k] = old.cells[i + k]
    nb = nbformat.v4.upgrade(nb)
    path.parent.mkdir(parents=True, exist_ok=True)

    def write():
        nbformat.write(nb, str(path))
        mark.write_text(fingerprint(jupytext.read(path)))

    if how == "save":
        write()
        return f"保存しました: {path.relative_to(ROOT).as_posix()}"

    conn = py.with_suffix(".kernel.json")
    if how == "run":
        stop(conn)
    kc = connect(conn)
    fresh = kc is None
    if fresh:
        kc = start(conn, path.parent)
    code = [c for c in nb.cells if c.cell_type == "code" and c.source.strip()]
    todo = code if fresh else [c for c in code if c.execution_count is None or failed(c)]
    if fresh:
        for c in code:
            c.outputs, c.execution_count = [], None
    head, done = "run する新しい cell がありません", []
    try:
        for c in todo:
            done.append(c)
            if not run_cell(kc, c):
                head = "error で止まりました。.py のその cell を直して、もう一度 step してください"
                break
            write()
            head = f"{len(done)} 個の cell を run しました" + ("（新しい Python なので、上から全部）" if fresh else "")
    except TimeoutError:
        head = f"{TIMEOUT} 秒で終わらないので、Python を止めました。変数は消えています"
        kc.stop_channels()
        stop(conn)
    write()
    if not fresh and done and code.index(done[0]) < len(code) - len(done):
        head += "\n途中の cell を変えたので、それより下には前の結果が残っているものがあります。最後に run で確かめてください"
    kc.stop_channels()
    return "\n\n".join([head] + report(nb, out, done))


def report(nb, out, done):
    lines = []
    for n, c in enumerate(nb.cells, 1):
        if not any(c is d for d in done):
            continue
        parts = []
        for k, o in enumerate(c.outputs):
            if o.output_type == "stream":
                parts.append(o.text.strip())
            elif o.output_type == "error":
                parts.append(f"error: {o.ename}: {o.evalue}\n" + "\n".join(
                    re.sub(r"\x1b\[[0-9;]*m", "", l) for l in "\n".join(o.traceback[:3]).splitlines()[:25]))
            else:
                if "image/png" in o.data:
                    png = out.with_name(f"{out.stem}-cell{n}-{k}.png")
                    png.write_bytes(base64.b64decode(o.data["image/png"]))
                    parts.append(f"[図: {png.relative_to(ROOT).as_posix()}]")
                elif "text/plain" in o.data:
                    parts.append(o.data["text/plain"])
        text = "\n".join(parts)
        if len(text) > MAX_CELL:
            text = text[:MAX_CELL * 2 // 3] + "\n…（途中を省略）…\n" + text[-MAX_CELL // 3:]
        first = next((l for l in c.source.splitlines() if l.strip()), "")
        lines.append(f"## cell {n}: {first[:60]}\n\n{text or '（出力なし）'}")
    return lines


def main():
    if len(sys.argv) != 4 or sys.argv[1] not in ("open", "step", "run", "save", "stop") or not sys.argv[2].endswith(".ipynb"):
        sys.exit(__doc__)
    path, out = Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve()
    if out.suffix != ".txt":
        sys.exit("3つ目は、結果を書く .txt にしてください")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("（run 中）\n", encoding="utf-8")
    try:
        py = (WORK / path.relative_to(ROOT)).with_suffix(".py")
        py.parent.mkdir(parents=True, exist_ok=True)
        mark = py.with_suffix(".mark")
        how = sys.argv[1]
        if how == "open":
            text = open_nb(path, py, mark)
        elif how == "stop":
            text = "止めました" if stop(py.with_suffix(".kernel.json")) else "動いていません"
        else:
            text = put_back(path, py, mark, how, out)
    except ImportError as e:
        text = f"library がありません。人に python utility/setup.py を頼んでください（{e.name}）"
    except Exception as e:
        text = f"できません: {type(e).__name__}: {e}"
    out.write_text(text + "\n\n（終わり）\n", encoding="utf-8")


if __name__ == "__main__":
    main()
