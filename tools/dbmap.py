"""db.txt に書いた全部の DB から、欲しい data がある table を探す。結果は clipboard に入る。

使い方: python dbmap.py（VS Code では Ctrl+Alt+D）を run して、聞かれたら次のどれかを打つ。

    Enter だけ             全 table の一覧
    株価                   名前・列・説明に「株価」がある table
    mkt:price.daily        その table の詳しい説明（型・期間・値の例）。mkt は DB の名前で、省いてもよい。
                           空白で区切れば、何個でも書ける
    n mkt:price.daily      その table を chat に解釈させる（説明 + 最初の 20 行 + prompt）
    s                      chat の答え（copy したもの）を渡す。script なら run して結果を clipboard に入れ、
                           note なら保存する
    u                      一覧を DB から作り直す
    q                      終わる

一覧は table の定義だけを読む。詳しい説明は、その table から最大 1000 行を読む。DB に書き込みはしない。
同じ content は utility/local/db/<名前>/ にも残る。
note は utility/local/notes/<名前>/ に入り、次から word での検索と、詳しい説明に使われる。

Cline から使うときは、clipboard の代わりに file に書く:
    python utility/tools/dbmap.py --out utility/local/out/1.md 株価

接続先の書き方は lib/db.py の先頭を見る。
"""
import argparse, contextlib, datetime, io, json, os, re, sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
from clip import paste, send
from db import LOCAL, get_engine, read_dbs
from runner import as_script, run

import sqlalchemy as sa
from sqlalchemy.engine.reflection import ObjectKind

ROWS = 1000      # 例を探すために読む行数
MAX_NOTE = 60    # note がこの行数より長ければ知らせる
SAMPLE = 20      # n のときに渡す行数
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


# ===== シノニム（SQL Server） ===============================================
SYNONYM_SQL = """
SELECT s.name, y.name, y.base_object_name, {cols}
FROM sys.synonyms AS y
JOIN sys.schemas AS s ON s.schema_id = y.schema_id
{apply}
WHERE COALESCE(CAST(OBJECTPROPERTYEX(y.object_id, 'BaseType') AS nvarchar(10)), 'U') IN ('U', 'V')
ORDER BY {order}
"""
DESCRIBE = "OUTER APPLY sys.dm_exec_describe_first_result_set(" \
           "N'SELECT * FROM ' + QUOTENAME(s.name) + N'.' + QUOTENAME(y.name), NULL, 0) AS c"


def synonyms(engine):
    """{(schema, シノニム): (参照先, [(列, 型), ...])} を返す。table と view を指すものだけ"""
    if engine.dialect.name != "mssql":
        return {}
    withcols = SYNONYM_SQL.format(cols="c.name, c.system_type_name", apply=DESCRIBE, order="s.name, y.name, c.column_ordinal")
    nameonly = SYNONYM_SQL.format(cols="NULL, NULL", apply="", order="s.name, y.name")
    for query in (withcols, nameonly):         # 列まで読めない環境では、名前だけにする
        try:
            with engine.connect() as con:
                rows = con.exec_driver_sql(query).all()
            break
        except sa.exc.SQLAlchemyError:
            rows = []
    out = {}
    for schema, syn, base, col, typ in rows:
        cols = out.setdefault((schema, syn), (base, []))[1]
        if col:
            cols.append((col, typ))
    return out


def split_name(base):
    """[db].[schema].[table] を (SQLAlchemy の schema, table) にする。別の server なら None"""
    parts = [m[1].replace("]]", "]") if m[1] is not None else m[2]
             for m in re.finditer(r"(?:^|\.)(?:\[((?:[^\]]|\]\])*)\]|([^.\[\]]*))", base)]
    if len(parts) > 3:
        return None
    db, schema, table = [""] * (3 - len(parts)) + parts
    q = lambda x: f"[{x}]" if "." in x else x
    schema = q(schema or "dbo")
    return (f"{q(db)}.{schema}" if db else schema), table


# ===== 1. 一覧 =============================================================
def make_index(name):
    engine = get_engine(name)
    insp = sa.inspect(engine)
    out = LOCAL / "db" / name
    out.mkdir(parents=True, exist_ok=True)
    default = insp.default_schema_name
    schemas = [s for s in insp.get_schema_names() if not SYSTEM.fullmatch(s)] or [default]
    lines, items, total = [], [], 0
    syns = synonyms(engine)
    schemas += [x for x in dict.fromkeys(k[0] for k in syns) if x not in schemas]
    for schema in schemas:
        cols, notes, tags = {}, {}, {}
        for kind, tag in ((ObjectKind.TABLE, ""), (ObjectKind.ANY_VIEW, "（view）")):
            got = try_(lambda: insp.get_multi_columns(schema=schema, kind=kind), None)
            if got is None:
                print(f"注意: {name} の schema {schema} に、読めないものがありました", file=sys.stderr)
                continue
            cols.update(got)
            tags.update({t: tag for _, t in got})
            notes.update(try_(lambda: insp.get_multi_table_comment(schema=schema, kind=kind), {}))
        for (sch, syn), (base, cs) in syns.items():
            if sch == schema:
                cols[schema, syn] = [dict(name=c) for c, _ in cs]
                tags[syn] = f"（シノニム → {base}）"
        # price_20240101, price_20240102, ... のような table は1行にまとめる
        groups = defaultdict(list)
        for (_, table), cs in sorted(cols.items()):
            key = re.sub(r"\d{4,8}", lambda m: "#" * len(m[0]), table)
            groups[key, re.sub(r"\d{4,8}", "#", tags[table]), tuple(c["name"] for c in cs)].append((table, cs))
        if not groups:
            continue
        lines += ["", f"## {schema}", ""]
        for (key, _, _), members in groups.items():
            table, cs = members[-1]
            total += len(members)
            note = (notes.get((schema, table)) or {}).get("text")
            head = f"**{full(schema, table)}**" if len(members) == 1 else \
                f"**{full(schema, key)}**（{len(members)} 個。例: {table}）"
            body = ", ".join(c["name"] + (f"（{clean(c['comment'])}）" if c.get("comment") else "") for c in cs) or "列は読めません"
            head += tags[table]
            short = f"- {head}" + (f" {clean(note)}" if note else "")
            lines.append(f"{short}: {body}")
            items.append(dict(db=name, table=full(schema, table), key=full(schema, key), short=short, line=lines[-1],
                              base=syns[schema, table][0] if (schema, table) in syns else None))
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


def make_detail(name, target, scan, base=None, sample=0):
    engine = get_engine(name)
    insp = sa.inspect(engine)
    out = LOCAL / "db" / name
    schema, _, table = target.rpartition(".")
    schema = schema or None
    src = (schema, table)                      # 定義を読む相手。シノニムなら参照先
    if base:
        src = split_name(base)
    cs = try_(lambda: insp.get_columns(src[1], schema=src[0]), None) if src else None
    if cs is None and base:                    # 参照先を直接読めなければ、シノニムを通して列を読む
        cs = [dict(name=c, type=typ) for c, typ in synonyms(engine).get((schema, table), (base, []))[1]]
        src = None
    if not cs:
        raise LookupError("列を読めません（table がないか、見る権限がありません）")
    pk, fks, index, note = [], [], [], None
    if src:
        pk = try_(lambda: insp.get_pk_constraint(src[1], schema=src[0]), {}).get("constrained_columns") or []
        fks = try_(lambda: insp.get_foreign_keys(src[1], schema=src[0]), [])
        index = try_(lambda: insp.get_indexes(src[1], schema=src[0]), [])
        note = try_(lambda: insp.get_table_comment(src[1], schema=src[0]), {}).get("text")
    fast = {x["column_names"][0] for x in index if x.get("column_names")} | set(pk[:1])
    t = sa.table(table, *[sa.column(c["name"], None if isinstance(c["type"], str) else c["type"]) for c in cs], schema=schema)

    lines = [f"# {name}:{target}（{engine.dialect.name}）", ""] + ([f"シノニム。参照先: {base}", ""] if base else []) + ([clean(note), ""] if note else [])
    with engine.connect() as con:
        rows = con.execute(sa.select(t).limit(ROWS)).all()
        ranges = []
        for c in cs:
            is_date = isinstance(c["type"], (sa.Date, sa.DateTime)) or re.match(r"date|smalldate", str(c["type"]), re.I) or re.search(r"date|ymd|日付|年月日|基準日", c["name"], re.I)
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
    if sample and rows:
        lines += ["", f"data の最初の {min(sample, len(rows))} 行:", "", "| " + " | ".join(c["name"] for c in cs) + " |",
                  "|" + "---|" * len(cs)]
        lines += ["| " + " | ".join("NULL" if v is None else show(v) for v in row) + " |" for row in rows[:sample]]
    return "\n".join(lines)


# ===== note =================================================================
HEADS = ("## 列", "## 確かめたこと", "## 推測", "## 未確認")


def note_path(it):
    return LOCAL / "notes" / it["db"] / (re.sub(r'[\\/:*?"<>|]', "_", it["key"]) + ".md")


def read_note(it):
    p = note_path(it)
    return p.read_text(encoding="utf-8").strip() if p.exists() else ""


def summary(it):
    """note の「一言で」と「検索用の word」"""
    note = read_note(it)
    got = [re.search(rf"^\W*{k}\W*[:：]\W*(.+)$", note, re.M) for k in ("一言で", "検索用の word")]
    return [m[1].strip() if m else "" for m in got]


def item_of(items, name, table):
    for it in items:
        same = it["table"] == table or "#" in it["key"] and \
            re.fullmatch(re.escape(it["key"]).replace(r"\#", r"\d"), table, re.I)
        if it["db"] == name and same:
            return it


def columns(it):
    return {c.strip().lower() for c in re.sub(r"（[^）]*）", "", it["line"].split(": ", 1)[-1]).split(",")}


def related(items, it, top=8):
    """列の名前が似ている table。珍しい名前が同じほど上に来る"""
    count = defaultdict(int)
    for x in items:
        for c in columns(x):
            count[c] += 1
    mine = columns(it)
    score = [(sum(1 / count[c] for c in mine & columns(x)), x) for x in items if x is not it]
    return [x for v, x in sorted(score, key=lambda p: -p[0])[:top] if v > 0]


def ask_note(items, word, scan):
    hit = find_exact(items, word)
    if len(hit) != 1:
        print("table を1つに決められません。" + (" / ".join(f"{d}:{t}" for d, t in hit) or "word で探してから、出た名前を打ってください"))
        return
    name, table = hit[0]
    it = item_of(items, name, table)
    try:
        text = make_detail(name, table, scan, it.get("base"), SAMPLE)
    except (LookupError, RuntimeError, sa.exc.SQLAlchemyError) as e:
        print(f"読めません: {name}:{table}（{getattr(e, 'orig', None) or e}）")
        return
    if to_file:                                # Cline は prompt を別に読むので、材料と保存先だけ渡す
        p = note_path(it)
        if old := read_note(it):
            text += "\n\n---\n\n前に調べた note:\n\n" + old
            p.with_suffix(".bak").write_text(old + "\n", encoding="utf-8")
        p.parent.mkdir(parents=True, exist_ok=True)
        near = related(items, it)
        if near:
            text += "\n\n---\n\n比べるのに使えそうな table（列の名前が似ているもの）:\n" + by_db(near, "line")
        send(f"{text}\n\n---\n\nnote の1行目: # {name}:{it['key']}\nnote の保存先: {p}")
        return
    own = LOCAL / "note.md"                    # 自分で直した prompt があれば、そちらを使う
    prompts = Path(__file__).resolve().parent.parent / "prompts"
    prompt = (own if own.exists() else prompts / "note.md").read_text(encoding="utf-8").replace("{table}", f"{name}:{it['key']}")
    near = related(items, it)
    if near:
        text += "\n\n---\n\n比べるのに使えそうな table（列の名前が似ているもの）:\n" + by_db(near, "line")
    old = read_note(it)
    if old:
        text += "\n\n---\n\n前に調べた note:\n\n" + old
        prompt += (prompts / "note_update.md").read_text(encoding="utf-8")
    send(text + "\n\n---\n\n" + prompt)
    print("chat に paste してください。答えの code block（script か note）を copy したら、ここで s を打ってください")


def take_answer(items):
    text = paste().replace("\r\n", "\n")
    if any(h in text for h in HEADS):
        return save_note(items, text)
    code = as_script(text)
    if not code:
        print("copy したものが、script でも note でもありません。chat の code block を copy してください")
        return
    done = run(code)
    if done:
        prompt = (Path(__file__).resolve().parent.parent / "prompts" / "check_result.md").read_text(encoding="utf-8")
        send(f"script の結果です（check {done[0]}）。\n\n```\n{done[1]}\n```\n\n{prompt}")
        print("結果を chat に paste してください。次の答えを copy したら、また s を打ってください")


def save_note(items, text):
    m = re.search(r"^(`{3,})\w*\n(# .*?)^\1\s*$", text, re.S | re.M) if not text.lstrip().startswith("# ") else None
    note = (m[2] if m else text[max(text.find("# "), 0):]).strip()
    head = re.match(r"# +(.+)", note)
    title = re.sub(r"（.*", "", head[1]).strip() if head else ""
    it = next((x for x in items if f"{x['db']}:{x['key']}".lower() == title.lower()), None)
    if not it:
        hit = find_exact(items, title) if title else []
        it = item_of(items, *hit[0]) if len(hit) == 1 else None
    if not it:
        print("保存していません。copy したものの1行目が「# DB:table」になっていません")
        return
    lost = [h for h in HEADS if h not in note]
    if lost:
        print(f"保存していません。途中で切れているようです（{'、'.join(lost)} がない）。note 全体を copy してください")
        return
    p = note_path(it)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists():
        p.with_suffix(".bak").write_text(p.read_text(encoding="utf-8"), encoding="utf-8")   # 1つ前を残す
    p.write_text(note + "\n", encoding="utf-8")
    n = len(note.splitlines())
    print(f"保存しました: {p}（{n} 行）\n  {summary(it)[0]}")
    if n > MAX_NOTE:
        print("  少し長いです。「40 行以内にして」と頼んで、もう一度 s で保存すると短くできます")


# ===== 3. 打った文字に合わせて、clipboard に入れる ==========================
to_file = False  # --out のとき True


def load_all(names, fresh=False):
    """全部の DB の一覧を集める。保存したものがあれば、それを使う"""
    items = []
    for name in names:
        cache = LOCAL / "db" / name / "index.json"
        if cache.exists() and not fresh:
            got = json.loads(cache.read_text(encoding="utf-8"))
            if all("base" in it for it in got):    # 前の version の一覧（シノニムなし）なら作り直す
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
        out += ["", f"## DB: {name}", ""] + [it[field] + (f"｜note: {s}" if (s := summary(it)[0]) else "") for it in items if it["db"] == name]
    return "\n".join(out)


def table_text(items, name, table, scan=False, short_note=False):
    """table の詳しい説明に、前の note を付けたもの"""
    it = item_of(items, name, table)
    text = make_detail(name, table, scan, it.get("base"))
    note = summary(it)[0] if short_note else read_note(it)
    return text + (f"\n\n前に調べた note（「推測」は確かではない）:\n\n{note}" if note else "")


def for_context(word):
    """ctx.txt に「db: mkt:price.daily」と書いた行の中身"""
    items = load_all(list(read_dbs()))
    word = re.sub(r"\s*[:：]\s*", ":", word)
    hit = find_exact(items, word)
    if len(hit) != 1:
        sys.exit(f"db: {word} の table を1つに決められません（" + (" / ".join(f"{d}:{t}" for d, t in hit) or "見つかりません") + "）")
    try:
        return table_text(items, *hit[0])
    except (LookupError, RuntimeError, sa.exc.SQLAlchemyError) as e:
        sys.exit(f"db: {word} を読めません（{getattr(e, 'orig', None) or e}）")


def answer(items, text, scan):
    if text.lower() == "s":
        return take_answer(items)
    if text.lower().startswith("n "):
        return ask_note(items, re.sub(r"\s*[:：]\s*", ":", text[2:].strip()), scan)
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
        found = [it for it in items if all(w in " ".join([it["line"], *summary(it)]).lower() for w in words)]
        if not found:
            print("見つかりません。別の word を打つか、Enter だけで一覧を chat に渡してください")
            return
        for it in found[:20]:
            print(f"  {it['db']}:{it['table']}  {summary(it)[0]}".rstrip())
        if len(found) > 20:
            print(f"  ほか {len(found) - 20} 個")
        if len(found) > MAX_DETAIL:
            send(f"「{text}」に合う table です。形は「table 説明: 列」。\n" + by_db(found, "line"))
            return
        hit = [(it["db"], it["table"]) for it in found]
    done = []
    for name, table in dict.fromkeys(hit):
        try:
            done.append(table_text(items, name, table, scan, short_note=len(set(hit)) > 1))   # 何個も出すときは、note は1行だけ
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
    ap.add_argument("--out", type=Path, help="結果を clipboard ではなく、この file に書く（Cline 用）")
    a = ap.parse_args()
    if a.out:
        return write_out(a)
    work(a)


def write_out(a):
    """画面に出るものも error も全部 file に書く。最後の行が「（終わり）」なら完了"""
    global to_file, send
    to_file, send = True, print
    os.environ["UTILITY_NOASK"] = "1"
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("（run 中）\n", encoding="utf-8")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            if a.text and a.text[0].lower() == "s":
                print("s は使えません。note は保存先の file に直接書いてください")
            else:
                work(a)
        except SystemExit as e:
            print(e.code)
        except Exception as e:
            print(f"error: {type(e).__name__}: {e}")
    a.out.write_text(buf.getvalue().strip() + "\n\n（終わり）\n", encoding="utf-8")
    print(a.out)


def work(a):
    names = list(read_dbs())
    for d in a.db or []:
        if d not in names:
            sys.exit(f"db.txt に {d} がありません。あるのは: {', '.join(names)}")
    names = a.db or names
    items = load_all(names)
    if a.text or a.out:
        return answer(items, " ".join(a.text), a.scan)
    print(f"{len(set(it['db'] for it in items))} 個の DB、{len(items)} 種類の table から探します")
    while True:
        try:
            text = input("\ntable の名前か word（Enter = 一覧、n 名前 = 解釈させる、s = 答えを渡す、u = 作り直す、q = 終わる）: ").strip()
        except (EOFError, KeyboardInterrupt):
            return
        if text.lower() == "q":
            return
        if text.lower() == "u":
            items = load_all(names, fresh=True) or items
        else:
            answer(items, text, a.scan)


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    main()
