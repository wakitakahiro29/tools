"""DB につなぐ。notebook や自分の code から import して使う。

    import sys; sys.path.append("../utility/lib")   # notebook から見た lib の場所
    from db import get_engine
    engine = get_engine("risk")               # db.txt の名前。なければ最初の行

接続先は、utility/local/db.txt に「名前 = URL」で書く。例:
    risk = mssql+pyodbc://SERVER/DATABASE?driver=ODBC+Driver+17+for+SQL+Server&trusted_connection=yes
    mkt  = oracle+oracledb://USER:{password}@HOST:1521/?service_name=NAME
{password} と書いた所は、最初の1回だけ聞く。Windows の資格情報マネージャーに保存し、file には書かない。
"""
import getpass, os, re, sys
from pathlib import Path

try:
    import sqlalchemy as sa
except ImportError:
    sys.exit("次を run してください: python -m pip install \"sqlalchemy>=2\"")

LOCAL = Path(__file__).resolve().parent.parent / "local"
_engines = {}


def get_engine(name=None):
    """SQLAlchemy の engine を返す。2回目からは同じ engine を使い回す"""
    try:
        dbs = read_dbs()
        name = name or next(iter(dbs))
        if name not in _engines:
            _engines[name] = open_db(dbs, name)
    except SystemExit as e:
        raise RuntimeError(e.code) from None
    return _engines[name]


def vault():
    """Windows の「資格情報マネージャー」。keyring がなければ None"""
    try:
        import keyring
        keyring.get_password("tools-dbmap", "test")
        return keyring
    except Exception:
        return None


WRITE = re.compile(r"\b(insert|update|delete|drop|truncate|alter|create|merge|exec|execute|grant|revoke|into)\b", re.I)


def only_select(conn, cursor, statement, *rest):
    """chat が書いた script からは、書き込みの SQL を止める"""
    plain = re.sub(r"'(?:[^']|'')*'|\"[^\"]*\"|\[[^\]]*\]|--[^\n]*|/\*.*?\*/", " ", statement, flags=re.S)
    m = WRITE.search(plain)
    if m:
        raise PermissionError(f"SELECT だけが使えます（{m[0]} が入っていました）")


def connect(name, url):
    store = saved = password = None
    if "{password}" in url:
        from urllib.parse import quote_plus
        store = vault()
        saved = store.get_password("tools-dbmap", name) if store else None
        if not saved and os.environ.get("UTILITY_NOASK"):
            sys.exit(f"{name} の password が保存されていません。人が Ctrl+Alt+D で1回つないでから、もう一度 run してください")
        password = saved or getpass.getpass(f"{name} の password（打っても画面には出ません）: ")
        url = url.replace("{password}", quote_plus(password))
    try:
        engine = sa.create_engine(url)
        if os.environ.get("UTILITY_READONLY"):
            sa.event.listen(engine, "before_cursor_execute", only_select)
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
