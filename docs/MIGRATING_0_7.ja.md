# 0.6から0.7への移行（開発版）

通常の1件の解析は、これまでどおり `Analyzer.analyze(text)` で実行できます。
0.6.0で始めたファイル処理は同じ版と設定で完了させてください。版を変えるときは出力先と確認用データベースを分け、移行前の結果を残します。

## 読みの候補を確認する

同じ単語でも、例えば「旅行には電車で行った」と「調査は電車で行った」では読み方が変わります。
まず候補を並べ、どの文字で読みが分かれたかを確認します。

```bash
pymecari nbest -k 5 "目下の課題です。"
pymecari ambiguity -k 5 "目下の課題です。"
pymecari review-dataset rows.jsonl --database review.sqlite --candidates 5
```

最後のコマンドは、各行に一意の文字列 `id` と `text` を持つUTF-8のJSONLを使います。
候補のスコアは正解確率を示しません。同じ読みの候補が複数あることや、正しい読みが候補に含まれないこともあります。

| 目的 | Pythonで使う機能 |
|---|---|
| 上位5候補を表示 | `Analyzer.analyze_nbest(text, k=5)` |
| 読みが違う位置を取得 | `Analyzer.analyze_ambiguity(text, k=5)` |
| モデルの出所と構造を確認 | `pymecari.validate_model(path)` |
| Arrowのバッチに解析列を追加 | `pymecari.arrow.add_analysis_columns`（PyArrowが必要） |

## モデルとネイティブライブラリを確認する

C ABIのメジャー版は1です。マイナー版11でモデルの構造検証、12で上限付きの候補取得が加わりました。
古い `PYMECARI_NATIVE_LIB` の指定を外し、同じ版のPythonとネイティブライブラリを使います。
独自モデルはバックアップし、[モデルの検証](MODELS.md)でサイズやSHA-256も確認してください。
文中の計算結果の再利用に学習やGPUは不要です。

## 補正を適用する前に

辞書の適用は任意です。補正したい文と変更したくない文を分けて確認し、評価文は辞書や学習に入れません。
[ファイルの処理と再開](DATASET_PREPROCESSING.md)、[追加学習](TRAINING.md)、[ルビとSSML](reference/ruby.md)も参照してください。
