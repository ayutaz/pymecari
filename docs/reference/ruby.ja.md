# ルビとSSMLで読みを指定する

「東京」に「とうきょう」とルビを付けて表示したり、原稿に指定した読みを解析に使ったりできます。
辞書と同じ仕組みで、元の文字列に対する位置と読みを検証します。

```python
from pymecari import Analyzer, analyze_ruby, analyze_ssml, parse_ruby, to_reading_text, to_ruby

with Analyzer("readings") as analyzer:
    result = analyzer.analyze("今日は東京です")
    ruby = to_ruby(result)
    plain_reading = to_reading_text(result)

    parsed = parse_ruby("今日は<ruby><rb>東京</rb><rt>とうきょう</rt></ruby>です")
    constrained = analyzer.analyze_with(parsed.text, parsed.overrides)
    constrained = analyze_ruby(analyzer, ruby)
    constrained_ssml = analyze_ssml(
        analyzer,
        '<speak>今日は<sub alias="とうきょう">東京</sub>です</speak>',
    )
```

## 使える記法

- `to_ruby()` は元の空白を保ち、HTMLの特殊文字をエスケープします。読みのない語はそのまま表示します。
- `parse_ruby()` は `ruby`、`rb`、`rt`、`rp` を扱います。ルビの入れ子や、読みの後ろに親文字を置く書き方は使えません。
- `parse_ssml()` は `speak`、`sub alias`、`phoneme alphabet="x-mecari" ph` を扱います。`ph` にはMecari用のひらがなを指定してください。声、間、抑揚などの音声制御やタイミングの指定は扱いません。

`MarkupOverrides.text` はタグを除いた文です。`overrides` には重ならない読みの指定が入ります。
位置はPythonの文字数で数えます。未対応のタグ、不正な文字参照、空の区間や無効な読みは `ValueError` になります。
改行の扱いは `analyze_with()` と同じです。
