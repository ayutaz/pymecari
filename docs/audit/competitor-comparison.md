# 0.5.0 comparator audit

この監査は 2026-12-24 JST に、各プロジェクトの公開 Git リポジトリの `HEAD`
を `git ls-remote <url> HEAD` で取得し、指定したコミットの README、公開 API、
ライセンスを確認した結果である。比較先の主張した性能・精度は pymecari の測定値
として扱わない。実行比較を行っていない項目は「未実測」とする。

## 固定参照点

| プロジェクト | canonical repository / 監査時 HEAD | ライセンス（リポジトリの表示） | pymecari 0.5.0 での位置づけ |
| --- | --- | --- | --- |
| Mecari-rs | [willailora/mecari-rs @ `10c351345744da09f5a06872dd74b191b436cce5`](https://github.com/willailora/mecari-rs/tree/10c351345744da09f5a06872dd74b191b436cce5) | Apache-2.0 | 同一 Mecari モデルを読む別実装。互換性の参照と比較用。 |
| pyopenjtalk-plus | [taihei-05/pyopenjtalk-plus @ `9e4bf25324ac135dfc81ca64aed2fa6a48b83304`](https://github.com/taihei-05/pyopenjtalk-plus/tree/9e4bf25324ac135dfc81ca64aed2fa6a48b83304) | MIT（OpenJTalk の Modified BSD、marine の Apache-2.0 等を同梱） | G2P、正規化、音素アライメント、ユーザー辞書の設計比較。 |
| pyopenjtalk | [r9y9/pyopenjtalk @ `0f0fc44e782a8134cd9a51d80b57b48a7c95bb80`](https://github.com/r9y9/pyopenjtalk/tree/0f0fc44e782a8134cd9a51d80b57b48a7c95bb80) | MIT（OpenJTalk/HTS の帰属は別途） | OpenJTalk 系の基準。Mecari の推論結果と同一指標で順位付けしない。 |
| jpreprocess | [jpreprocess/jpreprocess @ `13ebbb01d127c4e4dbc6ff4d1ee0cd1d0d8cc19e`](https://github.com/jpreprocess/jpreprocess/tree/13ebbb01d127c4e4dbc6ff4d1ee0cd1d0d8cc19e) | BSD-3-Clause | 形態素・正規化・フルコンテキストの設計比較。 |
| SudachiPy | [WorksApplications/SudachiPy @ `6e3d2080fe9d7c0d9336aed7bf843a71653ca041`](https://github.com/WorksApplications/SudachiPy/tree/6e3d2080fe9d7c0d9336aed7bf843a71653ca041) | Apache-2.0 | 形態素解析・分割モード・全フィールド出力の比較。 |
| fugashi | [polm/fugashi @ `1576b66a2bf8173da50e1930791f0dcb96111590`](https://github.com/polm/fugashi/tree/1576b66a2bf8173da50e1930791f0dcb96111590) | MIT（辞書は別ライセンス） | MeCab 辞書、未知語、feature wrapper の比較。 |
| Hugging Face Tokenizers | [huggingface/tokenizers @ `e4211b2c9d8d4e71e8f4979433963f5ecccc4070`](https://github.com/huggingface/tokenizers/tree/e4211b2c9d8d4e71e8f4979433963f5ecccc4070) | Apache-2.0 | Rust/Python の immutable compiled object、GIL 解放、バッチ API の設計参考。日本語解析器の比較対象ではない。 |
| Haqumei | [o24s/haqumei @ `7f9b090d4fd676803776b384bbdebd6f2c9bc735`](https://github.com/o24s/haqumei/tree/7f9b090d4fd676803776b384bbdebd6f2c9bc735) | Apache-2.0（派生部分は NOTICE と個別ライセンスを参照） | 音素・単語対応、未知語、候補、韻律、Rust バッチ処理の比較。 |
| Google Tenji | [google/tenji @ `18dbfae69ce89557cf8c4c9a14490e8ce2849590`](https://github.com/google/tenji/tree/18dbfae69ce89557cf8c4c9a14490e8ce2849590) | Apache-2.0 | 日本語点字の参照実装。pymecari の Tenji 経路は同一固定点を基準に照合する。 |

`tsqyomi` は 2026-12-24 JST の公開 GitHub で独立した canonical repository を
確認できなかった。公開されている統合実装は
[pyopenjtalk-plus の同固定点](https://github.com/taihei-05/pyopenjtalk-plus/blob/9e4bf25324ac135dfc81ca64aed2fa6a48b83304/README.md)
にあり、`load_model()` と `use_tsqyomi=True` の呼び出し、ONNX の追加依存、
ユーザー辞書保護を比較対象として記録する。独立した tsqyomi の SHA、モデル URL、
ライセンスを推測して記載しない。

## 機能別の比較

| 観点 | 既存実装で確認できたもの | 0.5.0 に採用する判断 |
| --- | --- | --- |
| Mecari の互換性 | Mecari-rs は `00416d6` と `models-20261217` の `prons_pitch` について、README 上で 30,978 入力の token、offset、reading、semiotic、flag、accent 一致を報告している。ただし同リポジトリ自身が `readings`、`readings_pitch`、`prons`、`tenji`、強制読み、辞書、aligner を未確認と明記している。 | 0.5.0 の互換証拠は公式 C++/Tenji と pymecari の同一モデル比較で作る。Mecari-rs の公称値は補助資料に留める。 |
| 原文・音素対応 | pyopenjtalk-plus は `run_frontend_detailed()`、`make_phoneme_mapping()`、`g2p_mapping()`、`char_span`（半開区間）を公開し、Haqumei は `g2p_mapping` / `g2p_mapping_detailed` と `is_unknown` / `is_ignored` を提供する。Haqumei は raw whitespace が常に完全保持されるわけではないことも明記している。 | pymecari の `start/end`、`byte_start/byte_end` と音素・モーラの対応を、未定義の挿入・削除を明示して公開する。形態素属性や確率を Mecari の出力として捏造しない。 |
| 韻律・アクセント | Haqumei は `g2p_prosody` / `g2p_mapping_prosody`、ピッチ境界・核を持つ構造化結果を説明している。pyopenjtalk-plus はアクセント句・核・読みを `SurfacePhonemeMapping` に含める。 | Mecari のアクセント句・核だけを公式スキーマの意味で返す。OpenJTalk の full-context label を互換名で追加しない。 |
| 読み候補・未知語 | Haqumei README は `g2p_candidates` と未知語 `unk`、空白等 `sp` を説明する。Mecari-rs は未知語を処理するが候補 API は未対応。 | 上流が候補順位とスコアの意味を保証する場合だけ公開する。単一 lattice を N-best と呼ばない。未知語は explicit flag として出す。 |
| 正規化 | Mecari-rs は `NormalizeAndRewrite` に相当する入力正規化を実装範囲としている。jpreprocess は入力文の正規化を含み、OpenJTalk 互換の差異を README の具体例で説明する。pyopenjtalk-plus は `normalize_mode` に `None` / `NFC` / `NFKC` を持つ。 | pymecari は既存の正規化契約と `original` / normalized span を保ち、別実装の正規化規則を暗黙に取り込まない。差分は固定ケースで記録する。 |
| ユーザー辞書 | pyopenjtalk-plus は辞書同梱、`update_global_jtalk_with_user_dict()`、`unset_user_dict()`、tsqyomi 使用時の protected entry を説明する。Mecari-rs は forced readings と user dictionaries を未実装と明記する。fugashi は任意辞書と `GenericTagger` / feature wrapper を提供する。 | 既存 `ReadingOverride` / `UserDictionary` 契約を優先し、登録・解除・更新・snapshot・cache invalidation をそろえる。品詞や原形を外部辞書から Mecari 結果へ追加しない。 |
| 形態素・フィールド選択 | SudachiPy の `-a` は全フィールドを出力し、分割モード A/B/C と辞書 ID/OOV を CLI で扱う。fugashi は `Tagger`、`GenericTagger`、任意辞書の field wrapper を提供する。 | `fields` は Mecari の実在フィールドだけを選択する。Sudachi/MeCab の品詞・原形を似た名前で追加しない。必要な結果だけを C++/JSON/Python/Arrow へ渡す設計は採用候補。 |
| バッチ・並列 | Haqumei は `*_batch` による複数スレッドの G2P と、長めの chunk の方が効率的という測定を記載する。Mecari-rs は `Model` をスレッド間で共有し `Analyzer` を thread ごとに作る API を説明する。pyopenjtalk-plus はグローバルインスタンスが内部 lock で直列化される制約を README/AGENTS に記載する。 | pymecari の native model共有、worker/thread budget、bounded queue、ordered output を維持し、caller の仕事単位を入力全体に対して安全に測定する。Mecari の文脈依存解析を無断で分割しない。 |
| Python/FFI | Tokenizers は mutable `Tokenizer` と immutable `CompiledTokenizer` を分け、`compile()` 中に GIL を解放する設計を exact source で確認できる。Mecari-rs と Haqumei は Rust 所有モデルを thread で共有する API を採る。 | pymecari の ctypes/C ABI は既存契約を維持し、model read-only と mutable scratch を分離する。Tokenizers の API やゼロコピーをそのまま持ち込まない。 |
| 点字 | Google Tenji README は Mecari Tenji variant → whitespace insertion → rule-based Braille の 2 段階を明記し、`東京の23区` の期待例を掲載する。モデルを memory-map でき thread-safe と説明する。 | `to_kana`、`to_tenji`、kana→点字、点字→ひらがなと位置対応を分離する。Tenji の段階別出力を公式固定点と照合し、かな逆変換から漢字原文を復元できるとは表示しない。 |
| 辞書・モデル配布 | pyopenjtalk-plus は 100MB 超の辞書を wheel に同梱する方針、SudachiPy/fugashi は辞書を別配布する方式、Haqumei は辞書を build 時に埋め込む方式を説明する。 | pymecari の Mecari/Tenji モデルは既存の公式配布・checksum・offline/cache 契約を維持する。比較先の辞書・モデルを同梱しない。 |

## 採用する改善と採用しないもの

今回の比較から、実装に反映するのは次の四点である。

1. `char_span` を含む半開区間の音素アライメントを、原文座標・正規化座標・UTF-8 byte 座標の単位を分けて扱う。
2. `unknown`、`ignored`、空白/無音を区別する明示フラグを追加できる範囲で追加し、入力に存在しない品詞・原形・タイミングを生成しない。
3. 必要な fields だけを native → JSON/ctypes → Python/Arrow に渡す計測可能な経路を維持し、batch は順序を保持した bounded 実装にする。
4. Tenji の段階（読み、分かち書き、Unicode 点字、逆変換）を別結果として検証する。

次は 0.5.0 core に取り込まない。

- OpenJTalk/MeCab の品詞辞書や full-context label を Mecari API に追加すること。
- Mecari-rs の未検証モデル対応を推定で補完すること。
- `tsqyomi` の独立モデル、重み、性能、精度を canonical source がないまま依存へ追加すること。
- Tokenizers の一般向け tokenization API、別形式の tokenizer JSON、または `-O` 等の OpenJTalk CLI 互換。
- 比較先 README にある公称性能を pymecari の性能目標・実測結果として再掲すること。

## 監査の限界と再実行

このファイルは一次ソースの構造・公開 API・ライセンスの read-only 棚卸しであり、
比較先を同一環境にインストールして速度・RSS・精度を再測定したものではない。
ライセンスは各リポジトリの top-level 表示と README の記載を確認した。辞書、モデル、
派生コードのライセンスは本表の一行で完結しないため、採用・同梱前に各リポジトリの
`NOTICE`、submodule、配布物を別監査する。

参照点を更新するときは、次を実行して新しい full SHA を記録し、README と API の
差分を再確認する。

```powershell
git ls-remote https://github.com/willailora/mecari-rs.git HEAD
git ls-remote https://github.com/taihei-05/pyopenjtalk-plus.git HEAD
git ls-remote https://github.com/r9y9/pyopenjtalk.git HEAD
git ls-remote https://github.com/jpreprocess/jpreprocess.git HEAD
git ls-remote https://github.com/WorksApplications/SudachiPy.git HEAD
git ls-remote https://github.com/polm/fugashi.git HEAD
git ls-remote https://github.com/huggingface/tokenizers.git HEAD
git ls-remote https://github.com/o24s/haqumei.git HEAD
git ls-remote https://github.com/google/tenji.git HEAD
```

## カナ出力の実行比較（`da69a3b`）

WSL2 Linux x86-64、Ryzen 9 5900X で、リポジトリ内の
`tests/data/test_sentences.tsv` の normal 44文を使用した。
pymecari 0.4.1.dev47（CPython 3.15.3、prons）のカナモーラを連結し、
別環境の pyopenjtalk-plus 0.4.1.post11（CPython 3.12.16）の
`g2p(kana=True)` と比較。完全一致は0件、双方から Unicode の句読点と
空白だけを除くと28件一致した。[モデルのハッシュと差分 ID](kana-da69a3b.json)
を参照。表記規則が異なり、正解ラベルもないので、16件の相違から
どちらの発音が正しいかは判定できない。速度、品詞、アクセント、
フルコンテキストラベルは比較対象外。

再現時は開発版 wheel の Python で `benchmarks/compare_kana_outputs.py`
を実行し、第1引数に比較先の Python 実行ファイルを指定する。
