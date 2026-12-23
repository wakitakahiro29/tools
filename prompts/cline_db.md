# table の単位と定義を調べて、note に残す

`PYTHON` は `.clinerules` の command と同じ Python。

## 1. 材料

```
PYTHON utility/tools/dbmap.py --out utility/local/out/price_daily-1.md n mkt:price.daily
```

列、期間、値の例、最初の 20 行、前の note、比べられそうな table、note の保存先が出る。

## 2. 確かめる

ほかの data との整合性で、候補を絞る script を書く。考え方は `utility/prompts/note.md` の「絞り込み方の例」。
`utility/local/checks/price_daily-1.py` に置いて run すると、隣の `.txt` に結果が出る。

```
PYTHON utility/tools/check.py utility/local/checks/price_daily-1.py
```

決まるまで、番号を変えて繰り返す。5回で決まらなければ「未確認」のまま次へ。

## 3. note

`utility/prompts/note.md` の「守ること」から下の形で、1 で出た保存先に書く（code block の囲みは不要）。
前の note があれば、まとめ直して 40 行以内にする。根拠には script の名前（例: check price_daily-1）を書く。

最後に、わかったこと、推測のまま残ったこと、人に聞くことを報告する。
