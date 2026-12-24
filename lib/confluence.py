"""Confluence の page を探して読む。REST API を使い、読むだけで書き込みはしない。

接続先は utility/local/confluence.txt（setup.py が書く）:
    url = https://confluence.会社/          Data Center（社内の server）。personal access token を使う
    url = https://会社.atlassian.net/wiki   Cloud。user（mail address）と API token を使う
token は Windows の資格情報マネージャーに入れ、file には書かない。見えるのは、自分が見られる page だけ。
"""
import base64, getpass, json, os, re, subprocess, sys, urllib.error, urllib.request
from pathlib import Path
from urllib.parse import parse_qs, unquote_plus, urlencode, urljoin, urlparse

LOCAL = Path(__file__).resolve().parent.parent / "local"
CONF = LOCAL / "confluence.txt"
SERVICE = "tools-confluence"
MAX_PAGE = 40000     # 1 page から読む文字数
HITS = 15            # 検索で出す数


class ConfluenceError(Exception):
    pass


class SameHost(urllib.request.HTTPRedirectHandler):
    """別の server（login 画面など）に飛ばされたら止める。token をよそに送らないため"""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlparse(newurl).netloc != urlparse(req.full_url).netloc:
            raise ConfluenceError(f"login 画面に飛ばされました（{urlparse(newurl).netloc}）。token が使えないか、API が SSO の奥にあります")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Confluence:
    def __init__(self, url, user, token):
        self.url, self.user, self.token = url.rstrip("/"), user, token
        self.open = urllib.request.build_opener(SameHost()).open    # 証明書と proxy は Windows の設定を使う

    def get(self, path, **params):
        url = self.url + path + ("?" + urlencode(params) if params else "")
        if self.user:
            auth = "Basic " + base64.b64encode(f"{self.user}:{self.token}".encode()).decode()
        else:
            auth = "Bearer " + self.token
        req = urllib.request.Request(url, headers={"Authorization": auth, "Accept": "application/json"})
        try:
            with self.open(req, timeout=60) as r:
                body, kind = r.read(), r.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise ConfluenceError("token が使えません（間違いか、期限切れ）。setup.py で入れ直してください")
            err = ConfluenceError({403: "見る権限がないか、API が止められています（403）", 404: "見つかりません（404）。URL が違うか、見る権限がありません",
                                   429: "短い間に送りすぎました（429）。少し待ってください"}.get(e.code, f"server の error（{e.code}）"))
            err.code = e.code
            raise err
        except (urllib.error.URLError, TimeoutError) as e:
            raise ConfluenceError(f"つながりません: {getattr(e, 'reason', e)}")
        if "json" not in kind:
            raise ConfluenceError("API ではなく画面が返ってきました。URL が違うか、token が使えていません")
        return json.loads(body)

    # --- 探す ---
    def search(self, words, space=None):
        """全部の word が入っている page を、合う順に返す"""
        q = lambda w: '"' + w.replace("\\", " ").replace('"', " ") + '"'
        cql = "type in (page, blogpost) AND " + " AND ".join(f"(title ~ {q(w)} OR text ~ {q(w)})" for w in words)
        if space:
            cql += f" AND space = {q(space)}"
        out = []
        for r in self.get("/rest/api/search", cql=cql, limit=HITS).get("results", []):
            c = r.get("content") or {}
            plain = lambda s: re.sub(r"\s+", " ", re.sub(r"@@@(end)?hl@@@", "", s or "")).strip()
            out.append(dict(id=c.get("id"), title=plain(r.get("title") or c.get("title")), excerpt=plain(r.get("excerpt")),
                            space=(r.get("resultGlobalContainer") or {}).get("title", ""),
                            date=(r.get("lastModified") or "")[:10], url=self.url + (r.get("url") or "")))
        return out

    # --- 読む ---
    def page_id(self, ref):
        """id か URL から page の id を出す"""
        ref = ref.strip()
        if ref.isdigit():
            return ref
        u = urlparse(ref)
        if u.netloc and u.netloc != urlparse(self.url).netloc:
            raise ConfluenceError(f"Confluence の URL ではありません: {ref}")
        pid = parse_qs(u.query).get("pageId", [None])[0]
        m = re.search(r"/pages/(?:edit-v2/)?(\d+)", u.path)
        if pid or m:
            return pid or m[1]
        m = re.search(r"/display/([^/]+)/([^/]+)", u.path)
        if m:
            got = self.get("/rest/api/content", spaceKey=unquote_plus(m[1]), title=unquote_plus(m[2])).get("results")
            if got:
                return got[0]["id"]
            raise ConfluenceError(f"見つかりません: {ref}")
        raise ConfluenceError(f"page の id を読めない URL です。page を開いたときの長い URL か、id を使ってください: {ref}")

    def page(self, ref):
        """page を Markdown にする"""
        pid = self.page_id(ref)
        try:
            p = self.get(f"/rest/api/content/{pid}", expand="body.view,version,space,ancestors")
            space, date = (p.get("space") or {}).get("name", ""), ((p.get("version") or {}).get("when") or "")[:10]
            place = " > ".join([space] + [a.get("title", "") for a in p.get("ancestors") or []])
        except ConfluenceError as e:
            if not self.user or getattr(e, "code", 0) not in (404, 410):
                raise
            p = self.get(f"/api/v2/pages/{pid}", **{"body-format": "view"})      # Cloud の新しい API
            place, date = "", ((p.get("version") or {}).get("createdAt") or "")[:10]
        url = self.url + (p.get("_links") or {}).get("webui", f"/pages/viewpage.action?pageId={pid}")
        text = to_markdown((p.get("body") or {}).get("view", {}).get("value", ""), self.url)
        if len(text) > MAX_PAGE:
            text = text[:MAX_PAGE] + f"\n\n…（長いので、全 {len(text)} 文字のうち最初の {MAX_PAGE} 文字だけ）"
        return f"# {p.get('title', '')}\n\n場所: {place}\n更新日: {date}\nURL: {url}\n\n{text}"


def to_markdown(html, base):
    if not html.strip():
        return "（本文なし）"
    from lxml import html as L
    from md_common import find_pandoc
    root = L.fragment_fromstring(html, create_parent="div")
    for e in list(root.iter("script", "style", "colgroup")):
        e.drop_tree()
    for e in list(root.iter("img")):
        e.tag, e.text = "span", f"[画像 {e.get('data-linked-resource-default-alias') or e.get('alt') or ''}]".replace(" ]", "]")
    for cell in root.iter("td", "th"):         # cell の中の <p> を外すと、普通の表として読める
        kids = [k for k in cell if k.tag == "p"]
        for n, p in enumerate(kids):
            if n < len(kids) - 1:
                p.append(L.Element("br"))
            p.drop_tag()
        for b in list(cell.iter("br")):        # 表の中の改行は / にする
            b.tail = " / " + (b.tail or "")
            b.drop_tag()
    for e in root.iter():
        if isinstance(e.tag, str):
            keep = {k: e.get(k) for k in ("href", "colspan", "rowspan") if e.get(k)}
            e.attrib.clear()
            if "href" in keep:
                keep["href"] = urljoin(base + "/", keep["href"])
            e.attrib.update(keep)
    for e in list(root.iter("span", "div")):
        if e is not root and e.tag == "span":
            e.drop_tag()
    r = subprocess.run([find_pandoc(), "-f", "html-native_divs-native_spans", "-t", "gfm", "--wrap=none"],
                       input=L.tostring(root, encoding="utf-8"), capture_output=True)
    if r.returncode:
        raise ConfluenceError("本文を Markdown にできません: " + r.stderr.decode("utf-8", "replace")[:300])
    return re.sub(r"\n{3,}", "\n\n", r.stdout.decode("utf-8").replace("\r\n", "\n")).strip()


# ===== 設定 =================================================================
def vault():
    try:
        import keyring
        keyring.get_password(SERVICE, "test")
        return keyring
    except Exception:
        return None


def connect(ask=True):
    if not CONF.exists():
        raise ConfluenceError("Confluence の設定がありません。人が python utility/setup.py を run して、URL と token を入れてください")
    conf = dict((k.strip(), v.strip()) for k, _, v in (l.partition("=") for l in CONF.read_text(encoding="utf-8-sig").splitlines()) if v.strip())
    store = vault()
    token = store.get_password(SERVICE, conf["url"]) if store else None
    if not token:
        if os.environ.get("UTILITY_NOASK") or not ask:
            raise ConfluenceError("token が保存されていません。人が python utility/setup.py を run して入れてください")
        token = getpass.getpass("Confluence の token（打っても画面には出ません）: ").strip()
    return Confluence(conf["url"], conf.get("user", ""), token)


def configure():
    """setup.py から呼ぶ。聞いて、つながるか試して、保存する"""
    LOCAL.mkdir(exist_ok=True)
    now = CONF.read_text(encoding="utf-8-sig").strip().replace("\n", "、") if CONF.exists() else "なし"
    print(f"  今の設定: {now}")
    url = input("  Confluence の URL（top page のもの。Enter だけ = 変えない・使わない）: ").strip()
    if not url:
        return
    if not re.match(r"https?://", url):
        print("  https:// から書いてください")
        return
    u = urlparse(url)
    cloud = u.netloc.endswith(".atlassian.net")
    path = "/wiki" if cloud else re.split(r"/(?:display|pages|spaces|dashboard|index|login|homepage|rest|x)\b", u.path)[0].rstrip("/")
    url = f"{u.scheme}://{u.netloc}{path}"
    user = input("  mail address（Cloud の login に使うもの）: ").strip() if cloud else ""
    print("  token の作り方: " + ("https://id.atlassian.com/manage-profile/security/api-tokens" if cloud
                                  else "Confluence の右上の自分の icon → Settings（設定）→ Personal Access Tokens"))
    token = getpass.getpass("  token（打っても画面には出ません。右 click で paste できます）: ").strip()
    try:
        Confluence(url, user, token).get("/rest/api/search", cql="type = page", limit=1)
    except ConfluenceError as e:
        print(f"  {e}\n  保存していません。もう一度 setup.py を run してください")
        return
    CONF.write_text(f"url = {url}\n" + (f"user = {user}\n" if user else ""), encoding="utf-8")
    store = vault()
    if store:
        store.set_password(SERVICE, url, token)
        print("  つながりました。token は Windows の資格情報マネージャーに保存しました")
    else:
        print("  つながりましたが、keyring がないので token は保存していません")
