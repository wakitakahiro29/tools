"""script を run して、出力を file に書く（Cline は terminal の文字を読めないため）。

使い方: python utility/tools/run.py utility/local/out/run-1.txt var/var.py [引数 ...]
        最後の行が「（終わり）」なら完了

script は、自分のある folder で run される。get_engine でつないだ DB は SELECT だけ。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
from runner import execute, shorten

if len(sys.argv) < 3:
    sys.exit(__doc__)
out, script = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
if out.suffix not in (".txt", ".md") or "utility" not in out.parts:
    sys.exit("出力の file は utility/local/out/ の .txt にしてください")   # 引数の順番を間違えて、script を消すのを防ぐ
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text("（run 中）\n", encoding="utf-8")
try:
    text = shorten(execute(script, ask=False, args=sys.argv[3:], timeout=1800)) if script.exists() else f"file がありません: {script}"
except Exception as e:
    text = f"run できません: {e}"
out.write_text(text + "\n\n（終わり）\n", encoding="utf-8")
