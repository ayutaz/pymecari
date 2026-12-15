# tests/data

## test_sentences.tsv

公式 CLI（`mecari_analyze_main`）との互換テスト（`scripts/compare_with_cli.py`、
`tests/compatibility/test_cli_compat.py`）で使う自作の短文集です。新聞・書籍・Web からの転載はしていません。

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
unknown_word, multi_part, offset_change, empty。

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
