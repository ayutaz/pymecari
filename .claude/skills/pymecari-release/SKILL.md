---
name: pymecari-release
description: pymecari のリリース可否の判定、公開前検証、release/* から main へのスカッシュと develop への同期、タグ、学習キットと配布物の監査、PyPI・GitHub Release の公開、公開後の検証や告知文の作成に使う。
---

# pymecari のリリース

`AGENTS.md` と `docs/RELEASING.md` を読み、対象版の監査記録と `.github/workflows/release.yml` を照合する。ブランチ運用は `pymecari-dev-workflow` に従う。
公開可否の質問だけなら読み取りに限る。公開保留中は許可された統合先で止め、main へのマージと自動マージ、タグ、TestPyPI を含む配布、下書き作成を行わない。

## リリース PR の作成

- `docs/RELEASING.md` の「Release branches」に従う。検証した `develop` と起点の `main` の完全な SHA を記録する。
  `main` から `release/vX.Y.Z` を作り、検証済みの内容を1コミットにまとめる。`develop` を直接スカッシュしない。
- `release: vX.Y.Z — 主な変更` の形式で英語の PR タイトルを付ける。公開後の記録だけなら
  `release/vX.Y.Z-docs` と `docs: record vX.Y.Z publication` を使い、再タグ・再配布しない。
- `main` の先端が変わったら新しいブランチで作り直す。修正は `develop` 宛ての PR に戻す。
  手動の検証も実際のリリースブランチを指定する。元の `develop` とツリーが同じでも CI の SHA は別に扱う。

## 版の決め方（0.x の間）

- **patch（0.x.Y）**: 不具合修正、上流の修正とモデルの更新への追従（API と C ABI が変わらないもの）、ドキュメント。
  出力（読み・アクセント）が変わる場合も patch でよいが、CHANGELOG とリリースノートの冒頭に「出力が変わる」ことと、
  前の出力が必要なら前の版に固定する方法（`pymecari==0.5.1`）を書く。
- **minor（0.Y.0）**: Python の API や C ABI の関数を足す・変える変更、新機能。
- 版は git タグから setuptools-scm が決める。手で書き換えるファイルはない。

## v0.7 候補の基準

v0.7 の候補監査は `docs/audit/v070.md`、上流の採否は `docs/audit/v070-upstream.md` を正本とする。候補の上流
Mecari は `4c44452e73ad097f327999efd3e6e4d7a26811dd`、Gloop は
`22bea88fbe1a557c0da05cbd032b3e9c1cec2d5f`、Subako NLP は
`44921e5e8d7a62875551f6dbada50edb667d1943` に固定する。最新 upstream の
Subako `546599a4` と Gloop `697cb9aa` は影響評価が終わるまで候補へ取り込まない。
以下に残る v0.6 のパスと評価値は比較用の履歴であり、v0.7 の検証済み実績とは
みなさない。候補の CI は同じ候補 SHA の完了成功 run のみを根拠にする。

## 公開前の確認

`pymecari-dev-workflow` の「開発と同時に Pages を更新する」に従い、候補版の機能、移行手順、配布環境、測定値を英語と日本語で照合する。
main の対象変更は自動公開される。公開予定日や未配布の版を公開済みと書かない。公開後の記録を反映するときに、PyPI の版、日英のトップ、検索、ポスト用の画像と説明を再確認する。

1. `CHANGELOG.md` の対象版は公開日が決まるまで `Pending publication` にする。日英 README、移行ガイド、対象版の release note、`src/pymecari/models.py` と `docs/audit/monitoring.md` の版別台帳、上流の固定、ABI、パッチ、通知を照合する。v0.7 は `docs/audit/v070-upstream.md` と v0.7 の固定評価・検証記録を正本にし、v0.6 の固定条件は比較用として扱う。
2. 作業 PR → develop → main から切った release/* の検証済みスナップショット → main 向けリリース PR の順に確認する。`gh pr view <番号> --json headRefOid,baseRefOid,mergeStateStatus,autoMergeRequest` と `gh run list --commit <SHA>` で対象を特定し、各 run の ID、イベント、SHA、完了結果を記録する。PR の一時マージと統合後のコミットも区別する。
3. リリース PR では CI 内の wheel ジョブと Docs を確認する。main のパッケージ更新では独立した Build wheels、タグでは Release 配下の一組だけを確認する。6 wheel × 8 Python（各オンライン・オフライン・空キャッシュ、free-threaded の GIL）、Linux 2系統の5モデル公式比較を確認する。別途リリースブランチの同じ先端で `compatibility.yml` の `tenji-reference=true` を手動実行し、参照結果と上流テストを確認する。Tenji の手動実行は通常の公式 CLI 比較を含まない。SHA が変われば判定を更新する。
4. CI の x86_64・aarch64 の学習キットを `training-audit`・`training-audit-aarch64` と各々照合し、x86_64 は同じキットと該当 wheel で WSL2 でも `scripts/ci/check_training.py` をオフライン実行する。両方の SHA256 を記録する。`training_kit.py` の固定サイズと SHA-256、オフラインでの展開と再利用、5モデルの学習ジョブを照合する。手動の追加 OS 試験は配布範囲に含めない。配布物、ネイティブ入力、ライセンス、SPDX と依存調査の未確認範囲は手順書末尾に従う。
5. `workflow_dispatch` で `publish-testpypi=false` の場合は配布せず Python パッケージを検証する。タグ専用のキット連携・下書き・再取得は対象外。TestPyPI への送信には明示的な依頼が必要。

### 成果物を確認するときの注意

- `wheel-platform.yml` の macOS arm64 はビルドジョブ内の 2 組、それ以外は wheel ごとに導入試験 4 組のログを合わせる。3.11〜3.15 と 3.13t〜3.15t が 1 回ずつ揃い、3.12 の追加試験と対象 OS の `worker-comparisons-*` を確認する。参考の 3.16 系は 48 構成から除く。
- 両 Linux の `quality.json` で `regression.losses` と `gains` を行ごとに確認する。macOS arm64 のホスト確保失敗時は失敗分のみ再実行し、実際のイメージを記録する。タグ以外の初回再実行は `macos-26`。
- `quality` と `quality-aarch64` の `quality.json` で標準・辞書適用後、設定比較、5 モデルと注釈付き 2 モデルの結果を分ける。`profile-timing.json` は計測用。評価文と手順は `docs/benchmarks/v0.6.0.md` を参照する。開発データでの採用は独立評価の合格を意味しない。
- WSL2 では x86_64 版を使い、`PYTHONPATH` と `PYMECARI_NATIVE_LIB` の上書きを外す。`train(check=True)` は入力検査のみ。オフライン導入・再利用、`check_training.py` での実学習、タグ版での再現を別々に記録する。
- Windows から Linux 用の監査コピーを作るときは、本体と submodule の両方で `git -c core.autocrlf=false archive` を使い、固定コミットの改行とハッシュを保つ。差異があれば入力を調べ、照合値を手動で合わせない。
- タグ前に main の同じ SHA の CI で 2 キットと両監査記録を取得可能か確かめる。期限切れなら対象 run を再実行して再確認する。静的リンクの未確認部分は監査記録に残す。

### 比較記事と公開のタイミング

- `6b0a334` の配布試験は0018の追加前。新しいSHAでwheel、互換性、安全性、学習キットを確認する。
- `docs/RELEASING.md` の Publishing the benchmark comparison に従い、配布対象のwheelで比較をやり直す。日英の表と元データを照合する。
- 正式な比較は0.7.0の公開に合わせる。公開前にPagesへ反映される変更は分離し、承認された範囲でのみ公開する。

## 公開を許可された後

1. 同一リポジトリの `release/*` → `main`、検証済みの base と head、`develop` の固定 SHA とのツリー一致を再確認する。
   公開用の名義と GitHub noreply アドレスを確認し、`gh pr merge <番号> --squash --match-head-commit <完全なhead SHA> --author-email <公開用noreply>` を使う。
   `main` のスカッシュ SHA の親が検証済み base だけで、ツリーが候補と一致することを確認して再検証する。`tenji-reference=true` も main で再実行する。成功した同一 SHA の main push CI に両キットと監査結果が残っていることを確認する。期限切れならその CI を再実行し、再照合する。
2. 許可された範囲で、検証済み main のコミットに手順書どおり注釈付き `vX.Y.Z` タグを作成して push する。rc も PyPI 向け。既存タグを動かさない。Release の依存ジョブを含め実行を追跡する。
3. Release はキットを取得し、タグ版 wheel で学習を再検証する。GitHub Release 下書きへの自動添付と再取得を確認する。6 wheel と sdist、`SHA256SUMS.txt`、学習キット2種と各 `.sha256` の計12点。再実行時は既存の下書き本文が残るため、対象版のノートとの差を確認する。公開済み Release は更新しない。
4. タグ版でも WSL2 で再現し、実ファイルの完全な SBOM と独立レビュー、権利、チェックサムの照合が終わるまで承認を保留する。**保護環境 `pypi` の承認は保守者本人が行う。** 自動承認や迂回をしない。
5. PyPI 上の7点をハッシュ照合し、クリーン環境でインストール・推論を確認する。許可後に下書きを公開し、GitHub Release の12点を再取得し、Python 配布物の `SHA256SUMS.txt` と両キットの個別チェックサムで照合する。公開日・比較リンク・`docs/RELEASING.md` の実績、Colab と Spaces の固定版を後続 PR で更新する。`scripts/verify_examples.py` と実サービスでの確認を分けて記録する。

## 公開後の同期

`main` のスカッシュを `develop` に通常マージで戻す。差分がない場合は公開記録の作業ブランチで `main` を取り込み、記録と一緒に `develop` へ PR を出す。
公開記録を `main` に反映した後も同期する。`git merge-base --is-ancestor origin/main origin/develop` と対象タグの到達性を確認する。
同期のためにタグを付け直したり、既存ブランチを強制更新したりしない。

## 告知文（X）

ユーザーが投稿する。エージェントは文案だけ出す。

- 指定がなければ **1 ポスト・日本語**。技術用語と英語はなるべく減らす。
- 「非公式」を必ず入れる（例: 「Google の読み・アクセント推定器 Mecari を Python で使える非公式ライブラリ」）。
- 数値は `docs/BENCHMARKS.md` などの実測値だけを使う。測った環境を返信の中で添える。
- 文字数は X の重み付きで 280 以内にする。Unicode の範囲 0–4351、8192–8205、8208–8223、8242–8247 は 1、
  それ以外（全角・絵文字）は 2、URL は 23 として数える。scratchpad に小さな Python で数えて確かめる。
- 案は 2 つ（箇条書き型と文章型）出し、コードブロックに入れてコピーしやすくする。

## 0.7の比較表と公開時の確認

0.7候補のパッチは0019を含む15本。件数は `patches/*.patch` と `patches/README.md` で照合する。
mainのリリース統合時は `Pending publication` のままにして、Pagesの配置がスキップされることを確認する。
PyPIで実ファイルを照合した後に公開記録PRで `## [X.Y.Z] - YYYY-MM-DD` に更新する。
開発版の表記を外し、比較表と根拠を同じ変更に入れる。Pagesは公開中のwheelとsdistを確認してから配置される。

開発中のCPU比較は測定手順の確認に使う。配布用wheelのSHA-256、全エンジンの版、辞書、入力、採点器、
スレッド数とバッチ幅をそろえて再測定し、日英の比較表を同じ集計から更新する。
かなだけを返す処理とアクセントを含む解析、1件の応答時間と1秒間の処理件数を分ける。
実装が提供しない値や取得に失敗した項目を0と記載しない。
Issue #132への返信は公開時に最新の反応を再確認し、追加キャッシュの範囲、反復文と異なる文の結果、
出力一致、起動時間とメモリを説明する。公開と外部への返信はそれぞれ依頼範囲を確認して行う。
