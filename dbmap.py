"""DB に何が入っているかの地図を Markdown で作る。

1. python dbmap.py                      全 table の一覧（tools/local/db/<名前>/index.md）
2. python dbmap.py price.daily fx.rate  選んだ table の詳しい説明（tools/local/db/<名前>/price.daily.md）

1 は table の定義だけを読むので、data には触らない。
2 は選んだ table から最大 1000 行を読む。どちらも DB に書き込みはしない。

接続先は、tools/local/db.txt に「名前 = URL」で書く。例:
    risk = mssql+pyodbc://SERVER/DATABASE?driver=ODBC+Driver+17+for+SQL+Server&trusted_connection=yes
    mkt  = oracle+oracledb://USER:{password}@HOST:1521/?service_name=NAME
{password} と書いた所は、run するときに聞く（file には残らない）。
"""
import argparse, datetime, getpass, re, sys
from collections import defaultdict
from pathlib import Path

try:
    import sqlalchemy as sa
    from sqlalchemy.engine.reflection import ObjectKind
except ImportError:
    sys.exit("次を run してください: python -m pip install \"sqlalchemy>=2\"")

LOCAL = Path(__file__).resolve().parent / "local"
ROWS = 1000      # 例を探すために読む行数
EXAMPLES = 5     # 列ごとに見せる値の数
SYSTEM = re.compile(  # DB が自分で使う schema
    r"information_schema|pg_.*|sys|guest|db_.*|mysql|performance_schema|system|xdb|ctxsys|mdsys|ordsys|orddata|"
    r"outln|dbsnmp|wmsys|olapsys|lbacsys|dvsys|dvf|audsys|gsmadmin_internal|ojvmsys|appqossys|dbsfwuser|remote_scheduler_agent",
    re.I)


def connect(name, url):
    if "{password}" in url:
        from urllib.parse import quote_plus
        url = url.replace("{password}", quote_plus(getpass.getpass(f"{name} の password: ")))
    try:
        engine = sa.create_engine(url)
        engine.connect().close()
        return engine
    except ImportError as e:
        sys.exit(f"{name} につなぐには、次を run してください: python -m pip install {e.name}")
    except Exception as e:
        sys.exit(f"{name} につながりません: {getattr(e, 'orig', None) or type(e).__name__}")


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
    lines, total = [], 0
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
            lines.append(f"- {head}" + (f" {clean(note)}" if note else "") + f": {body}")
    if not total:
        sys.exit("table が見つかりません。-s で schema の名前を指定してみてください")
    text = f"# DB {name} の table 一覧\n\n{datetime.date.today()} 時点、{total} 個。形は「table（説明）: 列」。\n" + "\n".join(lines) + "\n"
    path = out / "index.md"
    path.write_text(text, encoding="utf-8")
    print(f"{path}（{total} tables、{len(text)} 文字）")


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
        sys.exit(f"table がありません: {target}（index.md の名前をそのまま書いてください）")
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
    print(path)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tables", nargs="*", help="詳しく見る table（schema.table）。なければ一覧を作る")
    ap.add_argument("-d", "--db", help="db.txt の名前（なければ最初の行）")
    ap.add_argument("-s", "--schema", action="append", help="この schema だけ一覧にする（何回でも書ける）")
    ap.add_argument("--scan", action="store_true", help="index のない日付の列も、期間を調べる（大きい table では遅い）")
    a = ap.parse_args()
    conf = LOCAL / "db.txt"
    LOCAL.mkdir(exist_ok=True)
    if not conf.exists():
        sys.exit(f"{LOCAL} に db.txt がありません。書き方:\n" + __doc__.split("例:")[1])
    dbs = {}
    for line in conf.read_text(encoding="utf-8-sig").splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            k, _, v = line.partition("=")
            dbs[k.strip()] = v.strip()
    name = a.db or next(iter(dbs), None)
    if name not in dbs:
        sys.exit(f"db.txt に {name} がありません。あるのは: {', '.join(dbs)}")
    engine = connect(name, dbs[name])
    insp = sa.inspect(engine)
    out = LOCAL / "db" / name
    out.mkdir(parents=True, exist_ok=True)
    if a.tables:
        for t in a.tables:
            make_detail(engine, insp, t, out, a.scan)
    else:
        make_index(insp, name, out, a.schema)


if __name__ == "__main__":
    main()
