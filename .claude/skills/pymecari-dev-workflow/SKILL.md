---
name: pymecari-dev-workflow
description: pymecari で変更を入れるときの進め方（develop への通常マージ、release/* から main へのスカッシュ、公開後の同期、CI 確認とマージ、WSL でのビルドと検証、ドキュメントの数値と ✅/🚧 のルール）。pymecari のコード・ドキュメント・CI を変更するとき、PR を出すとき、WSL でネイティブをビルド・計測するときに使う。
---

# pymecari の開発の進め方

pymecari は Google Mecari の**非公式**・コミュニティ製 Python バインディング（ayutaz/pymecari）。
まず `AGENTS.md`（守るべきルール）と `docs/ARCHITECTURE.md` を読む。ここには、そこに書いていない「進め方」と「はまりどころ」だけを書く。

## ブランチと PR

- `main` と `develop` は保護済み（PR 必須、管理者にも適用）。直接 push しない。force push・履歴の書き換えもしない。
- 作業ブランチ（`feat/*`、`fix/*`、`docs/*`、`chore/*`）と同期 PR は `develop` 宛て。Merge commit で開発履歴を残す。
- `main` 宛ては同じリポジトリの `release/*` から Squash merge する。`develop` から直接送らない。
  GitHub のルールセットはマージ方式を制限する。作成元とツリーの一致は PR ごとに確認する。
  `docs/RELEASING.md` の「Release branches」に従い、公開後は `main` の履歴を `develop` に通常マージで戻す。
- 依頼で許可された統合先まで進める。公開保留中はリリース PR の検証で止め、main へのマージ・自動マージ設定、タグ作成、配布は行わない。
  - 対象 SHA と必須 workflow の run ID を記録し、すべて `completed/success` を確認する。再実行直後の部分的な PR checks や `CLEAN` だけではマージしない。
  - `gh pr checks <番号> --watch` は進捗確認に使う。失敗したらログを読んで直し、同じブランチに追加コミットする。
  - `gh pr view <番号> --json baseRefName,baseRefOid,headRefName,headRefOid,isCrossRepository` で統合先と両 SHA を再確認する。
    `develop` 宛てだけ `gh pr merge <番号> --merge --match-head-commit <検証した完全なhead SHA>` を使う。
    `main` 宛ては `pymecari-release` の `--squash` 手順に従う。`--admin` や rebase は使わない。
- ブランチを切り替えても submodule の作業ツリーは追従しない。`third_party/mecari` を動かした後に別のブランチへ移ったら、`git submodule update third_party/mecari` で、そのブランチの固定に戻す（`git status` に ` M third_party/mecari` が出ていたら要注意）。
- 開始時に `git status -sb`、`git worktree list` と取得済みのリモート SHA を確認する。別作業の変更は保持し、必要なら `origin/develop` から独立した worktree を作る。
- 上流 google/mecari、subako-nlp、gloop、uMecari へ push・PR・issue 作成をしない。上流の不具合は報告文を用意して人間に渡す。

## CI の構成（`.github/workflows/`）

| ワークフロー | 中身 |
|---|---|
| `ci.yml` | lint（ruff、mypy）、unit（Linux 3.11–3.14 と Windows/macOS 3.12、Arrow 必須）、ネイティブビルドと結合テスト、Linux x86_64・aarch64 学習キットの生成・監査と別ジョブでのオフライン再現、5モデルの品質比較、公開を伴わないデモ・ノートブック検証 |
| `build-wheels.yml`、`wheel-platform.yml` | 6 種の wheel（Linux x86_64/aarch64、macOS arm64/x86_64、Windows x64/arm64）とインストールテスト（3.11–3.15、3.13t–3.15t）。ゴールデン出力もここで照合。develop 向けの PR は変更に応じて CI が必要な OS のみを呼ぶ。全環境が必要なら `full-ci` を付ける。main のパッケージ更新では全6種を検証し、タグでは Release が一度だけ呼ぶ |
| `compatibility.yml` | Linux x86_64 / aarch64 で公式 CLI `mecari_analyze_main` とバイト一致を確認（4 読み・発音モデル＋Tenji。Tenji は pitch/markup を要求せず、完全な点字変換は別の公式参照ベクターで確認） |
| `benchmark.yml` | main への push 後に計測。A/B 比較（前の main の wheel）。共有 runner の時間は参考値。性能ゲートは専用 runner を設定した場合のみ |
| `docs.yml` | 対象パスの変更時に MkDocs を厳格ビルド。main では `PYMECARI_PAGES=true` と公開日・PyPIの配布状況を確認して配置 |
| `release.yml` | `v*` タグで build → 検査 → 下書き Release → `pypi` 環境の承認待ち → PyPI |

`develop` へのマージ後は PR の試験を繰り返さない。文書・画像・MkDocs の変更は Docs、README や skill 単独は対象外。
`.github/ci/scope.py` が変更ごとの試験を組み合わせる。単体テストだけなら変更したモジュール、ベンチマークは主に単体試験、サンプルは Linux での実行確認を行う。Python 本体は結合試験、ネイティブや配布に関わる変更は wheel も確認する。
起動条件の変更時は `python -m unittest discover -s .github/ci` と actionlint を実行し、[選択条件](../../../docs/BUILDING.md#which-checks-run)と照合する。
タグの配布試験は省略しない。文書のみの PR でもローカルで strict ビルドを行う。PR の head、テスト用マージと統合先の push は区別する。リリース候補では `gh workflow run compatibility.yml --ref release/vX.Y.Z -f tenji-reference=true` を追加し、対象 SHA の `tenji-reference` と `candidates_test` を確認する。main 統合後も同様に main で確認する。

各 wheel のビルドが終わると、macOS arm64 はビルド機で 2 組を並行実行し、ほかの OS・CPU は 4 組の導入ジョブを開始する。3.12 は列指向試験も担当する。各 OS の 8 バージョンが重複・欠落なく揃い、`Build wheels OK` が成功したことを確認する。3.16 系の参考試験は別扱い。OS 固有の変更は対象の選択結果を確認し、自動判定で足りない場合に `full-ci` を付ける。ほかのラベルではビルドしない。

遅延の調査ではジョブの作成・開始・終了を見て、キュー待ち、Bazel のキャッシュヒット、ビルド、各組の試験を分けて記録する。同一リポジトリの `release/*` → `main` の PR は、ライブラリ用の Bazel disk cache をその PR 内だけで再利用できる。タグ版の Release はキャッシュの読み取りのみ。待機中は短い間隔でポーリングしない。

`ci.yml` の手動入力 `native-review` は依存を含むネイティブ回帰試験、`training-platforms` は追加 OS の試験。再試験時は `training-hosts` で対象を絞れる。指定した追加試験だけが動くため、通常の PR 検証も別途確認する。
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
- README.md と README_ja.md は同じ内容に保つ。両方の冒頭に PyPI、CI、Build wheels のバッジを残し、CI と Build wheels は `main` への push の結果を表示する。
- Pages の記事は読み手が知りたいことから書く。最初に具体例と答えを置き、1文で伝えることを1つに絞る。
  精度は何を何件中何件正しく読めたか、速度は何を出力し、どの時間を含めたかを明記する。
  公開版と開発版を区別し、測定条件・再現手順・元データへ案内する。Wiki に同じ表を転記しない。
  古い見出しへのリンクを維持し、狭い画面でも本文と表が読めるか確認する。
- 公開 API の変更は `docs/design/python_api_contract.md`、`docs/API.md`、`docs/reference/`、`mkdocs.yml`、使用例にも反映する。`python -m mkdocs build --strict` を実行する。手順変更時には `AGENTS.md` と関連する全 skill を照合する。
- 「非公式」「コミュニティ」を明記し、Google 公式と誤認させる表現を使わない。
- LICENSE は Apache-2.0 の原文のまま（末尾の `Copyright [yyyy] [name of copyright owner]` は APPENDIX の雛形なので書き換えない）。

## 開発と同時に Pages を更新する

- 機能や検証結果に変更があれば、依頼を待たずに同じ作業で利用者向けの差分を反映する。作業日誌の追記は不要。
  機能・CLI の変更なら使い方と実行例、モデル更新なら出力例と移行手順、実測更新なら `BENCHMARKS` と版別の測定記録、対応環境なら `PLATFORMS` を確認する。
- 公開の既定は英語（`docs/<名前>.md`）、日本語は `docs/<名前>.ja.md`。新しい画面は両方用意し、`mkdocs.yml` の英語ナビと `nav_translations` を同時に更新する。
  見出し、表、ボタン、説明、画像の代替文は各言語で書き、別言語の原典を示すときはリンクに言語を明記する。サンプルの日本語入力や API 名は翻訳しない。
- 速度・精度・メモリは同じ実測ファイルと実行環境を両言語で照合する。例文は該当の公開版で実行する。
  新機能の原稿は候補ブランチで検証し、公開許可前の版を公開サイトに含めない。非公開の計画やログは `docs/` に入れない。
- `scripts/ci/requirements-docs.txt` の環境で `python -m mkdocs build --strict`。英語と日本語の同じページを往復し、
  スマホ幅とPC幅でリンク、検索、図表、コード、OGP・Xカードを確認する。主画像や紹介文の変更時は `docs/illustrations/share-{en,ja}.png` と各ページのメタ情報も更新する。
- PR の Docs site が成功したら依頼された統合先まで進める。develop では公開されない。mainでも変更履歴の先頭の版が公開待ちなら、手動・自動ともにサイトのアップロードとデプロイは行わない。公開後の記録PRに日付、開発版表記の更新、日英の比較表と集計データを含める。PyPIの該当版のwheelとsdistを確認してから自動で切り替わる。
  デプロイ成功後、公開 URL の `/pymecari/` と `/pymecari/ja/`、変更したページ、共有画像、検索結果を確認する。外部への投稿や配布は別途許可された範囲に限る。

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

## 0.7の確認を繰り返すとき

- 新しいガイドをナビゲーションに追加したら、同じ位置に `.ja.md` を用意し、見出しとアンカーも両言語で照合する。
  READMEのPagesリンクは日本語だけ `/ja/` を使う。両言語で実際の遷移先を確認する。
- `mkdocs build --strict` の後に、日英の検索、言語切り替え、スマホ幅、移行ガイドと新APIの例を確認する。
  開発版の数値や使用例は公開版と分けて記載する。developのプレビューとPagesへのデプロイは別に確認する。
- [読みの検証記録](../../../docs/benchmarks/v0.7.0.md#quality-trials)で確認した例文を、新規の評価として再利用しない。
  既存の正解が崩れる件数、対象外の変化、候補に正解が含まれる割合を別々に記録する。
