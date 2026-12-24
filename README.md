# utility

| file | すること | shortcut |
|---|---|---|
| `md_to_pptx.py` | Markdown から PowerPoint を作る（md と同じ folder にできる） | md を開いて `Ctrl+Alt+P` |
| `md_to_docx.py` | Markdown から Word を作る（md と同じ folder にできる）。template は `templates/` の .docx。mermaid は画像になる（Node は不要） | md を開いて `Ctrl+Alt+W` |
| `ctx.py` | list（txt）に書いた file を bundle して clipboard に入れる。Word・Excel・PowerPoint・PDF・notebook も読める | txt を開いて `Ctrl+Alt+C` |
| `dbmap.py` | DB の中から、欲しい data がある table を探す | `Ctrl+Alt+D` |

| 場所 | 入っているもの |
|---|---|
| `tools/` | shortcut で動かす tool（上の3つ） |
| `lib/` | import する部品。`db.py` は notebook から使う。ほかは tool が使う |
| `prompts/` | chat に渡す prompt |
| `local/` | 自分の設定と、自動でできる file |

list（txt）はどの folder に置いてもよい。中の path は project の root から書く（VS Code の「Copy Relative Path」をそのまま paste できる）。

## DB から data を探す

準備: `python utility/setup.py` で接続先を足す（`utility/local/db.txt` に入る）。

`db.txt` には DB をいくつ書いてもよい。全部の DB から一度に探す。table、view、シノニム（SQL Server）が対象。

`Ctrl+Alt+D` を押して、次のどれかを打つ。結果は clipboard に入るので、chat に paste する。

| 打つもの | clipboard に入るもの |
|---|---|
| `株価` のような word | 合う table（5個までなら詳しい説明） |
| `mkt:price.daily` のような table の名前（`mkt` は DB の名前。省いてもよい） | 型・期間・値の例 |
| Enter だけ | 全 table の一覧 |
| `n mkt:price.daily` | table の説明 + 最初の 20 行 + 解釈させる prompt |
| `s` | chat の答えを copy してから打つ。script なら run して結果が clipboard に入り、note なら保存する |
| `u` | （一覧を DB から作り直す） |

`n` → paste → 答えを copy → `s` → paste → … を、note が出るまで繰り返す。run した script と結果は `utility/local/checks/` に残る。

note は `utility/local/notes/` に入る。保存した table は、note の「検索用の word」でも見つかり、詳しい説明にも note が付く。
prompt を自分用に直すときは、`prompts/note.md` を `utility/local/note.md` に copy して書きかえる。

## Cline に書かせる

1. 読ませたい file の list を、好きな場所の txt に書く
2. session の始めに、その path を Cline に渡して頼む。例:「var\ctx.txt　analysis.md に backtest の section を書いて」

Cline は list から context を作って読み、code や文章を書く。list は書きかえない。足りない file があれば、足してほしいと言ってくる。
Confluence も調べさせられる。例:「VaR の保有期間はどう決まったのか、Confluence で調べて」。Cline が言い方を変えて何回か探し、page を読んで、URL つきで答える（`tools/confluence_search.py`。読むだけで、書き込みはしない）。list に page の URL を書くと、その本文が context に入る。

notebook も書かせられる。例:「var\var.ipynb に、2020年の超過を数える cell を足して」。`tools/nb.py` が Python の形に直して渡し、cell を1つ足すごとに、そこだけ run して結果を見せる（変数は残る）。1つ前の notebook は `utility/local/nb/` に残る。

頼み方の例は [`prompts/examples.md`](prompts/examples.md)。

この決まりは、`setup.py` が root に置く `.clinerules` に書いてある（元は `prompts/clinerules.md`）。

list には、DB の table も `db: mkt:price.daily` のように書ける。列、期間、値の例、前の note が context に入る。書いていなくても、Cline は必要な table を自分で調べる。

table を調べること自体も頼める。例:「mkt:price.daily の単位と定義を調べて note にして」

## notebook で DB を使う

同じ接続先と、保存した password を使える。`setup.py` を run した Python なら、どの folder の notebook でも import できる。sample は `sample/db_sample.ipynb`。

```python
from db import get_engine
engine = get_engine("risk")
```

## 準備

1. この repository を、project の root に `utility/` という名前で置く
2. `python utility/setup.py` を run する（何回 run してもよい）

setup.py は、library、VS Code の task と shortcut、`.clinerules`、DB の接続先を全部用意する。

VS Code の設定を手で入れるとき: `vscode/tasks.json` の中身を「Tasks: Open User Tasks」で開く file に、`vscode/keybindings.json` の中身を「Preferences: Open Keyboard Shortcuts (JSON)」に足す。

会社の PowerPoint template を使うときは、`utility/local/template.pptx` に置く。

## update

自分の file（`db.txt`、`template.pptx`、`db/`、`context.md`）は全部 `local/` に入る。
`local/` だけ残して、ほかは新しい version に replace してよい。そのあと `python utility/setup.py` を run する。`local/` は commit されない。
