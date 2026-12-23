"""Cline が notebook を読み書きして run するための tool。

    python utility/tools/nb.py open var/a.ipynb utility/local/out/nb-1.txt
        notebook を Python の形（# %% で cell を区切る）にする。場所は utility/local/nb/var/a.py。
        notebook がまだなければ、新しく作るための file ができる
    python utility/tools/nb.py run  var/a.ipynb utility/local/out/nb-2.txt
        その .py を notebook に戻し、上から全部 run して保存する。cell ごとの出力が txt に入る
    python utility/tools/nb.py save var/a.ipynb utility/local/out/nb-3.txt
        run しないで、notebook に戻すだけ

get_engine でつないだ DB は SELECT だけ。
"""
import base64, hashlib, os, re, shutil, sys
from pathlib import Path

HOME = Path(__file__).resolve().parent.parent
ROOT = HOME.parent
WORK = HOME / "local" / "nb"
TIMEOUT = 1800     # 1つの cell の秒数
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


def put_back(path, py, mark, execute, out):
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
    if old:
        shutil.copy(path, py.with_suffix(".bak.ipynb"))      # 1つ前を残す
        nb.metadata = old.metadata
    for c in nb.cells:
        if c.cell_type == "code":
            c.outputs, c.execution_count = [], None
    error = ""
    if execute:
        from nbclient import NotebookClient
        from nbclient.exceptions import CellExecutionError, CellTimeoutError, DeadKernelError
        os.environ.update(UTILITY_READONLY="1", UTILITY_NOASK="1")
        try:
            NotebookClient(nb, kernel_name="python3", timeout=TIMEOUT, resources={"metadata": {"path": str(path.parent)}}).execute()
        except CellExecutionError:
            error = "error で止まりました。下の cell までの結果です"
        except (CellTimeoutError, DeadKernelError) as e:
            error = f"止まりました: {type(e).__name__}"
    nb = nbformat.v4.upgrade(nb)
    path.parent.mkdir(parents=True, exist_ok=True)
    nbformat.write(nb, str(path))
    mark.write_text(fingerprint(jupytext.read(path)))
    if not execute:
        return f"保存しました: {path.relative_to(ROOT).as_posix()}"
    return "\n\n".join([error or "全部 run できました"] + report(nb, out))


def report(nb, out):
    lines = []
    for n, c in enumerate(nb.cells, 1):
        if c.cell_type != "code" or not c.get("outputs"):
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
        lines.append(f"## cell {n}: {first[:60]}\n\n{text}")
    return lines


def main():
    if len(sys.argv) != 4 or sys.argv[1] not in ("open", "run", "save") or not sys.argv[2].endswith(".ipynb"):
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
        text = open_nb(path, py, mark) if sys.argv[1] == "open" else put_back(path, py, mark, sys.argv[1] == "run", out)
    except ImportError as e:
        text = f"library がありません。人に python utility/setup.py を頼んでください（{e.name}）"
    except Exception as e:
        text = f"できません: {type(e).__name__}: {e}"
    out.write_text(text + "\n\n（終わり）\n", encoding="utf-8")


if __name__ == "__main__":
    main()
