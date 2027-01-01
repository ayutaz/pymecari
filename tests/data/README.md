# tests/data

## test_sentences.tsv

公式 CLI（`mecari_analyze_main`）との互換テスト（`scripts/compare_with_cli.py`、
`tests/compatibility/test_cli_compat.py`）と、OS をまたいだ出力の一致を見るゴールデンテスト
（`tests/integration/test_golden_outputs.py`、下の [golden/](#golden) を参照）で使う自作の短文集です。
新聞・書籍・Web からの転載はしていません。

### 形式

- UTF-8（BOM なし）、改行は LF。CRLF の行があると読み込みエラー。
- 1 行目はヘッダ `id<TAB>category<TAB>text`。
- 各行はちょうど 3 列（TAB 区切り）。`text` は空でもよい（`empty` カテゴリ）。
- `#` で始まる行はコメント、空行は無視する。
- `id` は全行で一意。慣例として `<category>-<3 桁連番>`。

### text 列のエスケープ

| 表記 | 意味 |
|---|---|
| `\\` | バックスラッシュ 1 文字 |
| `\n` | LF（U+000A） |
| `\r` | CR（U+000D） |
| `\t` | TAB（U+0009） |
| `\u{HEX}` | 16 進 1〜6 桁のコード点（サロゲートと U+10FFFF 超は不可） |

上記以外のバックスラッシュの使い方（`\x`、末尾の単独 `\` など）は読み込みエラーにする。
先頭・末尾の空白はそのまま保持するが、エディタに消されないように末尾の空白は `\u{20}` / `\u{3000}` で書く。
ゼロ幅文字・異体字セレクタ・結合文字・BiDi 制御文字など見えない文字も `\u{...}` で書く。

読み込みの実装は `scripts/compare_with_cli.py` の `load_sentences()` / `unescape_text()`。

### カテゴリ

normal, context_reading, place_name, person_name, proper_noun, number, date, time, money, counter,
english, alnum_mixed, emoji, fullwidth_halfwidth, special_unicode, whitespace, newline, long,
unknown_word, multi_part, offset_change, dash_number, empty。

`dash_number` は、数字と長音符・ハイフン・ダッシュ・マイナス記号（`ー` `-` `―` `–` `—` `−` `‒` `－` `‐` `〜`）や
`™` などの組み合わせです。Windows でだけ辞書の読みが壊れた不具合（上流 subako_nlp の `EntryDecoder` が関数引数の
評価順に依存していた。`patches/0005-subako-nlp-entry-decoder-eval-order.patch` で修正）を再現する文として足しました。

### 公式 CLI と比べるときの扱い

公式 CLI はプレーンテキスト入力を `std::getline` で LF ごとに 1 文として読み、空行（長さ 0 の行）を飛ばす
（`mecari/mecari_analyze_main.cc` の `ProcessPlainText`）。そのため次のように扱う。

- **空文字（`empty`）**: CLI では出力が出ないので比較しない。pymecari 側でエラーにならないことだけ確かめる。
- **LF を含む文（`newline` など）**: LF で分割し、空でない各行を別の比較単位（`<id>#1`、`<id>#2`…）にする。
  CLI に同じ文字列を渡したときと同じ分け方になる。CR は CLI でも行区切りではないので、行の中に残したまま比べる。
  分割前の複数行テキストそのものは pymecari にだけ渡し、エラーにならないことだけ確かめる
  （pymecari は改行を空白として正規化するので、CLI の行分割とは結果が違うのが正しい）。
- **空白だけの文（`whitespace`）**: 長さ 0 ではないので CLI はスキップしない。正規化で空になった後の出力
  （トークン 0 個）を比べる。
- **正規化で 1 文字が複数トークンに展開される場合**（例: `㈱` → `(株)`）: CLI は `(` `株` `)` の 3 トークンを出すが、
  pymecari の JSON は元テキストの 1 文字に対応づけて 1 トークンにまとめる。構造比較の `tokenization` はこれだけを許容し
  （JSON トークンの元表記が正規化後と異なる場合に限る）、許容なしの結果は参考値 `tokenization_exact` に残す。

CLI をビルドできない環境（macOS など。CLI は Linux でのみビルドできる）では
`python scripts/compare_with_cli.py --self-check --model ...` で、pymecari 自身の CLI 形式の出力と JSON の整合だけを確かめられる。

## golden/

0.6 の推論テストは 0.5.1 で固定した次の出力を引き継ぎます。
音素の変換や点字の空白位置、追加学習の評価は[別の検証記録](../../docs/audit/v060.md)を参照してください。

`tests/data/test_sentences.tsv` の全文について、4 つのモデル（readings、readings_pitch、prons、prons_pitch）の
期待出力を固定したファイルです。`tests/integration/test_golden_outputs.py` が全 OS でこれと照合します
（CI のインストールテストでは 6 種類の wheel × Python 3.11〜3.15、3.13t〜3.15t で実行）。
公式 CLI は Linux でしかビルドできないので、Linux 以外の OS は CLI と直接比べられません。そこで、公式 CLI と
バイト一致を確認した出力をここに置き、どの OS でも同じ出力になることを確かめます。

| ファイル | 内容 |
|---|---|
| `meta.json` | 形式の版、モデルのリリースと各モデルの SHA256、生成した環境（OS・CPU、Python、`mecari_build_info()`） |
| `<model>.jsonl` | 1 行 1 文（TSV の順）。`id`、`text`、`mcorpus`、`normalized_text`（`text` と違うときだけ）、`tokens` |

- `mcorpus`: `analyze_corpus(text, "mcorpus")` の出力（公式 CLI の `--output_format=mcorpus` と同じ形式）。
- `tokens`: `analyze()` の結果を 1 トークン 1 文字列にした要約。`<surface>` の後に、pron part ごとに TAB 区切りで
  `[^]<pron>[:<accent_type>]` を並べる。`^` は `phrase_start`、`:<accent_type>` は `has_accent` が真のときだけ付く
  （`:0` はその part の中で下がらない）。形式の詳細は `tests/integration/golden_outputs.py`。
- 改行を含む文（`newline`）と空文字（`empty`）は、pymecari 自身の出力（改行は空白として正規化）を固定している。
  公式 CLI との一致を確かめたのは、LF で分けた各行の出力（上の「公式 CLI と比べるときの扱い」）。
- 大きさは 4 モデル合計で約 0.94 MB（1 モデル約 230〜245 KB）。

テストが失敗すると、どの文（id と本文）の、mcorpus の何文字目・何番目のトークンが、期待値と実際の値でどう違うかが
メッセージに出ます。TSV を変えたのに期待値を作り直していない場合や、モデルが変わった場合も、その旨を出して失敗します。

### 生成した環境

現在のファイルは 2026-12-29 に、WSL2 Linux x86_64、Python 3.12.16、clang 18.1.3、libstdc++ で生成しました。
上流 `651b2de` に 11 パッチを適用し、`PYMECARI_NATIVE_VERSION=0.5.1` を指定して
`python scripts/build_native.py --with-cli` でビルドしました。モデルは `models-20261226` です。
同じビルドで生成した公式 CLI と 5 モデル各 411 件を比較し、読み・発音 4 モデルでは制約付き入力も照合しました。
391 文のうち 0.5.0 と JSON レコードが異なるのは `readings` 37 文、`readings_pitch` 100 文、
`prons` 48 文、`prons_pitch` 116 文です。句境界や分割だけが変わった文も含み、正解率を示す値ではありません。

過去の比較では `models-20261212` からは、391 文のうち `readings` 31 文、`readings_pitch` 102 文、`prons` 34 文、
`prons_pitch` 100 文の出力が変わりました（上流のモデルと推論コードの更新による。pymecari 側の変更ではない）。

### 作り直す

```bash
python scripts/build_native.py
PYMECARI_CACHE_DIR=.cache python scripts/update_golden.py           # 書き出す
PYMECARI_CACHE_DIR=.cache python scripts/update_golden.py --check   # 比べるだけ（違えば終了コード 1）
```

- **上流の SHA（`third_party/mecari`）やモデルのリリースを上げたら、作り直す。** test_sentences.tsv に文を足したときも作り直す。
- 作り直すのは、そのビルドの出力が公式 CLI と一致することを `scripts/compare_with_cli.py`（Linux x86_64）で
  確かめてからにする。Linux か macOS で生成する（Windows では生成しない）。差分はレビューで中身を確かめる。
- `scripts/update_golden.py` は `src/` の pymecari を使う（ほかのライブラリは `PYMECARI_NATIVE_LIB` で指定）。
  TSV の読み込みは `scripts/compare_with_cli.py` の `load_sentences()` を使う。テスト側
  （`tests/integration/golden_outputs.py`）にはインストールテスト用に同じ読み込みの写しがあり、両者がずれると
  整合テストが失敗する。
