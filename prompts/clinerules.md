# この project の決まり

## 場所

- model ごとに folder がある。中心は分析文書（md、notebook）
- `<model>/status.md`: その model の今の状態。**仕事を始める前に必ず読む**
- `<model>/ctx.txt`: 別の chat に渡す file の list
- `utility/`: 共通の tool。`utility/tools/` の code は、頼まれない限り変えない
- `utility/local/notes/<DB>/<table>.md`: DB の table の note。table を使う前に、あれば読む

## terminal

terminal に出た文字は、あなたには読めない。結果が要る command は file に書かせて、その file を読む。
utility の tool は `--out` で file に書く。最後の行が「（終わり）」なら完了。まだなら少し待って読みなおす。
出力の file には毎回新しい名前を付ける。

## 頼まれたら、先に手順を読む

| 頼まれること | 読む file |
|---|---|
| DB の table を探す、単位や定義を調べる、note を書く | `utility/prompts/cline_db.md` |
| chat に渡す context を作る、chat の答えを取り込む、status を直す | `utility/prompts/cline_ctx.md` |

md から PowerPoint を作るときは `{python} utility/tools/md2pptx.py <md>` を run する。同じ folder に pptx ができる。

手順の中の `PYTHON` は、`{python}` に読みかえて run する。

## してはいけないこと

- DB への書き込み。DB を使う script は、必ず `utility/tools/check.py` で run する
- `utility/local/db.txt` を読むこと、password を聞くこと
- project の root に新しい file を作ること。途中の file は `utility/local/out/` に置く

## 書き方

日本語で、結論を先に、短く書く。確かめたことと推測を分ける。
