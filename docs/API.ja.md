# Pythonから読みと発音を調べる

ひとつの文を試すときは、必要な結果を返す関数を直接呼び出します。

```python
import pymecari

text = "今日はいい天気です。"
print(pymecari.reading(text))        # きょうはいいてんきです
print(pymecari.pronunciation(text))  # きょーわいーてんきです
```

## 読みを指定する { #forced-readings-and-user-dictionaries }

同じ語を文脈によって読み分けるには、前後の言葉も指定します。

```python
import pymecari

rule = pymecari.ContextRule("人気", "ひとけ", left="夜道に", right="がない")
dictionary = pymecari.ContextDictionary([rule])
with pymecari.Analyzer("prons_pitch") as analyzer:
    result = analyzer.analyze_with("夜道に人気がない", dictionary=dictionary)
    print(result.pron)  # よみちにひとけがない
```

## 訂正する前に確認する { #review-pronunciations-before-applying-changes }

`pymecari.review` で確認が必要な語を探します。人名や製品名は、前後の文脈と読みを人が確認してから辞書に反映します。訂正が増えたら[追加学習](TRAINING.md)も検討してください。

## アクセントを見る { #accent-information }

`prons_pitch` を使うと、アクセント句の区切りや核の位置を調べられます。`accent_type` が `0` なら平板型、`None` なら情報がありません。

## 文字の位置を扱う { #offsets }

`start` と `end` はPythonの文字列を切り出す位置です。UTF-8のバイト列には `byte_start` と `byte_end` を使います。いずれも終了位置の文字は含みません。

[解析結果の使い方](reference/analyzer.md) · [発音と音素](reference/speech.md) · [全機能と引数の一覧（英語）](https://ayutaz.github.io/pymecari/API/)

## コマンドで使う { #command-line }

`pymecari --help` で利用できるコマンドを確認できます。ファイルを処理するときは `pymecari preprocess --help` で入力形式や出力する項目を選びます。

## モデルを読み込む { #model-loading }

`import pymecari` だけでは通信しません。初めて解析する際に必要なモデルを取得します。[モデルの選び方](MODELS.md)

## モデルを管理する { #model-cache-management }

`pymecari cache inspect` で保存状況を確認できます。オフライン環境では[モデルを事前に用意](MODELS.md#offline-and-air-gapped-use)します。

## 文脈に合わせて読み分ける { #context-dependent-dictionaries-06 }

`ContextRule` は表記と読みのほかに、直前と直後の語を指定できます。[辞書の例](#forced-readings-and-user-dictionaries)をご覧ください。

## 音声合成用の特徴を得る { #speech-features-06 }

[音素と韻律記号](reference/speech.md)を使うと、音声合成ソフトが必要とする形式に変換できます。

## 外部の音声処理と組み合わせる { #optional-speech-frontends }

[piper-plus](PIPER_PLUS.md)と[Open JTalk](OPENJTALK.md)では必要な入力形式が異なります。既存のデータで出力の違いを確認してください。

## 文書をまとめて変換する { #corpus-conversion-05 }

大量の文を処理するときは、[ファイルの一括処理](DATASET_PREPROCESSING.md)で、処理の再開や失敗行の再試行を設定できます。

## 日本語を点字にする { #tenji-conversion }

`TenjiConverter` で日本語から点字用のかなと点字を作れます。入力がすでに点字用のかななら、`kana_to_tenji` でモデルを使わずに変換できます。

```python
from pymecari import TenjiConverter

with TenjiConverter() as converter:
    result = converter.japanese_to_tenji("東京の23区")
    print(result.output)
```

## 読みの候補を確かめる（0.7開発版） { #optional-n-best-candidates-and-ambiguity-review-v07 }

「目下」が思ったとおりに読まれないときは、上位の候補を表示できます。

```python
from pymecari import Analyzer

with Analyzer("prons") as analyzer:
    text = "目下の人にも礼を尽くそう。"
    for candidate in analyzer.analyze_nbest(text, k=5):
        print(candidate.rank, candidate.pron)
    report = analyzer.analyze_ambiguity(text, k=5)
```

`k` の上限は64です。指定数に満たないこともあります。長い文で出力上限に達したときは、候補数を減らしてください。
スコアは同じ入力とモデルの中で使う順位付けの値です。1位でも誤読があり、同じ読みが複数の順位に出ることもあります。
読みが分かれた範囲はPythonの文字位置で確認できます。
通常の `analyze()` は複数の候補を計算しません。
[候補を確認する例](../examples/review_nbest.py)は、前後の語が保たれた場合に限って別の読みを提示します。
