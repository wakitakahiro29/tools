# 環境

- terminal の出力はあなたに届かない。下の command は結果を file に書くので、それを読む。最後の行が「（終わり）」なら完了
- 出力の file は `utility/local/out/` に、毎回新しい番号で作る。途中の file もここに置く

# folder

- `doc*/`: model ごとの folder。直下の md が文書
- `doc*/analysis/YYYYMMDD/`: その日の分析 notebook。新しい notebook は、今日の日付の folder に作る
- `doc*/asset/`: 完成品。頼まれたときだけ変える

# command（project の root で run）

```
# context を作る（Word・Excel・PDF・notebook も Markdown になる）
{python} utility/tools/ctx.py --read --out utility/local/out/ctx-1.md <list の path>

# script を run する
{python} utility/tools/run.py utility/local/out/run-1.txt <script の path>

# notebook: open で utility/local/nb/ に .py ができる。それに cell（# %%）を書き足す
# step = 新しい cell と変えた cell だけ run（変数は残る） / run = 変数を消して上から全部
{python} utility/tools/nb.py open <notebook の path> utility/local/out/nb-1.txt
{python} utility/tools/nb.py step <notebook の path> utility/local/out/nb-2.txt
{python} utility/tools/nb.py run <notebook の path> utility/local/out/nb-3.txt

# DB: word で table を探す / 列・期間・値の例・前の note を見る
{python} utility/tools/dbmap.py --out utility/local/out/db-1.md 株価
{python} utility/tools/dbmap.py --out utility/local/out/db-2.md mkt:price.daily

# Confluence（社内の knowledge）を探す / page を読む
{python} utility/tools/confluence_search.py --out utility/local/out/cf-1.md VaR 保有期間
{python} utility/tools/confluence_search.py --out utility/local/out/cf-2.md --page <id か URL>

# md から PowerPoint / Word を作る（同じ folder にできる。mermaid は画像になる）
{python} utility/tools/md_to_pptx.py <md>
{python} utility/tools/md_to_docx.py <md> -t <template の名前>
```

# 進め方

- session の始めに、人が list（txt）の path を渡す。list は、読むべき file を人が選んだもの。まず context を作って、できた file を全部読む
- ほかの file が要るときは、自分で探さず、list に足すよう頼む。DB と Confluence は自由に調べてよい
- DB の列名や説明だけでは、単位と定義が決まらないことが多い。note になければ、`utility/prompts/cline_db.md` の方法で data から確かめ、note に残す
- 社内の決まり、用語、過去の経緯は、想像せず Confluence で調べる。質問に答えるときは `utility/prompts/cline_confluence.md` の手順で

# code

- 分析は notebook に書く。`.ipynb` は直接書かず、必ず `nb.py` を通す。新しい notebook も open から始める
- notebook は一度に全部書かない。cell を1つ足して step し、結果を見てから次の cell を決める。できあがったら run で上から通す
- DB: `from db import get_engine`（`utility/lib/db.py`）、`get_engine("mkt")`。SELECT だけが通る

# 文章

- 日本語、結論が先。言葉は平易に、同じものは同じ言葉で呼ぶ
- context、DB、Confluence で確かめられないことには「推測」と付ける
