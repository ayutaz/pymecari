# Open JTalkから移行する

すでに `pyopenjtalk.g2p` を使っている場合は、同じ文章を変換して発音と戻り値を確認します。

```python
from pymecari.compat import pyopenjtalk as frontend

phones = frontend.g2p("今日は、東京です。", join=False)
kana = frontend.g2p("今日は、東京です。", kana=True)
print(phones)
print(kana)
```

`join=False` は音素のリスト、`kana=True` はカタカナの発音を返します。単語の区切りや無声化、休止の位置は異なる場合があります。Open JTalkのフルコンテキストラベルは生成しません。

[音声合成向けの出力](reference/speech.md) · [移行時の制約（英語）](https://ayutaz.github.io/pymecari/OPENJTALK/)
