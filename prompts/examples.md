# Cline への頼み方の例

copy して、path と中身を自分のものに変えて使う。
どれも形は同じ: **1行目に list の path、2行目から頼むこと**。うまく伝えるこつは、最後の「こつ」。

list（txt）の中身の例:

```
doc_var\analysis.md
doc_var\analysis\20261224\backtest.ipynb
db: mkt:price.daily
```

## 分析（notebook）

新しく作る

```
doc_var\ctx.txt
2020年の VaR 超過を調べる notebook を作って。
知りたいこと: 超過は何回か、いつ固まって起きたか、ボラティリティの上昇と重なるか。
```

今ある notebook を直す

```
doc_var\ctx.txt
doc_var\analysis\20261224\backtest.ipynb を、2021年の data まで伸ばして。
2020年までの結果が変わらないことも確かめて。
```

error を直す

```
doc_var\ctx.txt
doc_var\analysis\20261224\backtest.ipynb の5番目の cell が error になる。原因を調べて直して。
```

結果を確かめる

```
doc_var\ctx.txt
backtest.ipynb の超過回数が合っているか、別の計算方法で確かめて。notebook は変えないで、違いがあれば教えて。
```

## 文章（md）

notebook の結果を文書にする

```
doc_var\ctx.txt
backtest.ipynb の結果をもとに、doc_var\analysis.md に「Backtest」の section を足して。
読む人: model を知らない上司。長さ: 1 page。結論、根拠、限界の順で。
```

文書を直す

```
doc_var\ctx.txt
analysis.md の「前提」の section を、わかりやすく書きなおして。数字と結論は変えないで。
```

文書と code の食い違いを探す

```
doc_var\ctx.txt
analysis.md に書いてある計算方法と、var.py の code が合っているかを比べて。
食い違いを、場所つきで一覧にして。まだ直さないで。
```

slide にする

```
doc_var\ctx.txt
analysis.md から5枚の slide の md を作って、PowerPoint にして。1枚に言いたいことは1つ。
```

## DB（list はなくてもよい）

data を探す

```
日次の株価と、発行済株式数がある table を探して。候補ごとに、期間と、使えそうな理由を教えて。
```

単位や定義を調べる

```
mkt:price.daily の volume の単位が、株か千株かわからない。ほかの data と比べて確かめて、note に残して。
```

## Confluence（list はなくてもよい）

```
うちの VaR の保有期間は何日で、どう決まったのか、Confluence で調べて。根拠の page も付けて。
```

```
doc_var\ctx.txt
analysis.md の「前提」が、Confluence にある今の決まりと合っているか確かめて。食い違いを一覧にして。
```

## こつ

- 作業ではなく、**知りたいこと**を書く（「グラフを作って」より「超過が固まる時期を知りたい」）
- 変えてほしくないものを書く（「数字は変えないで」「まだ直さないで」）
- 大きい仕事は、先に案を出させる:「書く前に、進め方を5行で見せて」
- 違うと思ったら、理由も言う:「超過は > ではなく >= で数える。社内の定義がそうだから」
