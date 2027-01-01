# 文を解析し、結果を読む

1文だけ試すときは `pymecari.analyze` を使います。何文も続けて処理するときは、同じ `Analyzer` を使い回すと、モデルの読み込みを初回だけにできます。

```python
import pymecari

with pymecari.Analyzer("prons_pitch") as analyzer:
    result = analyzer.analyze("東京へ行きます。")
    print(result.pron)
    for token in result.tokens:
        print(token.surface, token.start, token.end)
```

| 確認したいもの | 参照先 |
|---|---|
| 文全体の発音 | `result.pron` |
| 入力中の表記 | `token.surface` |
| Pythonの文字列を切り出す範囲 | `token.start` から `token.end` の手前まで |
| UTF-8のバイト位置 | `token.byte_start` と `token.byte_end` |

読みや発音を推定するライブラリなので、品詞や原形は出力しません。

[解析結果を音素に変換する](speech.md) · [APIの詳細仕様（英語）](https://ayutaz.github.io/pymecari/reference/analyzer/)
