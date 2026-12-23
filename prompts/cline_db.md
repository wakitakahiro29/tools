# DB の table を調べる手順（Cline 用）

あなたは terminal の command を run できるが、terminal に出た文字は読めない。
だから結果は必ず file に書かせて、その file を読む。command は project の root で run する。

## 結果の読み方

- 出力の file には、毎回新しい名前を付ける（前の結果と間違えないため）
- 最後の行が「（終わり）」なら完了。file がない、または「（run 中）」なら、少し待って読みなおす
- 5回読みなおしても終わらなければ、止めて人に聞く

## 1. table を探す

```
PYTHON utility/tools/dbmap.py --out utility/local/out/find-1.md 株価
```

word に合う table が出る。word を書かなければ、全部の table の一覧が出る。

## 2. table の材料を集める

```
PYTHON utility/tools/dbmap.py --out utility/local/out/price_daily-1.md n mkt:price.daily
```

列、期間、値の例、最初の 20 行、前の note、比べられそうな table、note の保存先が出る。

## 3. 単位と定義を確かめる

1. `utility/prompts/note.md` の「絞り込み方の例」と「script の決まり」を読む
2. script を `utility/local/checks/price_daily-1.py` のような名前で書く。番号は、まだない番号にする
3. 必ず次の形で run する。script を直接 `python` で run しない

```
PYTHON utility/tools/check.py utility/local/checks/price_daily-1.py
```

4. 隣にできる `price_daily-1.txt` を読む
5. まだ決まらなければ、新しい番号の script を書いて繰り返す。5回試しても決まらなければ、決まらないまま 4 に進む

## 4. note を書く

`utility/prompts/note.md` の「守ること」とその下の形で、2 に出た保存先の file に書く。code block の囲みは要らない。
前の note があれば、足すだけにせず、まとめ直して 40 行以内にする。
「確かめたこと」の根拠には、script の名前（例: check price_daily-1）も書く。

最後に、わかったこと、推測のまま残ったこと、人に聞くべきことを短く報告する。

## してはいけないこと

- DB への書き込み。使うのは SELECT だけ
- `utility/local/db.txt` を読むこと、password を聞くこと
- `utility/local/` の外の file を変えること
