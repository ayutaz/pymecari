# アクセント情報の意味と AccentPhrase の組み立て方

対象: C ABI `mecari_engine_analyze_json` が返す `pron_parts[*].{pron,is_special,has_accent,phrase_start,accent_type}`
（`native/include/pymecari/mecari_capi.h`）から、Python の `AccentPhrase`
（`docs/design/python_api_contract.md`）を組み立てる方法。
根拠は上流 `third_party/mecari`（固定コミット `8c688b8`）。パスは `third_party/mecari/mecari/` からの相対パス。

---

## 1. 結論（要点）

1. **`accent_type` はパート（subnode）内での核の位置。** そのパートの先頭から数えたモーラ数（1 始まり）で、0 は「このパートの中に下がり目がない」ことを表す。句全体での位置ではない。
2. 句全体での核の位置は **「同じ句の中で前にある（特殊でない）パートのモーラ数の合計 + そのパートの `accent_type`」**。上流にも同じ計算をしているコードがある（§3.4）。
3. 句の途中のパート（`phrase_start=false`）の `accent_type` は次のどちらか。
   - 核より前、または核を持たない句のパート: `0`
   - 核を含むパート: パート内での位置（> 0）。`phrase_start=false` のパートが `type > 0` を持つことは普通にある（例: `^どくたー >か!ー`）。
   - 核より後のパート: `0`（内部状態は `AfterDownPitch`。出力では `phrase_start=false, type=0` になる）
   - 1 つの句に下がり目は高々 1 つ（Viterbi の遷移制約で保証される）。
4. 特殊パートの扱い:
   - `sil*`（ポーズ）と `*`（不明）: アクセントは付かない（`has_accent=false`）。**句を切る**（直後のアクセント付きパートは必ず `phrase_start=true` になる）。どの句にも入れない。
   - `∅`: アクセントは付かない。**句を切らない**（句境界の判定でも無いものとして扱われる）。どの句にも入れない（モーラ 0）。
5. 平板とアクセント情報なしの区別: `has_accent=false` なら情報なし。`has_accent=true` かつ `accent_type=0` は「このパートに下がり目なし」。句の `accent_type` は、句の中にアクセント付きパートが 1 つも無ければ `None`、あれば核の位置（無ければ `0` = 平板）。ただし、かなを含むのに `has_accent=false` の通常パート（31 モーラ超など）が核より前にあれば `None`（その部分に下がり目があったかもしれない。2026-12-15 に uMecari の提案で変更、§4 の 2）。モデルにピッチが無い場合（`has_pitch_accent=false`）は全パートが `has_accent=false` で、`accent_phrases` は `()`。
6. 1 トークンの中で句が切れることは構造上あり得る（パートごとに独立にラベルが付く。複数の lattice ノードが 1 トークンにまとめられることもある）。その場合、そのトークンは前後両方の句の `token_indices` に入り、`text`/`start`/`end` は重なる（§2.3）。

---

## 2. Python 側のアルゴリズム

### 2.1 前提

- 入力: `AnalysisResult.text`（元テキスト）、`tokens`（`Token` のタプル）、`has_pitch_accent`。
- `PronPart.moras` は `mecari_split_moras_json` の結果で、**かな以外の文字も 1 コードポイントずつ要素になる**（`kYieldNonMoraAsIndividualCodePoints`）。一方 `accent_type` の基準は `LengthInMora`（`kOmitNonMora`、かなと「ー」だけを数える）。そのため、句の `moras` を作るときはかなのモーラだけを残す。
- モーラの分割は**パートごと**に行う（パートをつないでから分割しない）。上流の `AppendAsMoras` は、パートの先頭にある拗音（ゃゅょ等）を前のパートの最後のモーラにくっつける。つなぎ目でこれが起きると、`LengthInMora(part)` の合計とずれて核の位置が 1 つずれる。`accent_type` は `LengthInMora(subnode.pron())` を基準にしている（`pitch_accent/japanese_analyzer_with_linear_accent_scorer.h:263`）ので、パートごとに数えれば一致する。

### 2.2 擬似コード

```python
def _is_kana_mora(m: str) -> bool:
    # japanese_moras.cc の IsKana と同じ判定（先頭のコードポイントで判定）
    c = m[0]
    return ("ぁ" <= c <= "ゖ") or ("ァ" <= c <= "ヺ") or c == "ー"

def _is_pause_like(pron: str) -> bool:
    # japanese_allowed_accent_labels.cc の IsSilPron と同じ: "sil*" と "*"
    return pron.startswith("sil") or pron == "*"

def _is_empty_pron(pron: str) -> bool:
    return pron == "∅" or pron == ""

def build_accent_phrases(text, tokens, has_pitch_accent) -> tuple[AccentPhrase, ...]:
    if not has_pitch_accent:
        return ()
    phrases = []
    cur = None   # 組み立て中の句。None なら開いている句がない

    def open_phrase():
        return dict(token_indices=[], prons=[], moras=[], n_moras=0,
                    nucleus=None, any_accent=False, unknown_before_nucleus=False)

    def close_phrase():
        nonlocal cur
        if cur is not None and cur["prons"]:
            if not cur["any_accent"] or cur["unknown_before_nucleus"]:
                accent_type = None              # アクセント付きパートが無い、または核より前に情報の無いパートがある → 不明
            elif cur["nucleus"] is None:
                accent_type = 0                 # 平板
            else:
                accent_type = cur["nucleus"]    # 句頭から 1 始まり
            first, last = cur["token_indices"][0], cur["token_indices"][-1]
            start, end = tokens[first].start, tokens[last].end
            phrases.append(AccentPhrase(
                text=text[start:end],
                pron="".join(cur["prons"]),
                moras=tuple(cur["moras"]),
                accent_type=accent_type,
                start=start, end=end,
                token_indices=tuple(range(first, last + 1)),
            ))
        cur = None

    for ti, tok in enumerate(tokens):
        for p in tok.pron_parts:
            if _is_pause_like(p.pron):          # sil*, * : 句を切る。句には入れない
                close_phrase()
                continue
            if _is_empty_pron(p.pron):          # ∅ : 句を切らず、句にも入れない
                continue
            # 普通のパート（has_accent=false でもここに来る。例: 31 モーラ超、かなを含まない pron）
            if p.has_accent and p.phrase_start:
                close_phrase()
                cur = open_phrase()
            elif cur is None:
                cur = open_phrase()             # phrase_start が無い先頭パートは、暗黙に句を始める
            part_moras = [m for m in p.moras if _is_kana_mora(m)]   # == count_moras(p.pron)
            n = len(part_moras)
            if p.has_accent:
                cur["any_accent"] = True
                t = p.accent_type or 0
                if t > 0 and cur["nucleus"] is None and not cur["unknown_before_nucleus"]:
                    # 2 つ目以降の核は無視する（モデル出力では起きない）。情報の無いパートより後ろの核も使わない
                    cur["nucleus"] = cur["n_moras"] + min(t, n)   # min は念のための範囲制限
            elif n > 0 and cur["nucleus"] is None:
                cur["unknown_before_nucleus"] = True      # この部分の高低は不明（下がり目があったかもしれない）
            cur["prons"].append(p.pron)
            cur["moras"].extend(part_moras)
            cur["n_moras"] += n
            if not cur["token_indices"] or cur["token_indices"][-1] != ti:
                cur["token_indices"].append(ti)
    close_phrase()
    return tuple(phrases)
```

### 2.3 各フィールドの決め方（補足）

| フィールド | 作り方 |
|---|---|
| 句の区切り | アクセント付きパートの `phrase_start=true` で新しい句を始める。`sil*` / `*` で今の句を閉じる。`∅` は無視する。最初のパートに `phrase_start` が無ければ、暗黙に句を始める。 |
| `pron` | 句に入れた（特殊でない）パートの `pron` をそのままつなぐ（かな以外の文字も残す）。`Token.pron`（特殊でないパートの pron をつないだもの）と同じ方針。 |
| `moras` | パートごとの `moras` から、かなのモーラだけを残してつなぐ。`len(moras)` はパートごとの `count_moras` の合計に等しい。 |
| `accent_type` | `None`: 句の中にアクセント付きパートが無い、または核が見つかる前に、かなを含むのに `has_accent=false` のパートがある。`0`: アクセント付きパートはあるが下がり目が無い（平板）。`k`（1 ≤ k ≤ len(moras)）: 句頭から k 番目のモーラの直後で下がる。k = (核を含むパートより前にある、句の中のパートのモーラ数) + そのパートの `accent_type`。 |
| `token_indices` | 句にパートを入れた最初のトークンから最後のトークンまでの連続した範囲。間に挟まった `∅` だけのトークン（例: `＝`）も範囲に入る（`text` との整合のため）。句の外側にある `∅` / `sil` だけのトークン（句読点など）は入らない。 |
| `start` / `end` / `text` | `start = tokens[first].start`、`end = tokens[last].end`、`text = 元テキスト[start:end]`。先頭トークンの `leading_whitespace` は含めない。間の空白は含める。 |
| トークンの内側で句が切れる場合 | そのトークンは両方の句の `token_indices` に入る。両方の句の `text` にトークンの表層形全体が入り、`[start, end)` は重なる。C ABI はパートと表層形の対応を返さないので、表層形を分けることはできない。 |

### 2.4 例

| 入力パート | 句 | pron / moras | accent_type |
|---|---|---|---|
| `^ぐれぶ(type=2)`, `>さん(type=0)` | 1 つ | ぐれぶさん / ぐ,れ,ぶ,さ,ん | 2 |
| `^どくたー(0)`, `>かー(1)` | 1 つ | どくたーかー / 6 モーラ | 4 + 1 = 5 |
| `^どくたー(3)`, `>かー(0)` | 1 つ | 同上 | 3 |
| 1 パート `^とがてむる(1)` | 1 つ | とがてむる | 1 |
| `^じゃん(1)`, `∅`（＝）, `^に(0)` | 2 つ | じゃん / に | 1 / 0。＝ トークンはどちらにも入らない（後ろの句は `phrase_start` で始まり、＝ は前の句の最後のトークンより後にある） |
| `^きょう(1)`, `sil-s`（、）, `^いい(1)` | 2 つ | | 1 / 1。「、」はどちらにも入らない |
| モデルにピッチが無い | なし | | `accent_phrases == ()` |

（`^ぐれ!ぶ >さん` は `corpus_to_ltsv_test.cc:71`、`^どくたー >か!ー` / `^どくた!ー >かー` は `corpus/resegment_sentence_test.cc:72,114` にある上流の注釈例。`!` の前にあるモーラが下がり目。）

---

## 3. 上流の根拠

### 3.1 type はパート内の下がり目の位置（0..パートのモーラ数）

`pitch_accent/japanese_accent_label.h:26-48` の定義:

```cpp
// Pitch accent phrase start + mora index.
struct JapaneseAccentLabel { bool phrase_start; std::uint8_t type; ... };
inline std::uint8_t EncodeAccentLabel(bool phrase_start, std::uint8_t down_pitch_mora) {
  return static_cast<std::uint8_t>((down_pitch_mora << 1) | phrase_start);
}
```

`pitch_accent/japanese_accent_state.h:79-84`: 状態の数は**その subnode のモーラ数**で決まる。

```cpp
// For a subnode with `mora_count` moras, regular state IDs are encoded as
// `(down_pitch << 1) | phrase_start` for `down_pitch` in [0, mora_count],
```

`pitch_accent/japanese_accent_feature_extractor.cc`（`InitFeatureVectors`, 915 行付近）: 候補の数は `2 * (num_moras + 1)`。`num_moras` は**その subnode の** `SplitIntoMoras(subnode.pron())` の数。下がり目は `moras[down_pitch - 1]` で判定する（ん・ー・っ は下がり目にできない: `IsPossibleDownPitchMora`、`japanese_allowed_accent_labels.cc:57`）。

`corpus/fix_ja_sentence_accents.cc:33-46`（`FixOutOfBoundsAccents`）: `type > LengthInMora(part.pron())` を「範囲外」として直す。範囲の上限はパートのモーラ数。

`corpus/fix_ja_sentence_accents.cc:51-68`（`ShiftAccentLeft`）: 下がり目を前のパートへ移すとき、`prev_part.type = LengthInMora(prev_part.pron())`（前のパートの最後のモーラ）にする。句全体での位置だったら、こうはならない。

`tools/fixup_corpus_prons_main.cc:80-97`: 長音で始まるパートを前のパートに結合するとき、`prev.type = LengthInMora(prev.pron()) + part.type`。パート内での位置を結合後のパート内での位置に直している。

`pitch_accent/japanese_pitch_accent_annotation_parser.cc`（`ParsePronPartWithInlineAccent`）: 注釈 `!` の type は `LengthInMora(pron_part_str.substr(0, inline_down_pitch_pos))`、つまりパートの先頭から `!` までのモーラ数。

### 3.2 句の途中のパートの値（0 か、パート内の位置）と下がり目は句に 1 つ

`pitch_accent/japanese_accent_state.h:35-46, 113-119`:

```cpp
// - `AfterDownPitch()`: a state with `phrase_start=false, type=0` for a subnode where a
//   down-pitch (`type > 0`) has already occurred earlier in the same accent phrase.
constexpr bool CanTransitionTo(JapaneseAccentState next) const {
  if (next.phrase_start()) return true;
  return has_down_pitch_in_phrase() ? next.is_after_down_pitch()
                                    : !next.is_after_down_pitch();
}
```

`type()` は `AfterDownPitch` のとき 0 を返す（同 102-104 行）。出力は `pitch_accent/japanese_analyzer_with_linear_accent_scorer.h:660-661`:

```cpp
subnode.accent_label->set_predicted_accent(
    viterbi_state.state.phrase_start(), viterbi_state.state.type());
```

このため、核より後のパートは `(phrase_start=false, type=0)` で出力され、核より前のパートと見分けがつかない（区別は句の中で核がすでに出たかどうかで付ける）。下がり目が句に 2 つあると遷移できない。コーパス側にも `ValidateSingleDownPitchPerAccentPhrase`（annotation_parser.cc）がある。

### 3.3 ruby_renderer.ts の描画

`web_demo/ruby_renderer.ts:171-178`: 下がり目の印 `!` を付けるのは、**そのパートの**モーラ列の `i + 1 === accent.downPitch` の位置。`downPitch` にはそのパートの `accentType` がそのまま入る（230 行。トークン全体を 1 つにまとめて描画する経路）。

```ts
const moras = provider.splitIntoMorasForRuby(displayPron);   // このパートだけのモーラ
const isDownPitch = accent.downPitch > 0 && i + 1 === accent.downPitch;
```

表層形との対応ごとに細かく描画する経路（383-401 行）でも、パートの中でここまでに描いたモーラ数 `renderedMoras` を引いて `accentType - renderedMoras` にしているだけで、前のパートのモーラ数は足さない。描画は「パートごとに ^ と ! の印を付ける」だけで、句全体の高低は計算していない。句全体の高低は「句頭から核まで（2 モーラ目以降）が高く、核の後で下がる」という一般的な解釈で、Python 側でも同じ前提で句の核位置を出す。

### 3.4 上流自身が句全体（絶対位置）へ直しているコード

`importers/convert_mozc_dic_main.cc:184-243`（`AssignLexicalAccentWithMecari`）:

```cpp
size_t cur_len = 0;
for (const JapaneseNodeMecari* node : best_path) {
  for (const JapaneseSubNodeWithAccentLabel& subnode : node->subnodes) {
    if (IsSpecialPron(subnode.pron())) continue;
    if (subnode.predicted_accent().has_value() &&
        subnode.predicted_accent()->type != 0) {
      down_pitch_positions.push_back(cur_len + subnode.predicted_accent()->type);
    }
    cur_len += LengthInMora(subnode.pron());
  }
}
```

ここから次のことが分かる。

- 絶対位置 = 前のパートの `LengthInMora` の合計 + `type`。
- 特殊発音（`∅`, `*`, `sil*`）は数えない。
- アクセントの無い特殊でない subnode のモーラも `cur_len` に数える。

§2.2 のアルゴリズムは、これを「句頭からの位置」に直したもの。

### 3.5 特殊パート・句境界の規則

`pitch_accent/japanese_allowed_accent_labels.cc`:

- `ShouldConsiderPitchAccent`（41 行）: `sil*`、`*`、`∅`、および 31 モーラ超（93 バイト超）の pron にはラベルを付けない → JSON では `has_accent=false`。`SplitIntoMoras` が空（かなを含まない pron）の場合も付かない（`japanese_accent_feature_extractor.cc` 1000 行付近の `if (moras.empty()) continue;`）。
- `IsSilPron`（27 行）: `sil*` と `*`（「TTS ではポーズに変換するのでポーズとして扱う」とコメントがある）。
- `JapaneseAccentPhraseBeginRuleIterator::Advance`（68-83 行）:
  - `∅` → `kForbidden` を返し、`prev_pron_` も更新しない（境界の判定で `∅` を無いものとして扱う）。
  - 直前が sil/`*` → `kRequired`（**次のパートで必ず句が始まる**）。
  - 平仮名の拗音で始まるパートは、直前が「ん」で終わる場合を除いて句を始められない（`kForbidden`）。
- ラベルの無い subnode は Viterbi で飛ばされる（`AdvanceToNextLabeledSubnode` / `SkipSubnodesWithoutAccentLabel`、analyzer h:56,71）。そのため、`∅` や 31 モーラ超の部分をまたいで句が続くことがある。
- 最初のラベル付き subnode は `phrase_start=true` の候補が優先され、それが許されないときだけ `false` になる（analyzer h:304-330）→ Python 側で「暗黙の句頭」の処理が必要。

`is_foreign_script` はアクセントの計算に関係しない（`web_demo/mecari_web_demo_core.cc:195-202` で表層形から決まるフラグで、ruby_renderer がカタカナで表示するかどうかを切り替えるのに使うだけ）。半角英字などの長い外来語を音写して 31 モーラを超えると、アクセントが付かない（`ShouldConsiderPitchAccent` のコメント）。

句読点そのものはモーラに数えない。辞書・モデル上は `sil-*` / `∅` の発音を持つトークンとして出てくるので、§2.2 の規則（sil は句を切る、∅ は無視）で扱える。

### 3.6 JSON への写し方と None/0

`web_demo/mecari_web_demo_core.cc:192-213`（`AppendSubnodePronParts`）: `subnode.accent()`（予測値、無ければ oracle）が値を持つときだけ `has_accent=true, phrase_start, accent_type=type` を入れる。既定値は `has_accent=false, phrase_start=false, accent_type=0`（`mecari_web_demo_core.h:79-81`）。ピッチの無いモデルでは `kIncludePredictedAccents=false` になる（同 702 行）。そのため、`has_accent=false` の `accent_type=0` には意味がない。Python の `PronPart.accent_type=None` は契約どおり。

### 3.7 トークンの内側での句境界

- ラベルは subnode（=パート）ごとに独立に付き、境界の規則（§3.5）もパート単位なので、トークンの 2 つ目以降のパートが `phrase_start=true` になることは構造上許される。
- `ExtractTokens`（`mecari_web_demo_core.cc:215-282`）は、正規化で分けられない元文字（例: `㈱` → `株式会社`）に対応する複数の lattice ノードを 1 トークンにまとめ、パートを足し合わせる。各ノードの先頭パートに句頭が来ても不思議ではない。
- ruby_renderer もパートごとに `^` を付ける（`appendWholeTextToken` 218-249 行）ので、トークンの内側の句頭を想定している。
- ruby_renderer_test.ts の `３月１日`（`さんがつ ^1` / `ついたち >4`）は手で作ったテスト用データで、モデル出力の例ではない（`>4` の下がり目が 2 つ目なので、モデル出力ではあり得ない）。

---

## 4. 不確かな点

1. **実モデルで確かめた範囲。** この文書は native エンジンができる前に、上流のソースだけから書いた。今は native エンジン（`native/src/`）と公式モデルで次を確かめている。
   - 統合テストは、解析結果ごとに `AccentPhrase` の不変条件を確かめる（`token_indices` が連続、`text`/`start`/`end` が元テキストと一致、`moras` がかなのモーラだけ、`accent_type` が `None` か `0..len(moras)`、隣の句と重なるのはトークン 1 つまで。`tests/integration/conftest.py` の `check_accent_phrases`）。
   - 31 モーラを超える語のパートだけが `has_accent=false` になり、句が `None` になる（§4 の 2）。
   - `accent_type > 0` かつ `phrase_start=false` のパート、トークンの内側の句頭、`∅` をまたぐ句が実際に出るかは、まだ個別には確かめていない。<!-- TODO(verify): 実モデルの出力でこの 3 つの例を探して記録する -->
2. **アクセントの無い特殊でないパート（31 モーラ超など）が句の途中に入る場合。** 上流の Viterbi はこれを飛ばして句を続ける。`convert_mozc_dic_main.cc` もそのモーラを位置に数えるので、本設計では句に入れてモーラも数える。その部分の高低は不明なので、**核がその部分より前で見つかっていなければ句を `None`（不明）にする**（2026-12-15、uMecari の提案で変更。以前は `0` か、その部分より後ろの核を返していた）。実モデルでは `これはAntidisestablishmentarianismantidisestablishmentarianismです` が 1 句になり、長い語のパートだけが `has_accent=false` になる（`tests/integration/test_phonemes_models.py`）。かなを含まないパートは高低を隠さないので数えない。`pymecari.phonemes` も同じ規則で、不明な句には `[` / `]` を出さない。
3. **句頭のモーラの高低（1 モーラ目が低いか）、および核の直後が ん・ー・っ の場合の扱い**は、AccentPhrase の範囲外とする（`accent_type` だけを返す）。上流は ん・ー・っ を下がり目にしない（`IsPossibleDownPitchMora`）ので、`moras[k-1]` がこれらになることは無いはず。
4. **`token_indices` と `text` の重なり。** トークンの内側で句が切れたとき、2 つの句の `text` を単純につなぐとトークンが重複する。これは仕様として文書化する（`AccentPhrase` の docstring に書く）。
5. **`∅` だけのトークンが句の内側にある場合**、`token_indices` に入れる（連続した範囲）と決めた。パートを入れたトークンだけにする案もある。`text` との整合を優先した。
6. **2 つ目の核は無視する。** 予測では起きない。ただし、注釈を制約として解析するとき（`Analyzer.analyze_with` / `analyze_markup`、C ABI v1 minor 3）は、注釈のアクセント（oracle）が予測と混ざるので、無いとは言い切れない。そのときは最初の核を採る。
