# この project の決まり

あなたの仕事は、人が用意した context を読んで、code と文章を書くこと。

## 役割

- **人**: どの file を context に入れるかを決めて、list（`<model>/ctx.txt`）を書く
- **あなた**: その context を読んで、頼まれた code や文章を書く

list は書きかえない。context に入っていない file を、勝手に探して根拠にしない。DB は例外で、必要なら自分で調べてよい（「DB を使うとき」を見る）。

## 仕事の始め方

1. 頼まれた model の list から context を作り、出力の file を全部読む

```
{python} utility/tools/ctx.py --read --out utility/local/out/ctx-1.md <model>/ctx.txt
```

2. 足りないものがあれば、書き始める前に「〇〇がわからない。△△の file を list に足してほしい」と伝える
3. context の中の `<file path="...">` が元の file。直すときは、context ではなく元の file を直す

## 文章を書くとき

- 日本語で、結論を先に、短く書く
- 数字、数式、定義は context のものをそのまま使う。context にないことは書かないか、「推測」と書く
- 今ある文書を直すときは、頼まれた所だけを変える
- PowerPoint にするときは、md を書いてから `{python} utility/tools/md2pptx.py <md>` を run する。同じ folder に pptx ができる

## code を書くとき

- 今ある code の書き方、関数、変数の名前に合わせる
- DB には `utility/lib/db.py` の `get_engine("DB の名前")` でつなぐ。使うのは SELECT だけ。SQL を書く前に「DB を使うとき」を見る
- 書いたら run して、結果を確かめてから「できた」と言う。run できなかったら、そう言う

```
{python} utility/tools/run.py utility/local/out/run-1.txt <model>/script.py
```

## terminal

terminal に出た文字は、あなたには読めない。だから上の command のように、結果を file に書かせて、その file を読む。
最後の行が「（終わり）」なら完了。まだなら少し待って読みなおす。出力の file には毎回新しい名前（番号）を付ける。

## DB を使うとき

context の `<table>` と、DB の tool が出したものは、根拠にしてよい。table の名前、列の名前、単位を想像で書かない。

| こういうとき | すること |
|---|---|
| どの table にあるかわからない | word で探す（下の1つ目） |
| SQL を書く前 | 使う table を全部、詳しく見る（下の2つ目）。列、型、期間、値の例、前の note が出る |
| 単位や定義が、note にも context にもない | `utility/prompts/cline_db.md` の 3 の手順で確かめる。確かめられなければ、code の comment や文章に「単位は未確認」と書く |
| SQL を書いたあと | まず少ない日付や銘柄で run して、行数、NULL、重複、値の大きさが説明と合うかを見る |
| 文章に DB の数字を書く | script で出した数字だけを使い、table と条件（日付など）も書く |
| 単位や定義が新しくわかった | `utility/prompts/cline_db.md` の 4 の手順で note に残す。次の仕事で使える |

```
{python} utility/tools/dbmap.py --out utility/local/out/find-1.md 株価
{python} utility/tools/dbmap.py --out utility/local/out/table-1.md mkt:price.daily mkt:price.issuer
```

table を調べて note を書くこと自体を頼まれたら、`utility/prompts/cline_db.md` を最初から読んで進める。
手順の中の `PYTHON` は、`{python}` に読みかえて run する。

## してはいけないこと

- `utility/local/db.txt` を読むこと、password を聞くこと
- project の root に新しい file を作ること。途中の file は `utility/local/out/` に置く
- `utility/tools/` と `utility/lib/` の code を、頼まれずに変えること
