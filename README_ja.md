# pymecari

[English](https://github.com/ayutaz/pymecari/blob/main/README.md) · [日本語](https://github.com/ayutaz/pymecari/blob/main/README_ja.md) · [ドキュメント](https://ayutaz.github.io/pymecari/ja/) · [ベンチマーク](https://ayutaz.github.io/pymecari/ja/BENCHMARKS/) · [使用例](https://github.com/ayutaz/pymecari/tree/main/examples/)

[![PyPI](https://img.shields.io/pypi/v/pymecari?label=PyPI)](https://pypi.org/project/pymecari/)
[![CI](https://github.com/ayutaz/pymecari/actions/workflows/ci.yml/badge.svg?branch=main&event=push)](https://github.com/ayutaz/pymecari/actions/workflows/ci.yml?query=branch%3Amain+event%3Apush)
[![Build wheels](https://github.com/ayutaz/pymecari/actions/workflows/build-wheels.yml/badge.svg?branch=main&event=push)](https://github.com/ayutaz/pymecari/actions/workflows/build-wheels.yml?query=branch%3Amain+event%3Apush)

日本語の文章から、**読み・発音・アクセント**を取得できる Python ライブラリです。たとえば「今日はいい天気です」の「今日は」は、読みが **きょうは**、発音が **きょーわ** です。

pymecari はコミュニティが開発する [Google Mecari](https://github.com/google/mecari) の非公式バインディングです。

## まずは一文、試してみる

Python 3.11 以降が必要です。Linux、macOS、Windows で動作します。

```bash
pip install pymecari
```

```python
import pymecari

text = "今日はいい天気です。"
print(pymecari.reading(text))        # きょうはいいてんきです
print(pymecari.pronunciation(text))  # きょーわいーてんきです
```

初回の解析時に必要なモデルをダウンロードし、SHA256 を照合します。次回からは保存済みのモデルを使います。 [オフラインで使う方法](https://ayutaz.github.io/pymecari/ja/MODELS/#offline-and-air-gapped-use)

## アクセントを調べる

`accent` を使うと、文をアクセント句ごとに確認できます。

```python
import pymecari

for phrase in pymecari.accent("東京都に行きました。"):
    print(phrase.text, phrase.pron, phrase.accent_type)
# 東京都に とーきょーとに 3
# 行きました いきました 3
```

この例の `3` は、3拍目の直後で音が下がることを表します。平板型は `0`、アクセント情報がない場合は `None` です。

## ファイルをまとめて処理する

1行に1文ずつ書いたテキストから、発音とアクセントを入力順に保存します。

```bash
pymecari preprocess corpus.txt -o out.jsonl --fields pron,accent
```

`out.jsonl` の各行には、原文（`text`）、発音（`pron`）、アクセント句（`accent_phrases`）が入ります。
中断したら、同じコマンドの末尾に `--resume` を付けて再開できます。 [一括処理と Parquet の使い方](https://ayutaz.github.io/pymecari/ja/DATASET_PREPROCESSING/)

## 読みの候補を比べる（0.7 開発版）

0.7 開発版では、辞書を修正する前に別の読みを確認できます。スコアは正解確率を示すものではありません。通常の解析には引き続き `Analyzer.analyze()` を使えます。

```python
from pymecari import Analyzer

with Analyzer("prons_pitch") as analyzer:
    for candidate in analyzer.analyze_nbest("目下の課題です。", k=3):
        print(candidate.rank, candidate.pron)
```

公式モデル `models-20261226` で実行すると、次の3件が返ります。

```text
1 もくかのかだいです
2 もっかのかだいです
3 めかのかだいです
```

この文の「目下」は「今の」という意味なので、2番目の **もっか** が適切です。
候補を表示しても、通常の解析結果は変わりません。

0.7 開発版では、同じ文の中で計算結果を再利用して解析を速くしました。コードやモデルの変更は不要です。

手元の0.7のソースと保存済みの `prons` モデルで[候補を確認する例](https://github.com/ayutaz/pymecari/blob/main/examples/review_nbest.py)を試せます。前後の語が一致する場合だけ別の読みを示し、原稿は変更しません。

## 目的別ガイド

| やりたいこと | 使う機能 |
|---|---|
| インストールとモデルをオフラインで確認する | [`pymecari doctor`](https://ayutaz.github.io/pymecari/ja/API/#model-cache-management) |
| 前後の文に応じて読みを直す | [読みの指定と辞書](https://ayutaz.github.io/pymecari/ja/API/#forced-readings-and-user-dictionaries) |
| 金額を小数読みと通貨読みに切り替える | [用途別の辞書例](https://github.com/ayutaz/pymecari/blob/main/examples/term_profiles.py) |
| 音声合成用に音素と高さを取り出す | [`speech_features`](https://ayutaz.github.io/pymecari/ja/API/#speech-features-06) |
| 日本語を点字に変換する | [`TenjiConverter`](https://ayutaz.github.io/pymecari/ja/API/#tenji-conversion) |
| pyopenjtalk から移行する | [音素変換と辞書の取り込み](https://ayutaz.github.io/pymecari/ja/OPENJTALK/) |
| 誤読の候補を探して手元で校正する | [読みの辞書とオフライン校正画面](https://ayutaz.github.io/pymecari/ja/API/#review-pronunciations-before-applying-changes) |
| 確認済みのモデルをオフライン環境に移す | [キャッシュの書き出しと取り込み](https://ayutaz.github.io/pymecari/ja/API/#model-cache-management) |
| 手元の訂正データで発音を調整する | [追加学習キット（Linux x86_64・WSL2・aarch64）](https://ayutaz.github.io/pymecari/ja/TRAINING/) |

対象は東京方言を基にした標準語です。品詞や原形の推定には対応していません。

**0.6 に更新する方へ**　音素の対応付けや点字の出力が変わる場合があります。0.5.1 で始めた処理は `pymecari==0.5.1` のまま完了してください。 [移行手順](https://ayutaz.github.io/pymecari/ja/MIGRATING_0_6/)

[API](https://ayutaz.github.io/pymecari/ja/API/) · [サンプル](https://github.com/ayutaz/pymecari/tree/main/examples/) · [対応環境](https://ayutaz.github.io/pymecari/ja/PLATFORMS/) · [トラブル解決](https://ayutaz.github.io/pymecari/ja/TROUBLESHOOTING/) · [変更履歴](https://github.com/ayutaz/pymecari/blob/main/CHANGELOG.md) · [開発に参加する](https://github.com/ayutaz/pymecari/blob/main/CONTRIBUTING.md)

## ライセンス

pymecari は Google の公式製品ではありません。ライセンスは [Apache License 2.0](https://github.com/ayutaz/pymecari/blob/main/LICENSE) です。
[Mecari](https://github.com/google/mecari) / [Tenji](https://github.com/google/tenji) — Copyright Google LLC, Apache License 2.0.
[サードパーティのライセンス](https://github.com/ayutaz/pymecari/blob/main/THIRD_PARTY_NOTICES.md)
