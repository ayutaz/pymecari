# 基本機能と用途別の設定

`pymecari` の関数は、必要な出力に応じて選びます。

| 目的 | 関数 |
|---|---|
| ふりがなを得る | `reading(text)` |
| 読み上げに使う発音を得る | `pronunciation(text)` |
| アクセント句や範囲を確認する | `analyze(text, model="prons_pitch")` |
| モデルを先に保存する | `download_model` |

## 読み間違いを直すには

1. [文脈付き辞書](../API.md#forced-readings-and-user-dictionaries)で対象の言葉と前後の条件を指定します。
2. 同じ語でも意味が違う例と、対象の語が含まれない例を確認します。
3. 辞書だけでは直せない例が多い場合は、[追加学習](../TRAINING.md)用の訂正データを用意します。

[解析と結果の見方](analyzer.md) · [関数と引数の全一覧（英語）](https://ayutaz.github.io/pymecari/reference/pymecari/)
