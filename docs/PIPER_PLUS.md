# Prepare speech input for piper-plus

Use `prons_pitch` to obtain both pronunciation and accent information. Then choose the symbols your voice model expects.

```python
import pymecari
from pymecari.phonemes import to_phonemes, to_prosody_symbols, mora_prosody

result = pymecari.analyze("東京へ行きます", model="prons_pitch")
print(to_phonemes(result))
print(to_prosody_symbols(result))
print(mora_prosody(result))
```

| Output | When to use it |
|---|---|
| `to_phonemes` | A plain sequence of speech sounds |
| `to_prosody_symbols` | Phonemes interleaved with pitch and boundary symbols |
| `mora_prosody` | Per-mora pitch, phrase membership and accent features |

These functions prepare text features. The synthesizer produces the waveform. For 0.6.0, tests with one pinned piper-plus version and one voice verified the inventory, phoneme counts and nonempty PCM. They did not assess sound quality or other voices.

[Speech API](reference/speech.md) · [Migration notes](OPENJTALK.md) · [Detailed mapping tables in Japanese](https://ayutaz.github.io/pymecari/ja/PIPER_PLUS/)
