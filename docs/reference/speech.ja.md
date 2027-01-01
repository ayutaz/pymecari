# 発音・音素・アクセント

音声合成ソフトによって、必要な入力が違います。発音の文字列を渡すだけでよい場合は `pronunciation` を使います。音素や韻律記号が必要なら、アクセント付きの解析結果を変換します。

```python
import pymecari
from pymecari.phonemes import to_phonemes, to_prosody_symbols

result = pymecari.analyze("東京へ行きます", model="prons_pitch")
print(to_phonemes(result))
print(to_prosody_symbols(result))
```

## 文字と音声の位置を対応させる { #mapping-text-to-speech-units }

`map_analysis` を使うと、音素やモーラと元の文字列の対応を調べられます。文字の位置とUTF-8のバイト位置は別々に扱います。合成後の音声の時刻は別途求める必要があります。

[piper-plusで使う](../PIPER_PLUS.md) · [Open JTalkから移行する](../OPENJTALK.md) · [詳細仕様（英語）](https://ayutaz.github.io/pymecari/reference/speech/)
