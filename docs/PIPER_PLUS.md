# pymecari と piper-plus（音素・韻律記号）

0.6 の[音素・ピッチとトークンの対応](API.md#speech-features-06)と
[Open JTalk からの移行](OPENJTALK.md)も参照してください。
既存データとの比較には[版ごとの変更点](MIGRATING_0_6.md)を確認してください。

このページは、`pymecari.phonemes` で Mecari の解析結果を音素列や韻律記号列に変え、
[piper-plus](https://github.com/ayutaz/piper-plus) などの TTS に渡すための説明です。
`pymecari.phonemes` は、発音・アクセント句の始まり・下がり目から、OpenJTalk 風の音素列と、piper-plus と同じ韻律記号つきの記号列を作ります。
使うのは標準ライブラリだけです。ここでは既存の変換規則と当時の比較を説明します。
0.6.0 では外部 piper-plus の固定版と1音声モデルで、記号語彙、音素数、空でないPCMを確認しました。
音質や未確認の音声モデルとの互換性は保証しません。

> **OpenJTalk のフルコンテキストラベルとの完全互換は主張しません。**
> 合わせているのは、音素の種類（inventory）、かな→音素の表、A1/A2/A3 の定義、piper-plus の記号規則です。
> 語の区切り、読み、アクセント句の切り方、核の位置は Mecari の予測なので、`pyopenjtalk` と同じ結果にはなりません。
> 一致の度合いは[「実測」](#実測pyopenjtalk-との一致)の節を参照してください。

- [使い方](#使い方)
- [API](#api)
- [piper-plus との対応表](#piper-plus-との対応表)
- [Mecari のアクセントの扱い](#mecari-のアクセントの扱い)
- [Mecari が予測しないので作らない情報](#mecari-が予測しないので作らない情報)
- [実測（pyopenjtalk との一致）](#実測pyopenjtalk-との一致)

## 0.6 の実モデルでの確認

Windows 11 x64、Ryzen 9 5900X、CPython 3.13.13、ONNX Runtime 1.32.0 の
CPU 実行で、piper-plus `5f5c9ca` とローカルの
`tsukuyomi-chan-6lang-fp16.onnx` を使用しました。Mecari `651b2de` の
`prons_pitch`（`models-20261226`）から得た3文の韻律記号を変換し、
語彙に欠けた記号がないこと、全件で 22,050 Hz の空でない非定数の PCM が
得られることを確認しました。話者埋め込みは指定していません。
音質や読みの正しさ、他のモデルとの互換性は未評価です。

使用したモデルの SHA-256 は
`5289e9b6eaf21080803b7fe1c4dc85b5491d4c216121207a41df18dd5f68e5d7`、
隣接する `.onnx.json` は
`7f95b801651714290cf18877fcca38cdee46e25ad11c39f91ee77845621dda66` です。
モデルと音声は同梱しません。利用条件を確認したモデル、設定、piper-plus と
キャッシュ済みの Mecari モデルがある環境で次を実行します。

```sh
python scripts/ci/check_speech_frontends.py --piper-model /path/to/model.onnx
```

検査は `speech_features` のトークン別音素数も照合します。合成には
`to_prosody_symbols` の文頭・文末記号を除いた列を渡し、piper-plus 側で
複合音素の符号化、文頭・文末記号の付加とパディングを行います。

## 使い方

```python
import pymecari
from pymecari.phonemes import to_phonemes, to_prosody_symbols, mora_prosody

result = pymecari.analyze("東京へ行きます", model="prons_pitch")
to_phonemes(result)         # ['t','o','o','ky','o','o','e','i','k','i','m','a','s','u']
to_prosody_symbols(result)  # ['^','t','o','[','o','ky','o','o','e','i','[','k','i','m','a',']','s','u','$']
mora_prosody(result)        # モーラごとの A1/A2/A3、句番号、高低（dataclass MoraProsody）
```

0.5.1 の `models-20261226` は「東京へ」「行きます」の 2 句を予測し、アクセント型は順に 0、3 です（2026-12-29 に確認）。
旧モデル `models-20261217` の `prons_pitch` は、この文を 1 つの句「^とーきょー え いき ます!1」（句頭から 8 モーラ目が核）と予測し、2 句目の `[` はありませんでした（2026-12-18 に確認）。
前のモデル `models-20261212` は「^とーきょー え」「^いき ます!1」の 2 句と予測し、`to_prosody_symbols` は `'e','i','[','k','i'` のように 2 句目の頭に `[` が入っていました（2026-12-15 に確認）。

- **`prons_pitch` モデルを使ってください。** `readings` 系は表記上の読み（`とうきょう`、助詞の `は`）を返すので、発音（`とーきょー`、`わ`）になりません。
- ピッチなしのモデルでも `to_phonemes` は動きます。`to_prosody_symbols` と `mora_prosody` は `ValueError` を投げます。
- 返り値は文字列トークンのリストです。piper-plus は `ky` や `N_m` のような複数文字のトークンを、私用領域の 1 文字（PUA）に置き換えてからモデルの ID に変換します（`piper_plus/phonemize/token_mapper.py` の `map_sequence`）。この変換は piper-plus 側で行ってください。
- ファイルをまとめて変換するときは CLI が使えます。`pymecari preprocess corpus.txt -o out.jsonl --fields phonemes,prosody` で、`to_phonemes` と `to_prosody_symbols` の結果を 1 行ずつ書きます。`--prosody-style espnet` で ESPnet 方式になります（[API.md の Command line](API.md#command-line)、[DATASET_PREPROCESSING.md](DATASET_PREPROCESSING.md)）。
- `examples/piper_plus_g2p.py` は、pyopenjtalk があれば、同じ文の OpenJTalk 版（piper-plus の処理そのもの）と並べて表示します。

## API

| 関数 | 内容 |
|---|---|
| `to_phonemes(result, *, n_variants=False, devoice=False, extended=False)` | 平らな音素列。ポーズは `pau`、先頭と末尾の `sil` は付けない（`pyopenjtalk.g2p` と同じ形） |
| `to_prosody_symbols(result, *, n_variants=True, devoice=False, extended=False, style="piper-plus")` | piper-plus と同じ記号つきの列。`style` は `"piper-plus"` か `"espnet"`（それ以外は `ValueError`） |
| `mora_prosody(result, *, extended=False)` | モーラごとの `MoraProsody`（`mora`、`phonemes`、`phrase_index`、`a1`、`a2`、`a3`、`accent_type`、`mora_count`、`high`、`pause_before`）。アクセントが不明な句では `accent_type` と `high` が `None`（[アクセント情報の無い句](#アクセント情報の無い句)） |
| `kana_to_phonemes(kana, *, extended=False)` | カタカナ・ひらがな → 音素。OpenJTalk の表（`jpcommon_rule_utf_8.h`、162 項目）に、表に無いかな（ヵ・ゕ→`k a`、ヷ→`v a`、ヸ→`v i`、ヹ→`v e`、ヺ→`v o`）を足したもの。`extended=True` で pyopenjtalk-plus の追加分（クァ→`kw a`、フュ→`fy u`、ヂャ→`j a` など）も足す |
| `split_moras(pron, *, keep_non_kana=False)` | Mecari の `MoraIterator` と同じ規則でモーラに分ける |
| `apply_n_variants(tokens)` | `N` を後ろの音素に応じて `N_m` / `N_n` / `N_ng` / `N_uvular` に置き換える（piper-plus と同じ規則） |
| `devoice_vowels(tokens)` | 母音の無声化（`I`、`U`）。**経験則で、既定ではどこでも使わない**（[無声化の経験則](#無声化の経験則devoice_vowels)） |
| `question_marker(text)` | 文末の記号 `$` / `?` / `?!` / `?.` / `?~`（piper-plus と同じ判定） |
| `to_ipa(value, *, n_variants=True, devoice=False, extended=False, separator=None)` | Mecari/OpenJTalk形式の音素を広いIPA表記へ変換。既定はトークン列、separator指定時は文字列。未知音素は黙って捨てず `ValueError`。 |

`to_ipa` は音声学的な長さ、同化、F0を推定しません。表示用の広い転写です。

## piper-plus との対応表

piper-plus の参照先は `src/python_run/piper_plus/phonemize/japanese.py`（推論側）と
`src/python/g2p/piper_plus_g2p/japanese.py`（学習側）で、どちらも同じ規則です（dev ブランチ、2026-12-15 に確認）。

| 項目 | piper-plus（pyopenjtalk） | pymecari.phonemes |
|---|---|---|
| 入力 | `pyopenjtalk.extract_fullcontext(text)` | Mecari の `AnalysisResult`（`prons_pitch`） |
| 音素の種類 | OpenJTalk（a i u e o, A I U E O, N, cl, k ky kw g gy gw s sh z j t ty ch ts d dy n ny h hy f m my y r ry w v p py b by） | 同じ表。無声化母音（大文字）は `devoice=True` のときだけ |
| かな→音素 | OpenJTalk の辞書と `jpcommon_mora_list`（pyopenjtalk-plus は表を追加） | `jpcommon_mora_list` をそのまま（`extended=True` で pyopenjtalk-plus の追加分） |
| 長音「ー」 | 直前の音素を繰り返す | 同じ（文頭・ポーズ直後の「ー」は音素を出さない。そのモーラに付く記号は直前のトークンの後ろに置く。例: 核 1 の `ーか` → `^ ] [ k a $`） |
| 文頭・文末 | `^`、`$`（疑問は `?` `?!` `?.` `?~`、文末の文字で判定） | 同じ（`result.text` の末尾で判定） |
| ポーズ | `pau` → `_` | Mecari の `sil*` と `*` → `_`（連続は 1 つ、先頭と末尾は出さない）。`∅` は何も出さない |
| 句境界 `#` | `a2 == a3 and a2_next == 1` | 同じ条件（[下の注意](#注意-piper-plus-の--はほとんど出ない)を参照） |
| 下降 `]` | `a1 == 0 and a2_next == a2 + 1` | 同じ。A1/A2/A3 は Mecari の句と核から計算 |
| 上昇 `[` | `a2 == 1 and a2_next == 2` | 同じ |
| 判定の単位 | 音素ごとのラベル（子音と母音は同じ A 値、次のラベルが `pau`/`sil` なら `a2_next = -1`） | 同じ形にそろえて、音素ごとに判定 |
| A1 | `a2 - (accent if accent else モーラ数)`、±49 で打ち切り | 同じ式（打ち切りなし） |
| A2 / A3 | 句内の前からの位置 / 後ろからの位置（1〜49） | 同じ式（打ち切りなし） |
| 撥音 `N` | 常に `N_m`（m my b by p py の前）/ `N_n`（n ny t ty d dy ts ch）/ `N_ng`（k ky kw g gy gw）/ `N_uvular`（その他・末尾）。記号は飛ばして次の音素を見る | `to_prosody_symbols` は既定で同じ置換（`n_variants=False` で `N` のまま）。`to_phonemes` は既定で `N` のまま |
| 無声化 | OpenJTalk の規則（`I` `U` など） | Mecari は予測しない。`devoice=True` で簡単な経験則（下記） |
| PUA への変換 | `map_sequence` | しない（piper-plus 側で行う） |

### 注意: piper-plus の `#` はほとんど出ない

OpenJTalk の A3 は「句内の後ろからの位置」（`count - a2 + 1`）なので、`a2 == a3` は句の真ん中のモーラでしか成り立ちません。
`a2_next == 1` と同時に成り立つのは、**1 モーラだけの句**のときだけです。
しかも判定は音素ごとなので、1 モーラ句では子音の直後にも `#` が付きます。
実際に pyopenjtalk-plus 0.4.1 の上で piper-plus の処理を動かすと、次のようになります。

```
今日はいい天気ですね。散歩しましょうか？ → ky o ] [ o w a i [ i t e ] [ N k i d e s U n e _ s a [ N p o sh i m a sh o ] o k a   （# なし）
その目                                    → s o [ n o m # e
この木何の木                              → k o [ n o k i ] [ n a n i n o k # i
```

piper-plus のモデルはこの記号列で学習されているので、`style="piper-plus"`（既定）はこの条件をそのまま再現します。
句の終わりごとに `#` を置く本来の Kurihara らの方式（ESPnet の `pyopenjtalk_g2p_prosody`。elif の連鎖で、`#` は句の最後のモーラの末尾だけ）は、
`style="espnet"` で選べます。

### 無声化の経験則（`devoice_vowels`）

Mecari は無声化を予測しません。`devoice_vowels` は OpenJTalk の規則の再現ではなく、次の簡単な経験則です。

- 対象は `i` と `u` だけ。
- 直前が無声子音（k ky kw s sh t ty ch ts h hy f fy p py）。
- 直後が無声子音か `cl`、または発話の終わり・ポーズ（`pau` `_` `$`）。`?` の前では無声化しない。
- 2 つ続けては無声化しない。`[` `]` `#` `^` は飛ばして前後を見る。

## Mecari のアクセントの扱い

### 要点

`PronPart.accent_type` は**発音パートごとの**値です。そのパートの中で何モーラ目の後に下がるかを、パート内で 1 から数えます。
0 は「このパートの中では下がらない」という意味です。句頭から数えた位置ではありません（根拠は[下](#根拠上流のソース)）。

このため `mora_prosody` は、句の核（OpenJTalk の accent type に相当）を
「句の中で、そのパートより前にあるモーラ数 + パートの `accent_type`」と計算し、句の中で最初に見つかった 0 以外の値を使います。
句の中のどのパートも 0 なら平板（0）です。ただし、アクセント情報の無いパートがあるときは平板とせず「不明」（`None`）にします（次の節）。
`pymecari.types.AccentPhrase.accent_type`（句単位）も同じ換算です。

### アクセント情報の無い句

ピッチ付きモデルの結果でも、上流はラベルを付けないパートに `has_accent=false` を返します
（31 モーラを超える発音。例: `Antidisestablishmentarianismantidisestablishmentarianism`。`mecari/pitch_accent/japanese_allowed_accent_labels.cc` の `ShouldConsiderPitchAccent`）。
このパートは句の途中に入ったまま句が続きますが、その部分の高低は分かりません。そこで次のように扱います（`AccentPhrase.accent_type` の `None` と同じ規則）。

- 句のどのパートにもアクセント情報が無いとき、または核が見つかる前にアクセント情報の無いパートがあるときは、句のアクセントを**不明**にします。
  核がそのパートより前で見つかっていれば、その核を使います。そのパートより後ろで見つかった核は使いません（そのパートに下がり目があったかもしれないため）。
  かなのモーラを持たないパートは数えません。
- 不明な句のモーラは、`MoraProsody.accent_type` と `high` が `None` です。`a1` は A1/A2/A3 の形を保つため、平板と同じ式（`a2 - モーラ数`）の仮の値です。
- `to_prosody_symbols` は、不明な句に `[` と `]` を出しません。句境界の `#` とポーズの `_` は出します。

```
Antidisestablishment...（1 句、不明）    → ^ a N_n ch i d i s e s u t a b u ... z u m u $   （[ も ] もなし）
これは<上の語>です（1 句、核は不明）     → ^ k o r e w a a N_n ch i ... z u m u d e s u $
```

### パートの境界をまたぐ拗音

Mecari の `AppendAsMoras` と同じく、パートが小書きのかな（`ゃ` など）で始まり、前のモーラに付けられるときは、前のモーラにまとめます
（`き` + `ゃく` → `キャ` `ク`）。このときパート内の 1 モーラ目は、まとめた先のモーラとして数えます。
上流はこの位置での句頭を禁止しているので（`IsPhraseStartAllowedForNonSilPrevPron`）、句は分けません。

### 根拠（上流のソース）

上流（`third_party/mecari`、コミット `8c688b865ea15adec1c7d8a7454d5dee6aa8ea95`）の該当箇所です。

- `mecari/pitch_accent/japanese_accent_label.h:26` `// Pitch accent phrase start + mora index.`、
  `:45-47` `EncodeAccentLabel(bool phrase_start, std::uint8_t down_pitch_mora)`：ラベルは句頭フラグと「下がり目のモーラ番号」の組で、サブノード（発音パート）ごとに付きます。
- `mecari/web_demo/mecari_web_demo_core.cc:208` `part.accent_type = accent->type;`：パートごとにそのまま出力しています。
- `mecari/web_demo/ruby_renderer.ts:175` `isDownPitch = accent.downPitch > 0 && i + 1 === accent.downPitch`（`i` はパート内のモーラ番号）と
  `:387-398`（パートをさらに分けて描くときは、描いたモーラ数 `renderedMoras` を引いた位置に下がり目を置く）：パート内の相対位置として扱っています。
- `mecari/pitch_accent/japanese_pitch_accent_annotation_parser.h:75-80`：学習データの書式は `^さ!ん てん ^ごー はち`
  （`^` が句頭、`!` がその直前のモーラの後で下がる）で、パートごとに書きます。`:87` `ValidateSingleDownPitchPerAccentPhrase`
  により、1 つの句の下がり目は 1 つまでです。
- `mecari/pitch_accent/japanese_allowed_accent_labels.cc:57`：`っ`・`ー`・`ん` は下がり目になりません。`:78`：ポーズの後は句頭が必須です。
  `:28`：`*`（未知の発音）は、上流の TTS パイプラインではポーズとして扱います。

## Mecari が予測しないので作らない情報

- 母音の無声化（[経験則](#無声化の経験則devoice_vowels)だけ。既定はオフ）。
- 品詞、活用、呼気段落（OpenJTalk の B〜K 欄に当たる情報）。
- ポーズの長さ。Mecari の `sil-s` / `sil-m` / `sil-l` は区別せず、すべて `_` / `pau` にします。
- フルコンテキストラベルそのもの。

## 実測（pyopenjtalk との一致）

2026-12-15 に、自作の 20 文（日常的な平叙文と疑問文。外来語、数詞、撥音、促音を含む）で測りました。

- pymecari 側: 公式モデル `models-20261212/mecari_prons_pitch.bin.xz` と、ビルドした `libmecari_capi.dylib`（macOS arm64）。
  測定の時点では `pymecari.types` / `Analyzer` がまだ無かったので、C ABI の `mecari_engine_analyze_json` を ctypes で直接呼び、
  契約と同じフィールドを持つ簡易オブジェクトを `phonemes` に渡しました。
- OpenJTalk 側: pyopenjtalk-plus 0.4.1.post10（モジュール名 `pyopenjtalk`、piper-plus が優先して使うもの）。
  音素は `pyopenjtalk.g2p`、記号列は piper-plus の処理をそのまま写したもの（`examples/piper_plus_g2p.py` の `openjtalk_prosody`）。
- 誤り率は、トークン列の編集距離（置換・挿入・削除）を OpenJTalk 側のトークン数で割った値です。

| 比較 | 誤り / トークン数 | 誤り率 | 完全一致した文 |
|---|---|---|---|
| 音素（無声化を区別しない: OpenJTalk 側を小文字にする） | 5 / 695 | 0.72% | 17 / 20 |
| 音素（`devoice=True` の経験則 vs OpenJTalk の無声化） | 10 / 695 | 1.44% | 13 / 20 |
| 音素（無声化なし vs OpenJTalk の無声化） | 28 / 695 | 4.03% | 3 / 20 |
| piper-plus 記号列（無声化を区別しない） | 30 / 878 | 3.42% | 7 / 20 |
| piper-plus 記号列（`devoice=True` vs OpenJTalk） | 34 / 878 | 3.87% | 7 / 20 |

アクセント句の数が一致した文は 16 / 20、句ごとの（モーラ数, 核）がすべて一致した文は 8 / 20 でした
（OpenJTalk の F 欄は平板を「モーラ数」と書くので、比較のときは Mecari の 0 もモーラ数に揃えています。そのため平板と尾高は区別していません）。

主な差（どちらが正しいかの判定ではありません）。

- 読みの違い: 「降りそう」は Mecari が `ふりそう`、OpenJTalk が `おりそう`。「（ピアノを）弾く」は Mecari が `はじく`、OpenJTalk が `ひく`。
  「ヴァイオリン」は Mecari の `prons` モデルが `ばいおりん` と出すので、`v a` ではなく `b a` になる。
- 句の切り方の違い: 「この本は」を Mecari は 1 句、OpenJTalk は 2 句にする。「ありがとうございました」を Mecari は 1 句（核 2）、OpenJTalk は 2 句にする。
- 核の違い: 「日本の」を Mecari は平板、OpenJTalk は 2 とする。「降りそう」「持って行きましょう」「十分」なども異なる。
- 無声化: 経験則は「です」「ます」などの文末や、無声子音にはさまれた i / u には効く。一方で「ですね」の `s U n e`（後ろが有声）のような、OpenJTalk の規則による無声化は再現しない。

20 文だけの簡単な測定なので、傾向を見る目安にとどめてください。

## 関連

- [API リファレンス](API.md)
- [モデル](MODELS.md)
- [README](../README.md)
