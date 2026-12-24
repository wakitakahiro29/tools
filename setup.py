"""utility の準備を全部する。何回 run してもよい（前に入れた設定は新しいものに変わる）。

    python utility/setup.py

1. library を入れる。どこからでも `from db import get_engine` と書けるようにする
2. VS Code の user 設定に、task と shortcut を足す（前の file は .bak に残す）
3. project の root に .clinerules を置く
4. DB の接続先を聞いて、utility/local/db.txt に書く
5. Confluence の URL と token を聞く（使わなければ Enter だけ）
"""
import json, locale, os, re, shutil, site, subprocess, sys, sysconfig
from pathlib import Path
from urllib.parse import quote, quote_plus

HOME = Path(__file__).resolve().parent
ROOT = HOME.parent
LOCAL = HOME / "local"
MARK = ("<!-- utility:start（ここから下は setup.py が書く） -->", "<!-- utility:end -->")


def python_command():
    """Cline に書く command。python と打って同じ Python が動くなら、それを使う"""
    found = shutil.which("python")
    if found and Path(found).resolve() == Path(sys.executable).resolve():
        return "python"
    exe = Path(sys.executable).as_posix()
    return f'"{exe}"' if " " in exe else exe


# ===== 1. library ===========================================================
def install():
    cmd = [sys.executable, "-m", "pip", "install", "-q", "-r", str(HOME / "requirements.txt")]
    if not shutil.which("pandoc"):
        cmd.append("pypandoc_binary")
    if subprocess.run(cmd).returncode:
        print("  入らない library がありました。上の message を見てください。続きは進めます")
    else:
        print("  OK")
    # Python が起動のときに読む file に、lib の場所を書く
    for folder in (sysconfig.get_path("purelib"), site.getusersitepackages()):
        try:
            Path(folder).mkdir(parents=True, exist_ok=True)
            Path(folder, "utility.pth").write_text(str(HOME / "lib") + "\n", encoding=locale.getpreferredencoding(False))
            print("  OK: from db import get_engine がどこからでも使えます")
            return
        except OSError:
            continue
    print("  lib の場所を登録できませんでした。notebook では sys.path.append を使ってください")


# ===== 2. VS Code ===========================================================
def skip(text, i):
    """空白と comment を飛ばす"""
    while i < len(text):
        if text[i].isspace():
            i += 1
        elif text.startswith("//", i):
            i = text.find("\n", i) if "\n" in text[i:] else len(text)
        elif text.startswith("/*", i):
            i = text.index("*/", i) + 2
        else:
            break
    return i


def value_end(text, i):
    """i から始まる JSON の値の終わり"""
    if text[i] == '"':
        return re.compile(r'"(?:[^"\\]|\\.)*"').match(text, i).end()
    if text[i] not in "[{":
        return re.compile(r"[^\s,\]}/]+").match(text, i).end()
    depth = 0
    while True:
        i = skip(text, i)
        c = text[i]
        if c == '"':
            i = value_end(text, i)
            continue
        depth += (c in "[{") - (c in "]}")
        i += 1
        if depth == 0:
            return i


def parse(text):
    """comment と最後の , がある JSON を読む"""
    out, i = "", 0
    while i < len(text):
        j = skip(text, i)
        if j > i:
            out, i = out + " ", j
        elif text[i] == '"':
            j = value_end(text, i)
            out, i = out + text[i:j], j
        else:
            out, i = out + text[i], i + 1
    # 文字列の外にある、] や } の直前の , を消す
    return json.loads(re.sub(r'("(?:[^"\\]|\\.)*")|,(?=\s*[\]}])', lambda m: m[1] or "", out))


def merge_array(text, start, items, same):
    """text[start] から始まる [...] に items を入れる。同じものは置き換え、ほかは comment も含めて触らない"""
    spans, i, comma = [], skip(text, start + 1), True
    while text[i] != "]":
        end = value_end(text, i)
        spans.append((i, end))
        i = skip(text, end)
        comma = text[i] == ","
        if comma:
            i = skip(text, i + 1)
    close, rest, edits = i, list(items), []
    for s, e in spans:
        old = parse(text[s:e])
        new = next((x for x in rest if same(x, old)), None)
        if new is not None:
            rest.remove(new)
            edits.append((s, e, json.dumps(new, indent=2, ensure_ascii=False)))
    if rest:
        body = ",\n".join(json.dumps(x, indent=2, ensure_ascii=False) for x in rest)
        if spans and not comma:
            edits.append((spans[-1][1], spans[-1][1], ","))
        edits.append((close, close, "\n" + body + "\n"))
    for s, _, e, new in sorted(((s, n, e, new) for n, (s, e, new) in enumerate(edits)), reverse=True):
        text = text[:s] + new + text[e:]
    return text


def merged(name, text, ours):
    if not text.strip():
        return json.dumps(ours, indent=2, ensure_ascii=False) + "\n"
    old = parse(text)
    if name == "keybindings.json":
        return merge_array(text, skip(text, 0), ours,
                           lambda a, b: (a["command"], a.get("args")) == (b.get("command"), b.get("args")))
    if "tasks" not in old:
        return json.dumps({**old, **ours}, indent=2, ensure_ascii=False) + "\n"
    i = skip(text, skip(text, 0) + 1)
    while True:                                # 一番外側の "tasks" を探す
        end = value_end(text, i)
        key, i = json.loads(text[i:end]), skip(text, skip(text, end) + 1)
        if key == "tasks":
            return merge_array(text, i, ours["tasks"], lambda a, b: a["label"] == b.get("label"))
        i = skip(text, skip(text, value_end(text, i)) + 1)


def vscode():
    if os.name == "nt":
        base = Path(os.environ["APPDATA"])
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path.home() / ".config"
    users = [base / app / "User" for app in ("Code", "Code - Insiders", "VSCodium", "Cursor") if (base / app / "User").is_dir()]
    if not users:
        print("  VS Code の設定の場所が見つかりません。README の「手で入れる」を見てください")
    for user in users:
        for name in ("tasks.json", "keybindings.json"):
            ours = json.loads((HOME / "vscode" / name).read_text(encoding="utf-8"))
            if name == "tasks.json":
                for t in ours["tasks"]:
                    t["command"] = sys.executable   # library を入れた Python で動かす
            path = user / name
            text = path.read_text(encoding="utf-8-sig") if path.exists() else ""
            try:
                new = merged(name, text, ours)
                parse(new)
            except Exception as e:             # 形がおかしければ、触らない
                print(f"  {path} を読めないので、変えていません（{e}）。README の「手で入れる」を見てください")
                continue
            if new != text:
                if text:
                    path.with_suffix(".json.bak").write_text(text, encoding="utf-8")
                path.write_text(new, encoding="utf-8")
            print(f"  OK: {path}")


# ===== 3. Cline =============================================================
def cline():
    rules = (HOME / "prompts" / "clinerules.md").read_text(encoding="utf-8").replace("{python}", python_command())
    block = f"{MARK[0]}\n{rules.strip()}\n{MARK[1]}\n"
    path = ROOT / ".clinerules"
    if path.is_dir():                          # folder の形で使っているなら、その中に1つ足す
        path = path / "utility.md"
    text = path.read_text(encoding="utf-8-sig") if path.exists() else ""
    if MARK[0] in text and MARK[1] in text:
        a, b = text.index(MARK[0]), text.index(MARK[1]) + len(MARK[1])
        text = text[:a] + block.rstrip("\n") + text[b:]
    else:
        text = text.rstrip() + ("\n\n" if text.strip() else "") + block
    path.write_text(text, encoding="utf-8")
    print(f"  OK: {path}")


# ===== 4. DB ================================================================
def sqlserver_url(server, database, user, driver):
    who = f"{quote(user, safe='')}:{{password}}@" if user else ""
    tail = "" if user else "&trusted_connection=yes"
    return f"mssql+pyodbc://{who}{server}/{quote(database, safe='')}?driver={quote_plus(driver)}{tail}"


def database():
    LOCAL.mkdir(exist_ok=True)
    conf = LOCAL / "db.txt"
    if not conf.exists():
        conf.write_text("# 名前 = 接続先。書き方は utility/lib/db.py の先頭。setup.py でも足せる\n", encoding="utf-8")
    text = conf.read_text(encoding="utf-8-sig")
    names = [l.split("=")[0].strip() for l in text.splitlines() if "=" in l and not l.lstrip().startswith("#")]
    print(f"  今ある DB: {', '.join(names) or 'なし'}")
    try:
        import pyodbc
        found = [d for d in pyodbc.drivers() if "SQL Server" in d]
    except ImportError:
        found = []
    order = ["ODBC Driver 17 for SQL Server", "ODBC Driver 18 for SQL Server"]
    driver = next((d for d in order if d in found), found[-1] if found else order[0])
    if not found:
        print("  SQL Server の driver が見つかりません。設定は書けますが、つなぐには driver が要ります")
    sys.path.insert(0, str(HOME / "lib"))
    while True:
        name = input("\n  足す DB の名前（自分で決める。例: mkt。Enter だけ = 終わる）: ").strip()
        if not name:
            return
        if name in names or not re.fullmatch(r"[\w-]+", name):
            print("  もうある名前か、使えない文字があります。英数字で付けてください")
            continue
        server = input("  SERVER の名前: ").strip()
        db = input("  DATABASE の名前: ").strip()
        user = input("  user の名前（Enter だけ = Windows の login を使う）: ").strip()
        if not server or not db:
            print("  SERVER と DATABASE は両方要ります")
            continue
        url = sqlserver_url(server, db, user, driver)
        print("  つないでいます…")
        try:
            from db import connect
            connect(name, url)
            print("  つながりました")
        except SystemExit as e:
            print(f"  {e.code}")
            if input("  それでも書いておく？（y = 書く、Enter = やめる）: ").strip().lower() != "y":
                continue
        text = conf.read_text(encoding="utf-8-sig")
        conf.write_text(text.rstrip("\n") + f"\n{name} = {url}\n", encoding="utf-8")
        names.append(name)


# ===== 5. Confluence ========================================================
def confluence():
    sys.path.insert(0, str(HOME / "lib"))
    from confluence import configure
    configure()


def main():
    if HOME.name != "utility":
        sys.exit(f"この folder の名前を utility にしてください（今は {HOME.name}）")
    for n, (title, job) in enumerate([("library を入れる", install), ("VS Code に task と shortcut を足す", vscode),
                                      (".clinerules を置く", cline), ("DB の接続先", database),
                                      ("Confluence の接続先", confluence)], 1):
        print(f"\n[{n}/5] {title}")
        job()
    print("\n終わりました。")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\n止めました")
