"""DB の中から、欲しい data がある table を探す。結果は clipboard に入る。

使い方: python dbmap.py（VS Code では Ctrl+Alt+D）を run して、聞かれたら次のどれかを打つ。

    Enter だけ             全 table の一覧
    株価                   名前・列・説明に「株価」がある table
    price.daily fx.rate    その table の詳しい説明（型・期間・値の例）
    u                      一覧を DB から作り直す
    q                      終わる

一覧は table の定義だけを読む。詳しい説明は、その table から最大 1000 行を読む。DB に書き込みはしない。
同じ content は tools/local/db/<名前>/ にも残る。

notebook から使う:
    import sys; sys.path.append("../tools")
    from dbmap import sql
    df = sql("SELECT TOP 10 * FROM price.daily")          # db.txt の最初の DB
    df = sql("SELECT TOP 10 * FROM price.daily", "mkt")   # 名前で選ぶ

接続先は、tools/local/db.txt に「名前 = URL」で書く。例:
    risk = mssql+pyodbc://SERVER/DATABASE?driver=ODBC+Driver+17+for+SQL+Server&trusted_connection=yes
    mkt  = oracle+oracledb://USER:{password}@HOST:1521/?service_name=NAME
{password} と書いた所は、最初の1回だけ聞く。Windows の資格情報マネージャーに保存し、file には書かない。
"""
import argparse, datetime, getpass, json, re, sys
from collections import defaultdict
from pathlib import Path

from clip import send

try:
    import sqlalchemy as sa
    from sqlalchemy.engine.reflection import ObjectKind
except ImportError:
    sys.exit("次を run してください: python -m pip install \"sqlalchemy>=2\"")

LOCAL = Path(__file__).resolve().parent / "local"
ROWS = 1000      # 例を探すために読む行数
EXAMPLES = 5     # 列ごとに見せる値の数
MAX_DETAIL = 5   # word で見つかった table がこの数までなら、詳しい説明を出す
MAX_INDEX = 60000  # 一覧がこの文字数より長ければ、列の名前を省く
SYSTEM = re.compile(  # DB が自分で使う schema
    r"information_schema|pg_.*|sys|guest|db_.*|mysql|performance_schema|system|xdb|ctxsys|mdsys|ordsys|orddata|"
    r"outln|dbsnmp|wmsys|olapsys|lbacsys|dvsys|dvf|audsys|gsmadmin_internal|ojvmsys|appqossys|dbsfwuser|remote_scheduler_agent",
    re.I)


def vault():
    """Windows の「資格情報マネージャー」。keyring がなければ None"""
    try:
        import keyring
        keyring.get_password("tools-dbmap", "test")
        return keyring
    except Exception:
        return None


def connect(name, url):
    store = saved = password = None
    if "{password}" in url:
        from urllib.parse import quote_plus
        store = vault()
        saved = store.get_password("tools-dbmap", name) if store else None
        password = saved or getpass.getpass(f"{name} の password（打っても画面には出ません）: ")
        url = url.replace("{password}", quote_plus(password))
    try:
        engine = sa.create_engine(url)
        engine.connect().close()
    except ImportError as e:
        sys.exit(f"{name} につなぐには、次を run してください: python -m pip install {e.name}")
    except Exception as e:
        msg = str(getattr(e, "orig", None) or type(e).__name__)
        if saved and re.search(r"28000|18456|ORA-01017|password", msg, re.I):
            store.delete_password("tools-dbmap", name)   # password が変わったとき。次は聞きなおす
            msg += "\n保存した password を消しました。もう一度 run すると、新しい password を聞きます"
        sys.exit(f"{name} につながりません: {msg}")
    if password and not saved:
        if store:
            store.set_password("tools-dbmap", name, password)
            print("password を Windows の資格情報マネージャーに保存しました。次からは聞きません")
        else:
            print("次を run すると、password を毎回聞かなくなります: python -m pip install keyring")
    return engine


def read_dbs():
    conf = LOCAL / "db.txt"
    LOCAL.mkdir(exist_ok=True)
    if not conf.exists():
        sys.exit(f"{LOCAL} に db.txt がありません。書き方:\n" + __doc__.split("例:")[1])
    dbs = {}
    for line in conf.read_text(encoding="utf-8-sig").splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            k, _, v = line.partition("=")
            dbs[k.strip()] = v.strip()
    if not dbs:
        sys.exit("db.txt が空です")
    return dbs


def open_db(dbs, name):
    if name not in dbs:
        sys.exit(f"db.txt に {name} がありません。あるのは: {', '.join(dbs)}")
    return connect(name, dbs[name])


# ===== notebook から使う ====================================================
_engines = {}


def db(name=None):
    """db.txt の名前で DB につなぐ（SQLAlchemy の engine を返す）。名前がなければ最初の行"""
    try:
        dbs = read_dbs()
        name = name or next(iter(dbs))
        if name not in _engines:
            _engines[name] = open_db(dbs, name)
    except SystemExit as e:
        raise RuntimeError(e.code) from None
    return _engines[name]


def sql(query, name=None):
    """SQL の結果を DataFrame で返す"""
    import pandas as pd
    return pd.read_sql(query, db(name))


def clean(s):
    return re.sub(r"\s+", " ", str(s)).strip().replace("|", "\\|")


def try_(f, default):
    """comment などは、DB の種類や権限によって読めないことがある"""
    try:
        return f()
    except (NotImplementedError, sa.exc.SQLAlchemyError):
        return default


def full(schema, table):
    return f"{schema}.{table}" if schema else table


# ===== 1. 一覧 =============================================================
def make_index(insp, name, out, only):
    default = insp.default_schema_name
    schemas = only or [s for s in insp.get_schema_names() if not SYSTEM.fullmatch(s)] or [default]
    lines, items, total = [], [], 0
    for schema in schemas:
        cols = try_(lambda: insp.get_multi_columns(schema=schema, kind=ObjectKind.ANY), None)
        if cols is None:
            print(f"注意: schema {schema} は読めませんでした", file=sys.stderr)
            continue
        notes = try_(lambda: insp.get_multi_table_comment(schema=schema, kind=ObjectKind.ANY), {})
        # price_20240101, price_20240102, ... のような table は1行にまとめる
        groups = defaultdict(list)
        for (_, table), cs in sorted(cols.items()):
            key = re.sub(r"\d{4,8}", lambda m: "#" * len(m[0]), table)
            groups[key, tuple(c["name"] for c in cs)].append((table, cs))
        if not groups:
            continue
        lines += ["", f"## {schema}", ""]
        for (key, _), members in groups.items():
            table, cs = members[-1]
            total += len(members)
            note = (notes.get((schema, table)) or {}).get("text")
            head = f"**{full(schema, table)}**" if len(members) == 1 else \
                f"**{full(schema, key)}**（{len(members)} 個。例: {table}）"
            body = ", ".join(c["name"] + (f"（{clean(c['comment'])}）" if c.get("comment") else "") for c in cs)
            short = f"- {head}" + (f" {clean(note)}" if note else "")
            lines.append(f"{short}: {body}")
            items.append(dict(table=full(schema, table), key=full(schema, key), short=short, line=lines[-1]))
    if not total:
        sys.exit("table が見つかりません。-s で schema の名前を指定してみてください")
    text = f"# DB {name} の table 一覧\n\n{datetime.date.today()} 時点、{total} 個。形は「table（説明）: 列」。\n" + "\n".join(lines) + "\n"
    path = out / "index.md"
    path.write_text(text, encoding="utf-8")
    (out / "index.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    print(f"{total} 個の table の一覧を作りました")
    return items


# ===== 2. 選んだ table の詳しい説明 =========================================
def show(v):
    if isinstance(v, (bytes, bytearray, memoryview)):
        return "(binary)"
    if isinstance(v, datetime.datetime) and v.time() == datetime.time():
        v = v.date()
    if isinstance(v, float):
        v = f"{v:.6g}"
    s = clean(v)
    return s[:30] + "…" if len(s) > 30 else s


def make_detail(engine, insp, target, out, scan):
    schema, _, table = target.rpartition(".")
    schema = schema or None
    try:
        cs = insp.get_columns(table, schema=schema)
    except sa.exc.NoSuchTableError:
        raise LookupError(f"table がありません: {target}")
    pk = try_(lambda: insp.get_pk_constraint(table, schema=schema), {}).get("constrained_columns") or []
    fks = try_(lambda: insp.get_foreign_keys(table, schema=schema), [])
    index = try_(lambda: insp.get_indexes(table, schema=schema), [])
    fast = {x["column_names"][0] for x in index if x.get("column_names")} | set(pk[:1])
    note = try_(lambda: insp.get_table_comment(table, schema=schema), {}).get("text")
    t = sa.table(table, *[sa.column(c["name"], c["type"]) for c in cs], schema=schema)

    lines = [f"# {target}", ""] + ([clean(note), ""] if note else [])
    with engine.connect() as con:
        rows = con.execute(sa.select(t).limit(ROWS)).all()
        ranges = []
        for c in cs:
            is_date = isinstance(c["type"], (sa.Date, sa.DateTime)) or re.search(r"date|ymd|日付|年月日|基準日", c["name"], re.I)
            if is_date and (scan or c["name"] in fast):
                col = t.c[c["name"]]
                lo = con.execute(sa.select(sa.func.min(col))).scalar()
                hi = con.execute(sa.select(sa.func.max(col))).scalar()
                if lo is not None:
                    ranges.append(f"- {c['name']}: {show(lo)} 〜 {show(hi)}")
        con.rollback()

    if ranges:
        lines += ["期間:", ""] + ranges + [""]
    lines += ["| 列 | 型 | key | 説明 | 値の例 |", "|---|---|---|---|---|"]
    for j, c in enumerate(cs):
        seen = list(dict.fromkeys(show(r[j]) for r in rows if r[j] is not None))
        ex = ", ".join(seen[:EXAMPLES]) + (" …" if len(seen) > EXAMPLES else "")
        if rows and not seen:
            ex = "(全部空)"
        link = [f"→ {full(f['referred_schema'], f['referred_table'])}.{f['referred_columns'][f['constrained_columns'].index(c['name'])]}"
                for f in fks if c["name"] in f["constrained_columns"] and f["referred_columns"]]
        key = " ".join((["PK"] if c["name"] in pk else []) + link)
        lines.append(f"| {c['name']} | {clean(c['type'])} | {key} | {clean(c.get('comment') or '')} | {ex} |")
    lines += ["", f"値の例は、{'全' if len(rows) < ROWS else '最初に取れた'} {len(rows)} 行から。"]
    path = out / (re.sub(r'[\\/:*?"<>|]', "_", target) + ".md")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return "\n".join(lines)


# ===== 3. 打った文字に合わせて、clipboard に入れる ==========================
def find_exact(items, word):
    """table の名前なら、その名前を返す。schema は省いてもよい"""
    raw = word.strip("`'\"[]*").replace("[", "").replace("]", "")
    w = raw.lower()
    for it in items:
        if "#" in it["key"] and re.fullmatch(re.escape(it["key"].lower()).replace(r"\#", r"\d"), w):
            return raw
    hit = [it["table"] for it in items if it["table"].lower() == w] or \
          [it["table"] for it in items if it["table"].lower().rpartition(".")[2] == w]
    return hit[0] if len(hit) == 1 else None


def answer(engine, insp, items, text, out, scan):
    kind = engine.dialect.name
    if not text:
        body = "\n".join(it["line"] for it in items)
        if len(body) > MAX_INDEX:
            body = "\n".join(it["short"] for it in items)
            print("table が多いので、列の名前を省きました。word を打って絞ることもできます")
        send(f"DB（{kind}）の table 一覧です。形は「table 説明: 列」。\n"
             "このあと欲しい data を言うので、ありそうな table を schema.table の形で、空白で区切って答えて。\n\n" + body)
        return
    exact = find_exact(items, text)           # 空白が入った table 名もあるので、まず全体で見る
    names = [exact] if exact else [find_exact(items, w) for w in re.split(r"[\s,、]+", text) if w]
    if not all(names):
        words = text.lower().split()
        hit = [it for it in items if all(w in it["line"].lower() for w in words)]
        if not hit:
            print("見つかりません。別の word を打つか、Enter だけで一覧を chat に渡してください")
            return
        for it in hit[:20]:
            print(" ", it["table"])
        if len(hit) > 20:
            print(f"  ほか {len(hit) - 20} 個")
        if len(hit) > MAX_DETAIL:
            send(f"DB（{kind}）で「{text}」に合う table です。形は「table 説明: 列」。\n\n" + "\n".join(it["line"] for it in hit))
            return
        names = [it["table"] for it in hit]
    found = []
    for name in dict.fromkeys(names):
        try:
            found.append(make_detail(engine, insp, name, out, scan))
        except (LookupError, sa.exc.SQLAlchemyError) as e:
            print(f"読めません: {name}（{getattr(e, 'orig', None) or e}）")
    if found:
        send(f"DB（{kind}）の table の説明です。SQL を書くときに使って。\n\n" + "\n\n".join(found))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("text", nargs="*", help="table の名前か word。なければ、run してから聞く")
    ap.add_argument("-d", "--db", help="db.txt の名前")
    ap.add_argument("-s", "--schema", action="append", help="この schema だけを一覧にして、作り直す（何回でも書ける）")
    ap.add_argument("--scan", action="store_true", help="index のない日付の列も、期間を調べる（大きい table では遅い）")
    a = ap.parse_args()
    dbs = read_dbs()
    name = a.db or next(iter(dbs))
    if not a.db and not a.text and len(dbs) > 1:
        name = input(f"どの DB？ {' / '.join(dbs)}（Enter だけなら {name}）: ").strip() or name
    engine = open_db(dbs, name)
    out = LOCAL / "db" / name
    out.mkdir(parents=True, exist_ok=True)
    cache = out / "index.json"
    insp = sa.inspect(engine)
    if a.schema or not cache.exists():
        print("一覧を作っています…")
        items = make_index(insp, name, out, a.schema)
    else:
        items = json.loads(cache.read_text(encoding="utf-8"))
        print(f"一覧は {datetime.date.fromtimestamp(cache.stat().st_mtime)} のものです（u で作り直し）")
    if a.text:
        return answer(engine, insp, items, " ".join(a.text), out, a.scan)
    while True:
        try:
            text = input("\ntable の名前か word（Enter だけ = 一覧、q = 終わる）: ").strip()
        except (EOFError, KeyboardInterrupt):
            return
        if text.lower() == "q":
            return
        if text.lower() == "u":
            insp = sa.inspect(engine)
            items = make_index(insp, name, out, a.schema)
            continue
        answer(engine, insp, items, text, out, a.scan)


if __name__ == "__main__":
    main()
