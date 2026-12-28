---
name: pymecari-release
description: pymecari の新しい版（X.Y.Z）を PyPI と GitHub Release に出す手順（CHANGELOG、develop → main のリリース PR、タグ、release.yml、pypi 環境の承認、Release の公開、リリース後の確認と告知文）。「リリースして」「0.x.y を出して」「告知文を考えて」と言われたときに使う。
---

# pymecari のリリース

正式な手順書は `docs/RELEASING.md`（必ず先に読む）。ここには、実際のリリース（0.1.0〜0.3.0）でわかった進め方と注意点を書く。
ブランチ・PR・CI の基本は `pymecari-dev-workflow` skill。

## 版の決め方（0.x の間）

- **patch（0.x.Y）**: 不具合修正、上流の修正とモデルの更新への追従（API と C ABI が変わらないもの）、ドキュメント。
  出力（読み・アクセント）が変わる場合も patch でよいが、CHANGELOG とリリースノートの冒頭に「出力が変わる」ことと、
  前の出力が必要なら前の版に固定する方法（`pymecari==0.2.0`）を書く。
- **minor（0.Y.0）**: Python の API や C ABI の関数を足す・変える変更、新機能。
- 版は git タグから setuptools-scm が決める。手で書き換えるファイルはない。

## 手順

1. **作業ブランチで CHANGELOG を作る。** `## [Unreleased]` の下に `## [X.Y.Z] - YYYY-MM-DD` を作り、
   上流のコミット、モデルの版、C ABI の版を書く。✅ / 🚧 は検証の状況に合わせる。
   `docs/RELEASING.md` の「Check and record」の各値（上流コミット、`MODEL_RELEASE`）が最新か確かめる。
2. 作業ブランチ → `develop` の PR を出し、CI がすべて成功したらマージする。
3. **リリース PR（`develop` → `main`）** を出す。タイトルは `Release X.Y.Z: develop into main`。
   対象 SHA と必須 workflow の run ID を照合し、全ジョブ成功後にマージする。部分的な PR checks 表示だけで判断しない。
   マージ後の main SHA でも全 wheel・CI・docs・公式 CLI 比較の成功を確認してからタグを作る。
   main への push で docs サイトと Benchmark も動く。
   v0.5.0 では、6 wheel、CPython 3.11–3.15 と free-threaded 3.13t–3.15t の
   install-test、オンライン/オフライン smoke、5モデルの CLI 比較、Tenji の
   参照ベクター、GIL 状態を同じ最終 SHA で確認する。ローカル wheel や
   キャンセル済み run はこのゲートの代用にしない。
4. **タグを打つ**（main を pull してから。タグは main のマージコミットに打つ）:
   ```bash
   git switch main && git pull --ff-only
   git tag -a vX.Y.Z -m "pymecari X.Y.Z"
   git push origin vX.Y.Z
   git switch develop
   ```
   push したタグは動かさない・消さない。失敗したら次の patch 版を出す。
5. **release.yml を見守る。** タグの push で `Release` と、タグ向けの `Build wheels` の 2 つが同時に動く。
   - タグ向けの `Build wheels` は、Release の中の build と同じ内容で、macOS のランナーを取り合って Release を遅らせる。
     0.2.0 では取り消した（`gh run cancel <id>`）。取り消すと集計ジョブ「Build wheels OK」だけが失敗表示になるが、問題はない
     （聞かれたらそう説明する）。
   - Release の build・検査・下書き Release の作成まで成功すると、`pypi` 環境の承認待ちで止まる。
6. **`pypi` 環境の承認はユーザーが行う。** Claude からの承認は auto mode の自動チェックで止められる。別の手段で回避しない。
   ユーザーには、GitHub の画面（run のページの「Review deployments」）か、次のコマンドを案内する:
   ```bash
   gh api repos/ayutaz/pymecari/actions/runs/<RUN_ID>/pending_deployments --jq '.[].environment.id'
   gh api -X POST repos/ayutaz/pymecari/actions/runs/<RUN_ID>/pending_deployments \
     -F 'environment_ids[]=<ENV_ID>' -f state=approved -f comment='release X.Y.Z'
   ```
   ユーザーは `! <command>` で実行できる。
7. **公開後の確認:**
   - PyPI: `curl -s https://pypi.org/pypi/pymecari/json | python -c "import json,sys; d=json.load(sys.stdin); print(d['info']['version'], len(d['releases']['X.Y.Z']))"`
     （wheel 6 個と sdist 1 個の 7 ファイル）。
   - 下書きの GitHub Release を確認して公開する: `gh release edit vX.Y.Z --draft=false --latest`。
     本文に上流コミット、モデルの版、C ABI の版、出力の変化（あれば）を書く。
   - クリーンな環境で `pip install pymecari==X.Y.Z` → `python -c "import pymecari; print(pymecari.__version__); print(pymecari.reading('東京'))"`。
     Windows ホストなら scratchpad に venv を作って確かめられる。
8. **リリース後の片付け:** `docs/RELEASING.md` の Status 行を更新する（ドキュメントのみの PR）。
   main にしかないマージコミットは、ファイルの差がなければ develop に戻さなくてよい。

## 告知文（X）

ユーザーが投稿する。Claude は文案だけ出す。

- 指定がなければ **1 ポスト・日本語**。技術用語と英語はなるべく減らす。
- 「非公式」を必ず入れる（例: 「Google の読み・アクセント推定器 Mecari を Python で使える非公式ライブラリ」）。
- 数値は `docs/BENCHMARKS.md` などの実測値だけを使う。測った環境を返信の中で添える。
- 文字数は X の重み付きで 280 以内にする。Unicode の範囲 0–4351、8192–8205、8208–8223、8242–8247 は 1、
  それ以外（全角・絵文字）は 2、URL は 23 として数える。scratchpad に小さな Python で数えて確かめる。
- 案は 2 つ（箇条書き型と文章型）出し、コードブロックに入れてコピーしやすくする。
