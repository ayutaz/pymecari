# pymecari

[English](https://github.com/ayutaz/pymecari/blob/main/README.md) · [日本語](https://github.com/ayutaz/pymecari/blob/main/README_ja.md) · [ドキュメント](https://ayutaz.github.io/pymecari/) · [使用例](https://github.com/ayutaz/pymecari/tree/main/examples/)

[![PyPI](https://img.shields.io/pypi/v/pymecari)](https://pypi.org/project/pymecari/)
[![CI](https://github.com/ayutaz/pymecari/actions/workflows/ci.yml/badge.svg)](https://github.com/ayutaz/pymecari/actions/workflows/ci.yml)
[![Build wheels](https://github.com/ayutaz/pymecari/actions/workflows/build-wheels.yml/badge.svg)](https://github.com/ayutaz/pymecari/actions/workflows/build-wheels.yml)

日本語の文章から、**読み・発音・ピッチアクセント・点字**を取得できる Python ライブラリです。
[Google Mecari](https://github.com/google/mecari) の C++ 実装を使った、コミュニティによる非公式バインディングです。

[pyopenjtalk からの移行](https://github.com/ayutaz/pymecari/blob/main/docs/OPENJTALK.md)

**0.6** では、[訂正を確認して文脈付き辞書に再利用](https://github.com/ayutaz/pymecari/blob/main/docs/DATASET_PREPROCESSING.md)できます。
別配布の Linux x86_64 用ツール（WSL2 を含む）を使った[発音の追加学習](https://github.com/ayutaz/pymecari/blob/main/docs/TRAINING.md)は任意です。
追加学習後も標準モデルは変わりません。[検証環境と制限](https://github.com/ayutaz/pymecari/blob/main/docs/audit/v060.md)を確認してください。

[実測と比較](https://github.com/ayutaz/pymecari/blob/main/docs/benchmarks/v0.6.0.md) · 0.5.1 の JVS nonpara kana 評価では句読点などを除いたカタカナが 3,000 件中 2,801 件で一致しました（Windows 11 x64、Ryzen 9 5900X、Python 3.12.13、`prons`）。

## まずは一文を変換

Python 3.11 以上でインストールします。

```bash
pip install pymecari
# uv add pymecari
```

```python
import pymecari

text = "今日はいい天気です。"
print(pymecari.reading(text))        # きょうはいいてんきです
print(pymecari.pronunciation(text))  # きょーわいーてんきです
```

ふりがなには `reading`、音声合成には `pronunciation` を使います。
「今日は」の読みは「きょうは」、発音は「きょーわ」です。

初回の呼び出しで必要なモデルをダウンロードし、SHA-256 を確認してキャッシュします。
[オフラインで使う方法](https://github.com/ayutaz/pymecari/blob/main/docs/MODELS.md)もあります。

## 目的別の使い方

| 目的 | Python API | モデル |
|---|---|---|
| ふりがなを付ける | `reading(text)` | `readings` |
| 読みとアクセントを得る | `analyze(text, model="readings_pitch")` | `readings_pitch` |
| 発音を得る | `pronunciation(text)` | `prons` |
| アクセント句や音素を得る | `accent(text)`、`g2p(text)` | `prons_pitch` |
| 日本語を点字に変換する | `TenjiConverter` | `tenji` と分かち書きモデル |

### アクセント句を調べる

```python
import pymecari

for phrase in pymecari.accent("東京都に行きました。"):
    print(phrase.text, phrase.pron, phrase.accent_type)
# 東京都に とーきょーとに 3
# 行きました いきました 3
```

`accent_type` はアクセント核の位置です。`0` は平板型、`None` はアクセント情報なしを表します。

### 日本語を点字に変換する

```python
from pymecari import TenjiConverter

with TenjiConverter() as converter:
    result = converter.japanese_to_tenji("東京の23区")
    print(result.output)  # ⠞⠒⠈⠪⠒⠎⠀⠼⠃⠉⠩
```

かなから点字への変換は `kana_to_tenji`、点字からひらがなへの変換は `tenji_to_hiragana` を使います。
この 2 つの関数にはモデルが不要です。

### 複数の文をまとめて解析する

同じモデルを繰り返し使うときは、`Analyzer` を 1 つ作って使い回します。

```python
from pymecari import Analyzer

with Analyzer("prons_pitch") as analyzer:
    results = analyzer.analyze_batch(["東京へ行きます。", "今日は晴れです。"])
    for result in results:
        print(result.pron)
# とーきょーえいきます
# きょーわはれです
```

各結果の `tokens` から元の文字列と発音を取得できます。
`start` と `end` は Python の文字位置、`byte_start` と `byte_end` は UTF-8 のバイト位置です。

## コマンドライン

一文の解析や点字変換は、ターミナルから直接実行できます。

```bash
pymecari analyze "今日はいい天気です。"
pymecari tenji japanese-to-tenji "東京の23区"
```

1 行 1 文のテキストを、入力順を保ったまま JSONL に変換する例です。

```bash
pymecari preprocess corpus.txt -o out.jsonl --fields pron,accent --workers 4
```

中断した場合は、同じコマンドに `--resume` を追加します。
Parquet や Arrow IPC を使う場合は `pip install "pymecari[parquet]"` で追加の依存関係を入れてください。

[一括処理とメモリ設定](https://github.com/ayutaz/pymecari/blob/main/docs/DATASET_PREPROCESSING.md) · [失敗した行の再試行](https://github.com/ayutaz/pymecari/blob/main/docs/MIGRATING_0_5.md#preprocessing-and-recovery)

## 動作環境と更新時の注意

- Linux（x86_64 / aarch64）、macOS（arm64 / x86_64）、Windows（x64 / arm64）向けに wheel を提供しています。[Python の版別の検証結果](https://github.com/ayutaz/pymecari/blob/main/docs/PLATFORMS.md#python-versions)
- **0.6.0 では音素の対応付けと点字出力が変わる場合があります。** 0.5.1 の出力を再現するときや処理を再開するときは `pymecari==0.5.1` を指定してください。[0.5.1 からの移行](https://github.com/ayutaz/pymecari/blob/main/docs/MIGRATING_0_6.md)
- 0.5.0 の処理を再開するときは `pymecari==0.5.0` を指定してください。[0.5.1 での出力の変更](https://github.com/ayutaz/pymecari/blob/main/docs/MODELS.md#051-output-changes)
- モデルは東京の標準語を対象としています。品詞や原形は出力しません。

## 詳しく調べる

| 目的 | 参照先 |
|---|---|
| 読みを指定する、辞書を使う | [読みの指定とユーザー辞書](https://github.com/ayutaz/pymecari/blob/main/docs/API.md#forced-readings-and-user-dictionaries) |
| 音声合成に使う | [音素と韻律記号](https://github.com/ayutaz/pymecari/blob/main/docs/PIPER_PLUS.md) · [音声合成向けの特徴量](https://github.com/ayutaz/pymecari/blob/main/docs/API.md#speech-features-06) · [用途別ガイド](https://github.com/ayutaz/pymecari/blob/main/docs/USE_CASES.md) |
| モデルや処理速度を比較する | [モデル一覧](https://github.com/ayutaz/pymecari/blob/main/docs/MODELS.md) · [ベンチマーク](https://github.com/ayutaz/pymecari/blob/main/docs/BENCHMARKS.md) |
| 設定やエラーを調べる | [API](https://github.com/ayutaz/pymecari/blob/main/docs/API.md) · [トラブルシューティング](https://github.com/ayutaz/pymecari/blob/main/docs/TROUBLESHOOTING.md) · [問題の報告](https://github.com/ayutaz/pymecari/issues) |
| バージョンを更新する | [変更履歴](https://github.com/ayutaz/pymecari/blob/main/CHANGELOG.md) · [0.6.0 リリースノート](https://github.com/ayutaz/pymecari/blob/main/docs/release-notes/v0.6.0.md) · [0.5 移行ガイド](https://github.com/ayutaz/pymecari/blob/main/docs/MIGRATING_0_5.md) · [配布物とチェックサム](https://github.com/ayutaz/pymecari/releases) |
| 開発に参加する | [ビルド](https://github.com/ayutaz/pymecari/blob/main/docs/BUILDING.md) · [設計](https://github.com/ayutaz/pymecari/blob/main/docs/ARCHITECTURE.md) · [貢献方法](https://github.com/ayutaz/pymecari/blob/main/CONTRIBUTING.md) |

## ライセンス

pymecari は [Apache License 2.0](https://github.com/ayutaz/pymecari/blob/main/LICENSE) で公開しています。Google の公式製品ではなく、Google との提携や承認関係はありません。
[Mecari](https://github.com/google/mecari) と [Tenji](https://github.com/google/tenji) は Copyright Google LLC、Apache License 2.0 です。
モデルは実行時に取得し、wheel には同梱しません。[第三者ライセンス](https://github.com/ayutaz/pymecari/blob/main/THIRD_PARTY_NOTICES.md)
