"""db.txt に書いた全部の DB から、欲しい data がある table を探す。結果は clipboard に入る。

使い方: python dbmap.py（VS Code では Ctrl+Alt+D）を run して、聞かれたら次のどれかを打つ。

    Enter だけ             全 table の一覧
    株価                   名前・列・説明に「株価」がある table
    mkt:price.daily        その table の詳しい説明（型・期間・値の例）。mkt は DB の名前で、省いてもよい。
                           空白で区切れば、何個でも書ける
    u                      一覧を DB から作り直す
    q                      終わる

一覧は table の定義だけを読む。詳しい説明は、その table から最大 1000 行を読む。DB に書き込みはしない。
同じ content は utility/local/db/<名前>/ にも残る。

接続先の書き方は lib/db.py の先頭を見る。
"""
import argparse, datetime, json, re, sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
from clip import send
from db import LOCAL, get_engine, read_dbs

import sqlalchemy as sa
from sqlalchemy.engine.reflection import ObjectKind

ROWS = 1000      # 例を探すために読む行数
EXAMPLES = 5     # 列ごとに見せる値の数
MAX_DETAIL = 5   # word で見つかった table がこの数までなら、詳しい説明を出す
MAX_INDEX = 60000  # 一覧がこの文字数より長ければ、列の名前を省く
SYSTEM = re.compile(  # DB が自分で使う schema
    r"information_schema|pg_.*|sys|guest|db_.*|mysql|performance_schema|system|xdb|ctxsys|mdsys|ordsys|orddata|"
    r"outln|dbsnmp|wmsys|olapsys|lbacsys|dvsys|dvf|audsys|gsmadmin_internal|ojvmsys|appqossys|dbsfwuser|remote_scheduler_agent",
    re.I)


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
def make_index(name):
    engine = get_engine(name)
    insp = sa.inspect(engine)
    out = LOCAL / "db" / name
    out.mkdir(parents=True, exist_ok=True)
    default = insp.default_schema_name
    schemas = [s for s in insp.get_schema_names() if not SYSTEM.fullmatch(s)] or [default]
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
            items.append(dict(db=name, table=full(schema, table), key=full(schema, key), short=short, line=lines[-1]))
    if not total:
        raise RuntimeError("table が見つかりません。見る権限がないかもしれません")
    text = f"# DB {name} の table 一覧\n\n{datetime.date.today()} 時点、{total} 個。形は「table（説明）: 列」。\n" + "\n".join(lines) + "\n"
    path = out / "index.md"
    path.write_text(text, encoding="utf-8")
    (out / "index.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    print(f"  {name}: {total} 個の table")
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


def make_detail(name, target, scan):
    engine = get_engine(name)
    insp = sa.inspect(engine)
    out = LOCAL / "db" / name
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

    lines = [f"# {name}:{target}（{engine.dialect.name}）", ""] + ([clean(note), ""] if note else [])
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
def load_all(names, fresh=False):
    """全部の DB の一覧を集める。保存したものがあれば、それを使う"""
    items = []
    for name in names:
        cache = LOCAL / "db" / name / "index.json"
        if cache.exists() and not fresh:
            got = json.loads(cache.read_text(encoding="utf-8"))
            items += [{**it, "db": name} for it in got]
            continue
        try:
            items += make_index(name)
        except (RuntimeError, sa.exc.SQLAlchemyError) as e:   # 1つがだめでも、ほかの DB は探す
            print(f"  {name}: 読めないので飛ばします。{getattr(e, 'orig', None) or e}")
    return items


def find_exact(items, word):
    """table の名前なら、(DB, table) の list を返す。DB と schema は省いてもよい"""
    raw = re.sub(r"[\[\]`'\"*]", "", word)
    only, _, raw = raw.rpartition(":")
    w = raw.lower()
    hit = []
    for test in (lambda t: t == w, lambda t: t.rpartition(".")[2] == w):
        for it in items:
            if only and it["db"].lower() != only.lower():
                continue
            if test(it["table"].lower()):
                hit.append((it["db"], it["table"]))
            elif "#" in it["key"] and re.fullmatch(re.escape(it["key"].lower()).replace(r"\#", r"\d"), w):
                hit.append((it["db"], raw))
        if hit:
            return list(dict.fromkeys(hit))
    return []


def by_db(items, field):
    out = []
    for name in dict.fromkeys(it["db"] for it in items):
        out += ["", f"## DB: {name}", ""] + [it[field] for it in items if it["db"] == name]
    return "\n".join(out)


def answer(items, text, scan):
    if not text:
        body = by_db(items, "line")
        if len(body) > MAX_INDEX:
            body = by_db(items, "short")
            print("table が多いので、列の名前を省きました。word を打って絞ることもできます")
        send("DB の table 一覧です。形は「table 説明: 列」。\n"
             "このあと欲しい data を言うので、ありそうな table を DB:schema.table の形で、空白で区切って答えて。\n" + body)
        return
    text = re.sub(r"\s*[:：]\s*", ":", text)
    hit = find_exact(items, text)             # 空白が入った table 名もあるので、まず全体で見る
    if not hit:
        each = [find_exact(items, w) for w in re.split(r"[\s,、]+", text) if w]
        hit = [h for hs in each for h in hs] if all(each) else []
    if not hit:
        words = text.lower().split()
        found = [it for it in items if all(w in it["line"].lower() for w in words)]
        if not found:
            print("見つかりません。別の word を打つか、Enter だけで一覧を chat に渡してください")
            return
        for it in found[:20]:
            print(f"  {it['db']}:{it['table']}")
        if len(found) > 20:
            print(f"  ほか {len(found) - 20} 個")
        if len(found) > MAX_DETAIL:
            send(f"「{text}」に合う table です。形は「table 説明: 列」。\n" + by_db(found, "line"))
            return
        hit = [(it["db"], it["table"]) for it in found]
    done = []
    for name, table in dict.fromkeys(hit):
        try:
            done.append(make_detail(name, table, scan))
        except (LookupError, RuntimeError, sa.exc.SQLAlchemyError) as e:
            print(f"読めません: {name}:{table}（{getattr(e, 'orig', None) or e}）")
    if done:
        send("DB の table の説明です。題名は「DB:table（DB の種類）」。SQL を書くときに使って。\n"
             "Python では get_engine(\"DB\") で、その DB の engine が取れる。\n\n" + "\n\n".join(done))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("text", nargs="*", help="table の名前か word。なければ、run してから聞く")
    ap.add_argument("-d", "--db", action="append", help="この DB だけを探す（何回でも書ける）")
    ap.add_argument("--scan", action="store_true", help="index のない日付の列も、期間を調べる（大きい table では遅い）")
    a = ap.parse_args()
    names = list(read_dbs())
    for d in a.db or []:
        if d not in names:
            sys.exit(f"db.txt に {d} がありません。あるのは: {', '.join(names)}")
    names = a.db or names
    items = load_all(names)
    if a.text:
        return answer(items, " ".join(a.text), a.scan)
    print(f"{len(set(it['db'] for it in items))} 個の DB、{len(items)} 種類の table から探します")
    while True:
        try:
            text = input("\ntable の名前か word（Enter だけ = 一覧、u = 一覧を作り直す、q = 終わる）: ").strip()
        except (EOFError, KeyboardInterrupt):
            return
        if text.lower() == "q":
            return
        if text.lower() == "u":
            items = load_all(names, fresh=True) or items
        else:
            answer(items, text, a.scan)


if __name__ == "__main__":
    main()
