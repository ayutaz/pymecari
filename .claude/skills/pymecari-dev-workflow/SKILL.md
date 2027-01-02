---
name: pymecari-dev-workflow
description: pymecari で変更を入れるときの進め方（作業ブランチ → develop → main の PR、CI 確認とマージ、WSL でのビルドと検証、ドキュメントの数値と ✅/🚧 のルール）。pymecari のコード・ドキュメント・CI を変更するとき、PR を出すとき、WSL でネイティブをビルド・計測するときに使う。
---

# pymecari の開発の進め方

pymecari は Google Mecari の**非公式**・コミュニティ製 Python バインディング（ayutaz/pymecari）。
まず `AGENTS.md`（守るべきルール）と `docs/ARCHITECTURE.md` を読む。ここには、そこに書いていない「進め方」と「はまりどころ」だけを書く。

## ブランチと PR

- `main` と `develop` は保護済み（PR 必須、管理者にも適用）。直接 push しない。force push・履歴の書き換えもしない。
- 流れ: 作業ブランチ（`feat/…`、`fix/…`、`docs/…`、`chore/…`）→ PR → `develop` → リリース PR（`develop` → `main`）→ タグ。
- 依頼で許可された統合先まで進める。公開保留中はリリース PR の検証で止め、main へのマージ・自動マージ設定、タグ作成、配布は行わない。
  - 対象 SHA と必須 workflow の run ID を記録し、すべて `completed/success` を確認する。再実行直後の部分的な PR checks や `CLEAN` だけではマージしない。
  - `gh pr checks <番号> --watch` は進捗確認に使う。失敗したらログを読んで直し、同じブランチに追加コミットする。
  - マージは `gh pr merge <番号> --merge --match-head-commit <検証した完全なSHA>`（マージコミット）。`--admin` で保護を回避しない。
- ブランチを切り替えても submodule の作業ツリーは追従しない。`third_party/mecari` を動かした後に別のブランチへ移ったら、`git submodule update third_party/mecari` で、そのブランチの固定に戻す（`git status` に ` M third_party/mecari` が出ていたら要注意）。
- 開始時に `git status -sb`、`git worktree list` と取得済みのリモート SHA を確認する。別作業の変更は保持し、必要なら `origin/develop` から独立した worktree を作る。
- 上流 google/mecari、subako-nlp、gloop、uMecari へ push・PR・issue 作成をしない。上流の不具合は報告文を用意して人間に渡す。

## CI の構成（`.github/workflows/`）

| ワークフロー | 中身 |
|---|---|
| `ci.yml` | lint（ruff、mypy）、unit（Linux 3.11–3.14 と Windows/macOS 3.12、Arrow 必須）、ネイティブビルドと結合テスト、Linux x86_64・aarch64 学習キットの生成・監査と別ジョブでのオフライン再現、5モデルの品質比較、公開を伴わないデモ・ノートブック検証 |
| `build-wheels.yml`、`wheel-platform.yml` | 6 種の wheel（Linux x86_64/aarch64、macOS arm64/x86_64、Windows x64/arm64）とインストールテスト（3.11–3.15、3.13t–3.15t）。ゴールデン出力もここで照合。**develop 向けの PR では Linux の 2 種だけ**（ラベル `full-ci` で全 6 種）。develop への push（マージ後）と main 向けの PR・push では全 6 種 |
| `compatibility.yml` | Linux x86_64 / aarch64 で公式 CLI `mecari_analyze_main` とバイト一致を確認（4 読み・発音モデル＋Tenji。Tenji は pitch/markup を要求せず、完全な点字変換は別の公式参照ベクターで確認） |
| `benchmark.yml` | main への push 後に計測。A/B 比較（前の main の wheel）。共有 runner の時間は参考値。性能ゲートは専用 runner を設定した場合のみ |
| `docs.yml` | 対象パスの変更時に MkDocs を厳格ビルド。main で `PYMECARI_PAGES=true` のときに Pages へ配置 |
| `release.yml` | `v*` タグで build → 検査 → 下書き Release → `pypi` 環境の承認待ち → PyPI |

`ci.yml` と `build-wheels.yml` は Markdown と `docs/**` のみの変更を除外する。`docs.yml` は `docs/**`・パッケージ・サイト設定等で動き、README や skill 単独では動かない。互換性は `compatibility.yml` のパス条件を確認する。文書のみの PR でもローカルで strict ビルドを行う。PR の head、テスト用マージと統合先の push は区別する。リリース候補では `gh workflow run compatibility.yml --ref develop -f tenji-reference=true` を追加し、対象 SHA の `tenji-reference` と `candidates_test` を確認する。main 統合後も同様に main で確認する。

各 wheel のビルドが終わると、macOS arm64 はビルド機で 2 組を並行実行し、ほかの OS・CPU は 4 組の導入ジョブを開始する。3.12 は列指向試験も担当する。各 OS の 8 バージョンが重複・欠落なく揃い、`Build wheels OK` が成功したことを確認する。3.16 系の参考試験は別扱い。macOS / Windows 固有の変更を入れる PR には `full-ci` ラベルを付ける。

遅延の調査ではジョブの作成・開始・終了を見て、キュー待ち、Bazel のキャッシュヒット、ビルド、各組の試験を分けて記録する。同一リポジトリの develop → main の PR は、ライブラリ用の Bazel disk cache をその PR 内だけで再利用できる。タグ版の Release はキャッシュの読み取りのみ。待機中は短い間隔でポーリングしない。

`ci.yml` の手動入力 `native-review` は依存を含むネイティブ回帰試験、`training-platforms` は追加 OS の試験。再試験時は `training-hosts` で対象を絞れる。通常の PR 検証と区別する。
`benchmark.yml` の `phase12-only` は長時間の Linux 負荷試験だけを実行する。通常は `phase12-part=all` で並行実行し、再試験は `stream`、`0x24`、`4x6` ごとに選べる。件数、出力一致、メモリと GIL の状態を別々に確認する。

### 結果の確認

- `doctor` と `cache inspect` はオフラインで検証し、設定ファイルでオフライン指定を解除しない。複数訂正は同じ文を同じ集合に保ち、範囲別の採点と文数を確認する。
- `ci.yml` の `quality` と `quality-aarch64` で `quality.json` のモデル別結果、分野別の第一候補・別解、句境界・核、設定ごとの採否を確認する。`profile-timing.json` は読み込み、初回解析、辞書や重複率別の計測。共有 runner の実行時間を性能保証に使わない。
- 学習や規則を調整するときは、訓練・開発データと重複しない評価文を先に固定する。既に採点した `domain_holdout.tsv` や独立評価文で設定を選び直さない。対象外の発音とアクセント、量子化だけの影響を分ける。
- データ連携を変更したら、CI の環境で `python -m scripts.ci.check_dataset_cache` を実行し、再利用と再計算を確認する。デモのローカル検証とホスト版での動作は分ける。
- 負荷試験では `benchmark-phase12-stream`、`benchmark-phase12-0x24`、`benchmark-phase12-4x6` の入力ハッシュと件数を照合し、後者 2 件で全出力ハッシュを比較する。`phase12-soak-seconds` と `phase12-free-threaded` は stream ジョブ用。手順は `docs/BENCHMARKS.md` に従う。

## ローカルでのビルドと検証（Windows ホスト + WSL2 Ubuntu）

- 実行前に Windows/WSL それぞれの Python、仮想環境、ネイティブライブラリとモデルの版を確認する。
  保存済みの個人用パスや「この OS には未導入」という過去の前提を使わない。
  WSL の作業コピー・venv・モデルキャッシュはタスク専用に選び、`PYMECARI_NATIVE_LIB` と
  `PYMECARI_CACHE_DIR` を明示する。ビルドは `python3 scripts/build_native.py --bazel bazelisk --with-cli --test`。
  必要に応じ `CC` / `CXX` を絶対パス、`PYMECARI_BAZEL_DISK_CACHE` を専用キャッシュにする。
- **WSL のコマンドは必ずスクリプトファイルにして実行する。** Git Bash から `wsl.exe -d Ubuntu -- bash -c '… $var …'` と直接書くと、変数が空に展開される。
  過去に `rsync --delete $SRC/$d/ $DST/$d/` が全体同期になり、WSL の `build/` を消した。
  - scratchpad に LF 改行の `*.sh` を書き（`sed -i 's/\r$//'`）、`wsl.exe -d Ubuntu -u root -- bash <WSL から見た script.sh の絶対パス>` で実行する。
  - 同期先には新しい作業用ディレクトリを用意し、スクリプト内でパスを検証して引用符で囲む。
- 長いビルドや計測は利用可能な非同期実行機能で動かし、終了コードとログを確認する。

### 推論の速度を変更したとき

- `docs/BUILDING.md` の Independent CLI comparison に沿い、変更前に作ったCLIと5モデルを照合する。候補順、文頭、診断、並列時の出力も確認する。
- 変更前後のSHAと測定条件を `docs/benchmarks/` に残す。C++、Python単文、一括処理の数値を分ける。高速化後のwheelの結果は配布試験後に追記する。
- かな単文の速度は、論理CPU 1個で `Analyzer("prons").pronunciation` を直接呼んで測る。文の結果キャッシュを切り、別の128文で準備してから異なるJSUT 1,000文を処理する。新しいプロセスで各8回、先に測る版を入れ替えて2セット実施し、各セットの文/秒の中央値を残す。出力照合とp95の計測は速度測定から分ける。CLIはICU用のrunfilesと一緒に使う。

## ドキュメントのルール（AGENTS.md の補足）

- 数値（速度・メモリ・サイズ・精度）は実測値だけ。測った環境（OS、CPU、Python、モデルの版）を併記する。
  過去の測定記録（BENCHMARKS.md の表、PIPER_PLUS.md の実測）は、当時の版のまま残す。書き換えるのは測り直したときだけ。
- 未検証は 🚧 と `<!-- TODO(verify): … -->`。検証してから ✅ にする。
- README.md と README_ja.md は同じ内容に保つ。両方の冒頭に PyPI、CI、Build wheels のバッジを残し、CI と Build wheels は `main` への push の結果を表示する。docs/ の利用者向けは英語、BENCHMARKS・DATASET_PREPROCESSING・PIPER_PLUS・TRAINING は日本語。
- 公開 API の変更は `docs/design/python_api_contract.md`、`docs/API.md`、`docs/reference/`、`mkdocs.yml`、使用例にも反映する。`python -m mkdocs build --strict` を実行する。手順変更時には `AGENTS.md` と関連する全 skill を照合する。
- 「非公式」「コミュニティ」を明記し、Google 公式と誤認させる表現を使わない。
- LICENSE は Apache-2.0 の原文のまま（末尾の `Copyright [yyyy] [name of copyright owner]` は APPENDIX の雛形なので書き換えない）。

## ユーザーとのやりとり

- 返信は日本語。進捗は短く、結果は事実だけ（CI の成否は run の URL か番号を添える）。
- 外部に公開される操作（PyPI への公開、タグの push、Release の公開）は、手順の中で明示されたものだけ行う。
  `pypi` 環境のデプロイ承認はユーザーが行う（auto mode の自動チェックで止められるので、別の手段で回避しない）。
- 関連 skill: 上流の更新は `pymecari-upstream-update`、リリースは `pymecari-release`。

## 0.7 の候補検証

- [開発台帳](../../../docs/design/v0.7.0-plan.md) と [監査](../../../docs/audit/v070.md) に候補 SHA、使用した wheel、未検証の範囲を記録する。開発版の SCM 版名だけでソースを特定しない。
- ABI minor 11 の検証と 12 の複数候補は `tests/integration/test_candidate_workflow.py` で 5 モデルを実行する。校正と評価の入力は分離し、パススコアを確率として出さない。
- 学習ツール、ライセンス、THIRD_PARTY_NOTICES.md の変更後は両 Linux キットを再生成し、公開前にサイズ・SHA-256 を検証する。
- 手動 CI の `native-review`、`training-platforms`、`a16-compile-variant` は別々に結果を確認する。実験ビルドを配布物に流用しない。
