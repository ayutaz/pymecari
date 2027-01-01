# v0.7.0 上流・依存監査

調査日 2027-01-01 JST。対象は v0.6.0 の固定版から v0.7.0 作業ブランチへ取り込む候補である。ここでいう最新は調査時点の各リポジトリの `main` を指し、公開モデルの最新タグとは分けて記録する。

## 判定の概要

| 対象 | v0.6.0 固定 | 調査時点の候補 | v0.7.0 判定 |
|---|---|---|---|
| Mecari | `651b2de4fb15f51c9ceccc2aceebbc10442ab7a1` | `4c44452e73ad097f327999efd3e6e4d7a26811dd` | **取り込み候補**。C++のビルド、C ABI、全回帰を完了するまで採用確定にしない |
| Tenji | `0c520aff1f204b4269c8ab4ac0360f7e3a1be3b2` | 同じ | **変更なし**。モデル、参照比較も変更なし |
| gloop | `ecf1492b40015f1958f4cf2f66a25ed0c64ddc4b` | `22bea88fbe1a557c0da05cbd032b3e9c1cec2d5f` | **Mecari候補に合わせる**。15コミット、30ファイル差分をビルドで確認する |
| subako-nlp | `56c1f956ba336cbff24255c93a65836b8e9fe93d` | `44921e5e8d7a62875551f6dbada50edb667d1943` | **Mecari候補に合わせる**。5コミット、27ファイル差分を確認する |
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

`MODULE.bazel` の依存差分は gloop と subako-nlp の2つである。現行のpymecariパッチは旧依存向けに書かれているため、検証用コピーで次を確認した。

- `0013-subako-lookup-memo.patch` は新しい `feature_indexer.cc` の include 位置が変わるため、`<cstring>` を含むハンクの位置を更新すれば適用できる。変更後のコードは lookup cache の挙動を変えるため、通常の5モデル比較と学習キットを別々に実行する。
- `0016-dependency-safety.patch` は `xz_encoder_callback.patch` と `marisa_empty_copy.patch` を含む新しい `MODULE.bazel` に適用できる。
- `0017-windows-stat.patch` は新しいファイル読み込み処理で Windows CRT のモード判定を補う。`a9041bd` の Windows x64 と ARM64 の両方で `S_ISDIR` と `S_ISREG` が未定義となった。
- 旧依存向けのままのパッチ適用を成功扱いにしてはいけない。パッチ適用ログ、Bazelの依存解決、ネイティブテスト、ASan/UBSan/TSanを同じ作業木で保存する。
- subako-nlp の後続コミット `546599a4` の binary MaxEnt 損失修正は、Mecariの選択した依存組み合わせに含まれるかを確認してから別途判断する。現時点で強制的に追加しない。

gloop と subako-nlp はそれぞれ Apache-2.0 としてGitHub APIで確認した。MecariとTenjiもApache-2.0である。依存の静的リンク部分、Bazel lock、SBOMはネイティブビルド後に最終成果物で再確認する。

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

2027-01-01 の再取得では、Mecari `main` は `4c44452e73ad097f327999efd3e6e4d7a26811dd` のままで、v0.7候補との差分はゼロだった。Tenji `main` も `0c520aff1f204b4269c8ab4ac0360f7e3a1be3b2` のままである。一次ソースの `git ls-remote` では、Mecari の `models-20261226` tag object は `f4c48173fb74ce88c367d1ecaa640b2e8b1fa65e`、Tenji の `models-20261227` tag object は `18dbfae69ce89557cf8c4c9a14490e8ce2849590` だった。モデルの最新公開タグは Mecari `models-20261226` と Tenji `models-20261227` で、候補の8ファイルのpinを変更する理由はない。

依存の最新HEADは候補より進んでいる。Subako NLP は `546599a48ff0dd9e43ff469b10dc6209c5e7b4ac` の1コミット先で、binary MaxEntのclass 1のcross-entropy loss floorを修正している。Gloopは `697cb9aa37ed295c2f080124eec7cbab5315b14f` の3コミット先で、rollback、SWIG整理、内部変更を含む。どちらもMecari `4c44452e` が指定する依存ではない。学習結果、ABI、パッチ適用、全プラットフォームの回帰を別途確認するまで候補へ取り込まない。

候補コミット [`be76abe`](https://github.com/ayutaz/pymecari/commit/be76abea14bf68581f58a81c07d59e6d365d5697) のActionsでは、Linux x86_64 とaarch64の5モデル公式CLI比較が成功し、同じrunの統合テストとオフライン・モデルなし試験も成功した。

- [Linux x86_64 CLI比較](https://github.com/ayutaz/pymecari/actions/runs/53110453213/job/164462984584) 成功
- [Linux aarch64 CLI比較](https://github.com/ayutaz/pymecari/actions/runs/53110453213/job/164462984588) 成功
- [統合・オフライン試験](https://github.com/ayutaz/pymecari/actions/runs/53110447503/job/164465850381) 成功
- 同じ候補SHAのWindows、macOS、Python lint、Linux ARM64学習ツール、Tenji参照は、この取得時点で失敗、実行中、または未完了のジョブが残っている。互換比較の成功だけで候補全体をDONEにはしない。

## 現時点の結論

上流4コミットと依存更新は、A01/A02の取り込み候補として価値がある。特にサイズ付きモデル読み込みと `Validate()` はA03/A04の基礎になる。ただし、この文書の作成だけではDONEにしない。Bazelビルド、C ABIへの公開、Python例外変換、破損モデル試験、全wheel回帰が完了するまで状態は `INCOMPLETE` とする。

Tenjiと公開モデルは変更不要であり、上流のWebAssembly修正はpymecariの対象外である。Google公式リポジトリへのIssue/PRは作成しない。Mecariの出力が変わる場合は、変更理由と独立評価をCHANGELOGとv0.7.0監査へ追記してから採用判断する。
