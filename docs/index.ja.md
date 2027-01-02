---
title: Pythonで日本語の読みと発音を調べる
description: 「人気の映画」と「人気のない夜道」。同じ漢字を「にんき」「ひとけ」と読み分ける例から、Pythonでの使い方、読み間違いの直し方、精度と速度を紹介します。
hide:
  - toc
  - navigation
---

# Pythonで日本語の読みと発音を調べる

「人気」は、映画の評判を表すときは「にんき」、人の気配を表すときは「ひとけ」と読みます。

<figure class="reading-pair">
  <img src="../illustrations/ninki-hitoke.webp" width="1536" height="1024" alt="左は映画館の前に並ぶ大勢の人。右は人通りのない夜の住宅街。" fetchpriority="high">
  <figcaption>
    <span><ruby>人気<rt>にんき</rt></ruby>の映画</span>
    <span><ruby>人気<rt>ひとけ</rt></ruby>のない夜道</span>
  </figcaption>
</figure>

pymecariは、[Google Mecari](https://github.com/google/mecari)をPythonで使えるようにした、コミュニティ製の非公式ライブラリです。日本語の読みや発音を調べられます。
アクセントの位置を調べたり、文章を点字に変換したりすることもできます。

[まず試す](#まず試す){ .md-button .md-button--primary }
[精度と速度を比べる](BENCHMARKS.md){ .md-button }

[GitHub](https://github.com/ayutaz/pymecari) · [PyPI](https://pypi.org/project/pymecari/)

## まず試す

Python 3.11以上で、次のコマンドを実行します。

```bash
pip install pymecari
```

挿絵の2つの文を、同じ関数に渡してみましょう。初回の解析時にモデルをダウンロードします。

```python
import pymecari

print(pymecari.reading("人気の映画"))       # にんきのえいが
print(pymecari.reading("人気のない夜道"))   # ひとけのないよみち
```

## 読みと発音はどう違う？

「今日はいい天気です」の「今日は」にふりがなを付けると「きょうは」、声に出すと「きょーわ」です。
この違いをPythonで確かめてみましょう。

```python
import pymecari

text = "今日はいい天気です。"
print(pymecari.reading(text))
print(pymecari.pronunciation(text))
```

| 使い道 | 関数 | 結果 |
|---|---|---|
| ふりがなを付ける | `reading` | きょうはいいてんきです |
| 読み上げに使う | `pronunciation` | きょーわいーてんきです |

どちらの関数も、結果を文字列で返します。音声にするには、発音を音声合成ソフトに渡します。

## 目的に合わせて使う

### 名前や地名の読みを直したい

決まった読み方がある言葉は、[ユーザー辞書](API.md#forced-readings-and-user-dictionaries)に登録できます。
「人気」のように読み方がいくつもある語は、前後の言葉も指定しましょう。
「人気のない夜道」を「夜道に人気がない」と言い換えると、0.6.0では「にんき」と読みます。次の例では、この前後の言葉がそろったときだけ「ひとけ」に直します。

```python
import pymecari

rule = pymecari.ContextRule("人気", "ひとけ", left="夜道に", right="がない")
dictionary = pymecari.ContextDictionary([rule])
with pymecari.Analyzer("prons_pitch") as analyzer:
    result = analyzer.analyze_with("夜道に人気がない", dictionary=dictionary)
    print(result.pron)  # よみちにひとけがない
```

[読みをまとめて確認する](API.md#review-pronunciations-before-applying-changes) · [追加学習を試す](TRAINING.md)

### 音声合成に使いたい

「雨」と「飴」は、どちらも「あめ」と読みます。音の高さが変わる場所を知りたいときは、
[アクセント情報](API.md#accent-information)を調べましょう。

[発音と音の高さを取り出す](reference/speech.md) · [piper-plusで使う](PIPER_PLUS.md) · [pyopenjtalkから移行する](OPENJTALK.md)

### 大量の原稿を処理したい

[ファイルをまとめて処理する方法](DATASET_PREPROCESSING.md)では、
途中で止まった処理を再開する手順も紹介しています。
ネットにつながらない環境で使う場合は、[先にモデルを保存](MODELS.md#offline-and-air-gapped-use)してください。

[処理時間とメモリ使用量を見る](BENCHMARKS.md) · [Hugging Face Datasetsの例](../examples/hf_datasets.py)

## 0.6.0を使うときは

[対応環境](PLATFORMS.md)と[0.6.0の変更点](release-notes/v0.6.0.md)を確認できます。
0.5.1で始めた処理は、同じ版で最後まで実行してください。
バージョンを変えると音素や点字の出力が変わる場合があります。[0.5.1からの移行手順](MIGRATING_0_6.md)

[0.7の変更点](release-notes/v0.7.0.md)と[移行方法](MIGRATING_0_7.md)を確認できます。0.7の例を試すには開発版が必要です。
