"""chat が書いた使い捨ての Python script を run して、出力を返す"""
import ast, datetime, os, re, subprocess, sys
from pathlib import Path

LIB = Path(__file__).resolve().parent
CHECKS = LIB.parent / "local" / "checks"
TIMEOUT = 300      # 秒
MAX_OUT = 8000     # chat に渡す文字数（1回で paste できる長さ）
RISKY = re.compile(r"os\.(remove|unlink|rmdir|rename|system)|shutil|subprocess|rmtree|unlink\(|requests|urllib|socket|smtplib|"
                   r"to_(csv|excel|sql|pickle|parquet)|open\([^)]*[\"'][wax]b?\+?[\"']|eval\(|exec\(")


def as_script(text):
    """text が Python の script なら、囲みを外して返す。違えば None"""
    m = re.search(r"^`{3,}(?:python|py)?[ \t]*\n(.*?)^`{3,}[ \t]*$", text, re.S | re.M)
    code = (m[1] if m else text).strip()
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return None
    return code if any(isinstance(n, ast.Call) for n in ast.walk(tree)) else None


def short_error(out, script):
    """長い error の表示から、script の行と最後の message だけを残す"""
    mark = "Traceback (most recent call last):\n"
    if mark not in out:
        return out
    head, tb = out.split(mark)[0], out.split(mark)[-1]   # 重なった error は最後のものだけ見る
    lines = tb.splitlines()
    last = max((i for i, l in enumerate(lines) if l.startswith("  ")), default=-1)
    for i, l in enumerate(lines):              # 最後の message は、字下げのない最初の行から
        if l and not l.startswith(" "):
            last = i
            break
    mine = [f"{l.strip()}\n    {lines[i + 1].strip()}" for i, l in enumerate(lines[:last]) if script in l and i + 1 < len(lines)]
    return head + "error:\n" + "\n".join(mine + lines[last:][:15])


def execute(path, ask=True, args=(), timeout=TIMEOUT):
    """script を run して、出力の text を返す。DB は SELECT だけにする"""
    env = {**os.environ, "PYTHONPATH": str(LIB), "PYTHONIOENCODING": "utf-8", "UTILITY_READONLY": "1", "MPLBACKEND": "Agg"}
    if not ask:
        env["UTILITY_NOASK"] = "1"
    try:
        r = subprocess.run([sys.executable, str(path), *args], cwd=path.parent, env=env, timeout=timeout, stdin=None if ask else subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        out = r.stdout.decode("utf-8", "replace").replace("\r\n", "\n").strip()
        if r.returncode:
            out = short_error(out, path.name) + "\n\n（error で止まりました）"
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"").decode("utf-8", "replace").strip() + f"\n\n（{timeout} 秒で終わらないので止めました）"
    return out or "（何も print されませんでした）"


def shorten(out):
    if len(out) <= MAX_OUT:
        return out
    return out[:MAX_OUT * 2 // 3] + "\n\n…（長いので途中を省略）…\n\n" + out[-MAX_OUT // 3:]


def risky(code):
    return sorted({m[0] for m in RISKY.finditer(code)})


def run(code):
    """見せて、確認してから run する。(名前, 出力) を返す。やめたら None"""
    print("\n" + "\n".join("  | " + l for l in code.splitlines()) + "\n")
    if risky(code):
        print(f"注意: file を書く、外とつなぐなどの命令があります: {', '.join(risky(code))}")
        ok = input("本当に run するなら yes と打つ: ").strip().lower() == "yes"
    else:
        ok = input("run する？（Enter = run、n = やめる）: ").strip() == ""
    if not ok:
        print("やめました")
        return None
    CHECKS.mkdir(parents=True, exist_ok=True)
    name = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = CHECKS / f"{name}.py"
    path.write_text(code + "\n", encoding="utf-8")
    print("run しています…（止めるなら Ctrl+C）")
    try:
        out = execute(path)
    except KeyboardInterrupt:
        print("止めました")
        return None
    (CHECKS / f"{name}.txt").write_text(out + "\n", encoding="utf-8")
    out = shorten(out)
    print("\n".join("  > " + l for l in out.splitlines()[:40]))
    return name, out
