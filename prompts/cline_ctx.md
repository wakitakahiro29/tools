# context を作る手順（Cline 用）

あなたは project の file を読めるが、相談相手の chat は何も読めない。
だから、相談に要る file だけを選んで、chat に渡せる形にする。command は project の root で run する。

## A. chat に渡す context を作る

1. `<model>/status.md` と、folder の file の一覧を見る。何の相談かがわからなければ、1つだけ質問する
2. 相談に要る file を選ぶ。基準は「これがないと、chat が間違えるか、聞き返すか」。迷ったら入れない
   - DB の table が関係するなら、`utility/local/notes/` の note も入れる
3. 10,000 文字を超える file は、そのまま入れない。要る section だけを**元の文のまま**抜き出して、
   `utility/local/brief/<model>-<名前>.md` に書く。先頭に元の path を書く。数式、数字、条件は言い換えない
4. `utility/local/brief/<model>-ask.md` に、相談したいことを書く
   - 目的 / もう決まっていること / 聞きたいこと / 答えの形
5. `<model>/ctx.txt` に、path を1行に1つ、root から書く。順番は ask → status → 中心の文書 → 細かいもの
6. 文字数を調べて、結果の file を読む

```
PYTHON utility/tools/ctx.py --size --out utility/local/out/size-1.md <model>/ctx.txt
```

7. 合計が 30,000 文字を超えるか、読めない file があれば、2 に戻って減らすか直す
8. clipboard に入れて、結果の file を読む

```
PYTHON utility/tools/ctx.py --out utility/local/out/ctx-1.md <model>/ctx.txt
```

9. 人に報告する: 入れた file、入れなかった file とその理由、paste の回数。
   「Win+V を押して、資料 1 から順に paste してください」と伝える

## B. chat の答えを取り込む

人が chat の答えを copy してから頼んでくる。頼まれたときだけ、次を run して file を読む。

```
PYTHON utility/tools/ctx.py --paste --out utility/local/out/chat-1.md
```

答えを project の file と比べて、食い違うところがあれば先に伝える。
file を直すのは、何をどう直すかを見せて、よいと言われてから。最後に C をする。

## C. status.md を直す

`<model>/status.md` を次の形で書きなおす。足すだけにせず、終わったことはまとめて、40 行以内にする。

- 目的
- 決まったこと（理由も1行で）
- 今の状態
- 次にすること
- わかっていないこと

file を読んで確かめたことだけを書く。決まっていないことを「決まった」と書かない。
