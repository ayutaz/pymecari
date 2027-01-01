# Python APIの仕様

関数を追加するときは、同じ入力に対して単文処理と一括処理が一致するかを確認します。

| 値 | 意味 |
|---|---|
| `start` と `end` | Pythonの文字列での範囲。終了位置は含まない |
| `byte_start` と `byte_end` | UTF-8で表したときのバイト範囲 |
| `accent_type == 0` | 平板型 |
| `accent_type is None` | アクセント情報なし |

オフラインで必要なモデルがない場合は `ModelNotFoundError` を返します。確定したAPIを変更する前に、[契約の全文（英語）](https://ayutaz.github.io/pymecari/design/python_api_contract/)をご確認ください。
