"""Cline が書いた確認用の script を run して、出力を隣の txt に書く。

使い方: python utility/tools/check.py utility/local/checks/price_daily-1.py
        → utility/local/checks/price_daily-1.txt ができる。最後の行が「（終わり）」なら完了

DB は SELECT だけ。file を書く命令や、外とつなぐ命令があれば run しない。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
from runner import CHECKS, execute, risky, shorten

sys.stdout.reconfigure(errors="replace")
path = Path(sys.argv[1]).resolve()
if path.parent != CHECKS or path.suffix != ".py":
    sys.exit(f"script は {CHECKS} に置いた .py だけです")
txt = path.with_suffix(".txt")
txt.write_text("（run 中）\n", encoding="utf-8")
try:
    code = path.read_text(encoding="utf-8-sig")
    bad = risky(code)
    out = f"run していません。使えない命令があります: {', '.join(bad)}" if bad else shorten(execute(path, ask=False))
except Exception as e:
    out = f"run できません: {e}"
txt.write_text(out + "\n\n（終わり）\n", encoding="utf-8")
print(txt)
