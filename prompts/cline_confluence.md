# Confluence を調べて答える

`PYTHON` は `.clinerules` の command と同じ Python。

1. **探す**。質問を2〜3個の短い word にする。1回で終わらせず、言い方を変えて2〜4回探す（日本語と英語、正式な名前と略語、上の概念と下の概念）。0件なら word を減らす

```
PYTHON utility/tools/confluence_search.py --out utility/local/out/cf-1.md VaR 保有期間
```

2. **読む**。title、抜粋、更新日を見て、答えがありそうな page を3〜5個選んで、本文を読む。抜粋だけで答えない

```
PYTHON utility/tools/confluence_search.py --out utility/local/out/cf-2.md --page 123456 789012
```

3. 読んだ page に別の用語や link が出てきて、それが答えに要るなら、1か2に戻る

4. **答える**
   - 結論が先。どこに書いてあったかを、文ごとに page の名前と URL で付ける
   - page どうしで食い違うときは、更新日を付けて両方出す
   - 更新が古い page だけが根拠なら、そう書く
   - 見つからなければ「見つからない」と言い、探した word を書く。一般の知識で埋めるときは、分けて「一般には」と書く
