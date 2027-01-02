# v0.7.0 上流・依存監査

調査日 2027-01-01 JST。対象は v0.6.0 の固定版から v0.7.0 作業ブランチへ取り込む候補である。ここでいう最新は調査時点の各リポジトリの `main` を指し、公開モデルの最新タグとは分けて記録する。

## 判定の概要

| 対象 | v0.6.0 固定 | 調査時点の候補 | v0.7.0 判定 |
|---|---|---|---|
| Mecari | `651b2de4fb15f51c9ceccc2aceebbc10442ab7a1` | `4c44452e73ad097f327999efd3e6e4d7a26811dd` | **取り込み済み**。[公開前監査](v070.md)に C ABI と互換試験の結果を記録 |
| Tenji | `0c520aff1f204b4269c8ab4ac0360f7e3a1be3b2` | 同じ | **固定を維持**。最終確認時に進んだ1件の判定は末尾を参照 |
| gloop | `ecf1492b40015f1958f4cf2f66a25ed0c64ddc4b` | `22bea88fbe1a557c0da05cbd032b3e9c1cec2d5f` | **Mecari候補に合わせる**。15コミット、30ファイル差分を含めてビルド済み |
| subako-nlp | `56c1f956ba336cbff24255c93a65836b8e9fe93d` | `44921e5e8d7a62875551f6dbada50edb667d1943` | **Mecari候補に合わせる**。5コミット、27ファイル差分を含めてビルド済み |
| Mecari モデル | `models-20261226` | 最新タグも同じ | **8ファイルのサイズ・SHA-256一致** |
| Tenji モデル | `models-20261227` | 最新タグも同じ | **変更なし** |

監査は次の読み取り専用コマンドで再現できる。

```bash
python scripts/audit_upstream.py snapshot --candidate --output .cache/inventory.json
python scripts/check_upstream_updates.py \
  --snapshot .cache/inventory.json \
  --manifest docs/audit/model-assets-v0.7.0.json \
  --output .cache/upstream.json
gh api repos/google/mecari/compare/651b2de4fb15f51c9ceccc2aceebbc10442ab7a1...main
gh api repos/google/subako-nlp/compare/56c1f956ba336cbff24255c93a65836b8e9fe93d...44921e5e8d7a62875551f6dbada50edb667d1943
gh api repos/abseil/gloop/compare/ecf1492b40015f1958f4cf2f66a25ed0c64ddc4b...22bea88fbe1a557c0da05cbd032b3e9c1cec2d5f
```

この時点の監視結果は `status=drift` である。これは固定版に対して上流が進んだという通知であり、採用済みや互換性合格を意味しない。モデルのタグ、サイズ、SHA-256はすべて `unchanged` だった。

## Mecari 4コミットの差分

固定版からの差分は次の4コミットである。

1. `2f291c5a` は WebAssembly デモの `analyze` 2引数オーバーロードを戻す変更で、pymecari の C ABI には直接関係しない。
2. `0bfeb424` は内部整理である。出力契約への影響を前提にしない。
3. `be4514a5` は未信頼モデル向けの検証強化である。外側と内部の FlatBuffers、Marisa trie と `ShrunkArray` ヘッダーを早期に検証し、サイズ付き `BuildFromRoot(buffer, size)` と全payload検証用 `Validate()` を追加した。
4. `4c44452e` はファイルの read、write、close エラーを `Status` / `StatusOr` として返す変更である。

`Validate()` は全payloadを検査するが、外側のFlatBuffer境界検証と内部Marisa trieの全検査を単独で置き換えない。サイズ付き読み込み、信頼できる配布元のSHA-256照合、必要時のプロセス隔離を併用する。pymecari側では、破損・切り詰め・巨大サイズ・権限・ディスクエラーを従来の例外契約に変換し、標準推論経路へ常時の重い全検査を追加しない方針である。

上流の変更には、数値接尾辞 `波` の辞書追加、外国語からかなへの変換、ファイルI/O、FlatBuffers検証、語彙・アクセントのテスト追加も含まれる。既存モデルの出力を変更する差分は、公開評価セットと公式CLI比較で差分を記録してから採用する。

## 依存の組み合わせとパッチ

`MODULE.bazel` の依存差分は gloop と subako-nlp の2つである。更新前のpymecariパッチは旧依存向けに書かれていたため、検証用コピーで次を確認した。

- `0013-subako-lookup-memo.patch` は新しい `feature_indexer.cc` の include 位置が変わるため、`<cstring>` を含むハンクの位置を更新すれば適用できる。変更後のコードは lookup cache の挙動を変えるため、通常の5モデル比較と学習キットを別々に実行する。
- `0016-dependency-safety.patch` は `xz_encoder_callback.patch` と `marisa_empty_copy.patch` を含む新しい `MODULE.bazel` に適用できる。
- `0017-windows-stat.patch` は新しいファイル読み込み処理で Windows CRT のモード判定を補う。`a9041bd` の Windows x64 と ARM64 の両方で `S_ISDIR` と `S_ISREG` が未定義となった。
- `0018-reuse-feature-keys.patch` は文中の同じ位置を共有する候補について、文字の特徴量を再利用する。`277d9a3` からは0013の一括検索も使う。上流更新時は両方を適用し、文頭の左側の範囲、重複する特徴量とその順序を確認する。比較用 CLI はこのパッチを外してビルドし、5モデルの候補順位と診断出力も照合する。[測定記録](../benchmarks/v0.7.0-perf.md#native-feature-reuse)を参照。
- 旧依存向けのままのパッチ適用を成功扱いにしてはいけない。パッチ適用ログ、Bazelの依存解決、ネイティブテスト、ASan/UBSan/TSanを同じ作業木で保存する。
- subako-nlp の後続コミット `546599a4` の binary MaxEnt 損失修正は、Mecariの選択した依存組み合わせに含まれるかを確認してから別途判断する。現時点で強制的に追加しない。

gloop と subako-nlp はそれぞれ Apache-2.0 としてGitHub APIで確認した。MecariとTenjiもApache-2.0である。依存の静的リンク部分、Bazel lock、SBOMの確認範囲と限界は[配布物の監査](v070-platform-audit.md)に記録した。

## モデルとTenji

`docs/audit/model-assets-v0.7.0.json` は Mecari 7ファイルとTenji 1ファイルを記録する。調査時点で次のすべてが一致した。

- Mecari `models-20261226` 7ファイルのファイル名、サイズ、SHA-256
- Tenji `models-20261227` の `ja_tenji_whitespace.bin` のサイズ、SHA-256
- `native/UPSTREAM_COMMIT` と submodule のMecari SHA

モデルタグに新しいものがないため、モデルだけを更新する変更は作らない。上流ソースだけを更新するとモデルと実装の組み合わせが変わり得るので、8モデルのオンライン・オフライン・空キャッシュ・破損キャッシュ試験を再実行する。

## 安全性と互換性の受け入れ条件

| 状態 | 受け入れ条件 |
|---|---|
| 取り込み前 | submodule、`native/UPSTREAM_COMMIT`、依存SHA、パッチの適用ログが一致する |
| ネイティブ | C ABIの既存57件、Tenji、公式CLI比較、native/gtest、Python結合試験が同一SHAで成功する |
| 破損モデル | 切り詰め、サイズ不整合、FlatBuffers不正、Marisa/ShrunkArray不正、SHA不一致を成功扱いにしない |
| 性能 | 通常のtop-1推論の起動・推論・メモリをv0.6.0と同じ条件で比較する。Validateは別計測にする |
| 学習 | x86_64/aarch64のキットで入力検証、学習、量子化、再読込、固定評価を実行する |
| 配布 | wheel/sdistのモデル取得、オフライン再利用、ファイル権限、依存ライセンス、SBOMを確認する |

## 最終候補の再確認

2027-01-01 の最初の再取得では、Mecari `main` は `4c44452e73ad097f327999efd3e6e4d7a26811dd` のままで、v0.7候補との差分はゼロだった。Tenji `main` も `0c520aff1f204b4269c8ab4ac0360f7e3a1be3b2` のままである。一次ソースの `git ls-remote` では、Mecari の `models-20261226` tag object は `f4c48173fb74ce88c367d1ecaa640b2e8b1fa65e`、Tenji の `models-20261227` tag object は `18dbfae69ce89557cf8c4c9a14490e8ce2849590` だった。モデルの最新公開タグは Mecari `models-20261226` と Tenji `models-20261227` で、候補の8ファイルのpinを変更する理由はない。

依存の最新HEADは候補より進んでいる。Subako NLP は `546599a48ff0dd9e43ff469b10dc6209c5e7b4ac` の1コミット先で、binary MaxEntのclass 1のcross-entropy loss floorを修正している。Gloopは `697cb9aa37ed295c2f080124eec7cbab5315b14f` の3コミット先で、rollback、SWIG整理、内部変更を含む。どちらもMecari `4c44452e` が指定する依存ではない。学習結果、ABI、パッチ適用、全プラットフォームの回帰を別途確認するまで候補へ取り込まない。

候補コミット [`be76abe`](https://github.com/ayutaz/pymecari/commit/be76abea14bf68581f58a81c07d59e6d365d5697) のActionsでは、Linux x86_64 とaarch64の5モデル公式CLI比較が成功し、同じrunの統合テストとオフライン・モデルなし試験も成功した。

- [Linux x86_64 CLI比較](https://github.com/ayutaz/pymecari/actions/runs/53110453213/job/164462984584) 成功
- [Linux aarch64 CLI比較](https://github.com/ayutaz/pymecari/actions/runs/53110453213/job/164462984588) 成功
- [統合・オフライン試験](https://github.com/ayutaz/pymecari/actions/runs/53110447503/job/164465850381) 成功

## 取り込み後の確認

`4c44452e` のサイズ付き読み込みと `Validate()` を C ABI と Python に接続した。
テンプレート引数のマクロ展開と Windows の CRT 互換の修正を含む `a6e6bd1` で
ネイティブ試験を実行し、WSL2 で5モデルが各411件の公式 CLI 比較に合格した。
`137b383` は同じネイティブソースを使用する。配布物を含む判定は
[公開前監査](v070.md) でコミットごとに記録する。

Tenji と公開モデルは変更していない。上流 WebAssembly 修正の適用範囲は
[ブラウザ対応の調査](simd.md)を参照。Google への Issue / PR は作成していない。

## 11:18 UTC の検出と判断

2027-01-01 11:18 UTC の再取得では [Tenji の1コミット](https://github.com/google/tenji/compare/0c520aff1f204b4269c8ab4ac0360f7e3a1be3b2...514f4f390245629c99d7dd96f97133041c63d9c3)
だけに変更を検出した（`drift`、終了コード1、取得エラー0）。Mecari の固定版、
2つのモデルタグと8ファイルのサイズ・ハッシュに変化はなかった。

- `MODULE.bazel` の依存更新はルートの Mecari、Gloop、Subako の選択と一致する。
  ライセンスファイルの変更はない。
- `tenji_tsv_reader.cc` は辞書生成ツールの依存で、`ReadLine` から直接
  `StatusOr<bool>` を受け取るようになった。従来も Mecari `4c44452e` の
  `mecari/filesystem.h` の互換層が失敗を保存し、読込後に `file->status()`
  を確認する。推論時に利用者のTSVを読む経路ではない。
- `tenji/whitespace` の BUILD、コーパス入出力、学習・テスト分割は
  `mecari_capi` と公式 `mecari_analyze_main` の依存グラフに含まれない。

Ubuntu 24.04 WSL2 x86_64、Ryzen 9 5900X、Clang 18.1.3 で
[検証した sdist](v070-platform-audit.md) を別ディレクトリに展開し、
`patches/0007-tenji-dependency.patch` の固定値だけを `514f4f39` に差し替えた。
Bazel の外部ツリーで実際に読込コードが変わったことを確認した。
同じ `--config=opt` で次の3ファイルを `cmp` で比較し、すべて一致した。

| ファイル | 両版に共通する SHA-256 |
|---|---|
| `tenji_data.bin` | `8fd356b90742a9be8791a0fff9c9c8a238f450098c4f507fba81378221cc9b9b` |
| `tenji_to_kana_data.bin` | `88a0a9bb2c6d904c4342e60fd3f031bf3a706e7d4084630121aa39556d2778de` |
| `libmecari_capi.so` | `bbdc682a8e3cb9933e2af30fe5b441654e558c6e0ac83ca74e7ba0fd2c9d4b62` |

次のコマンドで新しい Tenji を使う試験を再実行し、両ターゲットが通過した。
`MECARI_TEST_MODEL_DIR` は展開済みの `models-20261226` に設定する。

```bash
python3 scripts/build_native.py --test --bazel-arg=--jobs=2 \
  --bazel-arg=--local_resources=cpu=2 --bazel-arg=--nocache_test_results
```

今回の配布物への反映は不要と判定し、6 wheel と公式参照試験で検証した
`0c520aff` を維持した。`514f4f39` での確認範囲は上記 Linux ビルドに限る。
Mecari の一時互換層が削除される場合には両方の更新が必要となる。

## 2027-01-02の再確認

[上流2コミットの変更](https://github.com/google/mecari/compare/4c44452e73ad097f327999efd3e6e4d7a26811dd...b8abaefd8b6715b97df17ca70ef56a87219d4def)を、候補の固定を動かさずに別の作業ディレクトリで確認した。
Mecari の `b3c1e73` は空白とラティスの接続を修正し、`b8abaef` は古いファイル操作APIを削除した。
前者はパッチ0015と目的が重なるが、同じ結果にはならない。
`check_upstream_updates.py` はソースの更新を検出した。Mecari 7ファイルとTenji 1ファイルの最新タグ、配布サイズ、SHA-256は台帳と一致した。

| Mecari | Tenji | 空白処理 | Linuxでの結果 |
|---|---|---|---|
| 4c44452e | 0c520aff | 0015を適用 | 基準。ライブラリとCLIをビルド、4ターゲット合格 |
| b8abaefd | 0c520aff | 0015を外す | Tenjiが旧ファイルAPIを呼び出すためコンパイル失敗 |
| b8abaefd | 514f4f39 | 0015を外す | ライブラリとCLIをビルド、4ターゲット合格。境界例の出力が変化 |

環境は WSL2 Ubuntu 24.04.3 x86_64、Ryzen 9 5900X、CPython 3.12.16、clang 18.1.3、Bazel opt。
テストは `//pymecari_native/tests:all` の2件、`//mecari:japanese_lattice_populator_test`、`//mecari:filesystem_test`。
両方を更新した版と基準版で、公式5モデルそれぞれの `analyze(text).to_dict()` を項目別に比較した。
JSUT BASIC5000の5,000文では全項目が一致した。追加の8文では各モデルとも5文でトークンが変わった。
`prons`、`prons_pitch`、`tenji` では2文、`readings`、`readings_pitch` では1文で発音も変わった。
再現用の文字列をPythonのエスケープ表記で示す。

```python
probes = ["a\u200d  は", "あ\u200d か", "a \u200d bb", "天 \u200d気",
          "\t\n", "は\u200d  ば", "a\u200d \u0301a", "は  "]
```

0.7の候補では既存の固定と0015を維持する。次の更新ではMecariとTenjiを組にして評価し、
上記の境界例で期待する出力を確認してから0015を外す。新しいペアの配布検証は未実施。
[Subakoの変更](https://github.com/google/subako-nlp/compare/44921e5e8d7a62875551f6dbada50edb667d1943...546599a48ff0dd9e43ff469b10dc6209c5e7b4ac)
は学習コードとテストの2ファイル、
[Gloopの差分](https://github.com/abseil/gloop/compare/22bea88fbe1a557c0da05cbd032b3e9c1cec2d5f...697cb9aa)
はLinuxのシステムコール周辺など3コミット22ファイル。Mecari本体の依存指定は今回の2コミットで変わらず、両依存の独自更新は見送った。
