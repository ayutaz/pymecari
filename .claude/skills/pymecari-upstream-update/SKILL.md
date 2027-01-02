---
name: pymecari-upstream-update
description: 上流 google/mecari の新しいコミットやモデルのリリース（models-YYYYMMDD）に pymecari を追従させる手順（submodule と native/UPSTREAM_COMMIT、patches の当て直し、モデルの SHA256・サイズ、golden の作り直し、公式 CLI との互換確認、ドキュメント）。「上流を更新して」「新しいモデルに対応して」「上流に追従して」と言われたとき、または上流に新しいコミットやモデルが出ているのを見つけたときに使う。
---

# 上流 Mecari への追従

AGENTS.md のルール「submodule の SHA を勝手に動かさない。上流の更新は専用の変更で、互換テストの結果と一緒に行う」に従い、
**この作業だけの作業ブランチ**（例: `chore/upstream-models-YYYYMMDD`）で行う。進め方の基本は `pymecari-dev-workflow` skill。
上流追従の PR も `develop` に通常マージする。`main` への反映は `pymecari-release` の `release/*` 経由で行う。
調査だけのときは固定値を変更しない。上流への書き込みは行わない。
0.6 の比較基準は Mecari `651b2de`、Mecari `models-20261226`、Google Tenji の空白モデル
`models-20261227`。v0.7候補の現在の固定値は `native/UPSTREAM_COMMIT` の Mecari
`4c44452e`、Gloop `22bea88f`、Subako NLP `44921e5e` である。作業開始時に実ファイルと
各リポジトリの最新HEADを再確認する。最新Subako `546599a4` とGloop `697cb9aa` は候補固定値に
まだ取り込まず、依存差分と学習・推論への影響を個別に記録する。

上流の変更を採用したら `pymecari-dev-workflow` の「開発と同時に Pages を更新する」に従う。モデル一覧、読みの例、
差分がある測定値と移行時の注意を日英で更新する。同じ条件で再計測していない数値に新しいモデル名を付けない。公開済みの事実と候補版を区別する。

## 1. 調べる

`docs/audit/monitoring.md` の手順で対象コミットの台帳を作る。0.7 は `docs/audit/model-assets-v0.7.0.json`、公開済みの 0.6 は `docs/audit/model-assets-v0.6.0.json` と比較する。終了コード 1 は上流との差、2 は確認失敗。新しい配布元を採用する場合は版別の台帳にも反映し、過去の測定記録を残す。

```bash
gh api repos/google/mecari/commits --jq '.[0:10][]|.sha[0:7]+" "+.commit.committer.date+" "+(.commit.message|split("\n")[0])'
gh api repos/google/mecari/releases --jq '.[0:3][]|.tag_name+" "+.published_at'
gh api repos/google/mecari/git/ref/tags/models-YYYYMMDD --jq .object.sha   # モデルのタグが指すコミット
git -C third_party/mecari fetch -q origin
git -C third_party/mecari diff --stat <固定中> <新> ; git -C third_party/mecari diff <固定中> <新> -- MODULE.bazel .bazelrc ci/
```

- モデルタグとソースの固定先は別々に記録する。タグのコミットから採用候補までの差分を確認し、選定理由と互換試験を残す。Google Tenji のソースとモデルにも同じ確認を行う。
- 推論、入力変換、補助機能に加え、trainer、辞書生成、ICU、両 Linux 学習キットのバイナリと固定ハッシュへの影響を分けて確認する。
- `MODULE.bazel` で依存（subako_nlp、gloop、tcmalloc など）のコミットが変わっていないか見る。変わっていれば、
  その依存の差分（`git clone` して `git diff --stat 旧 新`）が、pymecari のパッチを当てているファイルに触れていないか確認する。
  新しい依存や削除された依存があれば `THIRD_PARTY_NOTICES.md` と `licenses/` も見直す。

## 2. 新しいモデルを取得して検証する

Google Mecari と Google Tenji の各リリースで、実在する配布名、形式、公開チェックサムを確認し、専用の空キャッシュに取得する。
Mecari の解析5種、`pron_aligner`、`foreign_to_kana` と、別配布の `tenji_whitespace` を区別する。
各ファイルのバイト数と SHA256 を配布元と照合する。XZ は上限付きで展開して生データの値も測る。生の `.bin` は配布物自体が検証対象になる。
モデルやキャッシュを Git に追加しない。

## 3. submodule とパッチ

```bash
set -euo pipefail
# 新規作業ブランチで、採用する完全な commit ID を NEW_SHA に指定しておく
git -C third_party/mecari checkout --detach "${NEW_SHA:?}"
git -C third_party/mecari rev-parse HEAD > native/UPSTREAM_COMMIT
scratch=$(mktemp -d)
git -C third_party/mecari -c core.autocrlf=false archive HEAD | tar -x -C "$scratch"
git -C "$scratch" init -q
for p in "$PWD"/patches/*.patch; do
  git -C "$scratch" apply --whitespace=nowarn "$p"
done
```

差分と適用順を確認し、上流で修正済みの変更は重ねない。`patches/README.md` に目的と根拠を残す。
依存側のパッチも Bzlmod の順に確認する。特に 0007 の Tenji と 0016 の XZ・marisa-trie を確認する。

0013の検索キャッシュ、0018の文内の特徴量再利用、0019の解決済みIDと辞書境界の再利用は個別に確認する。
0019は0013と0018に依存する。基本特徴量に文脈やアクセントに依存する項目が増えた場合は、再利用の条件を見直す。上流で同等の処理が変わったときは、
`docs/BUILDING.md` の Independent CLI comparison に沿ってパッチの有無だけが異なるビルドを作る。
文頭の参照範囲、候補順、読みとアクセントの一致、重複の多い入力と異なる文での速度を調べる。
共有ヘッダーが変わった場合は学習キットの再検証も記録する。

## 4. 固定値と CI

- `src/pymecari/models.py` の配布元、リリース、ファイル名、サイズと SHA256 を更新する。`scripts/ci/fetch_models.py` は同じ定義を読む。
- `src/pymecari/_training.py`、キットの生成・監査、ICU、`scripts/ci/native_catalog.json` と `scripts/ci/source_inputs.py`、同梱許諾文を確認する。実際のソース、パッチとビルド入力を照合してから記録を更新する。
- `git grep` で旧 SHA、モデル版、サイズを検索し、テスト、Actions のキャッシュ、配布検証、例を確認する。過去の測定値は残す。

学習ツールの変更時は `src/pymecari/training_kit.py` の上流・ICU・アーカイブの固定値と通知一覧を検査する。`scripts/ci/check_training_variants.py` で5モデルの再読み込みとピッチ付き2モデルの学習を確認する。数値が変わった場合は原因を調べ、固定した評価集合の使い回しで再調整しない。

## 5. ビルドと検証（WSL）

WSL の作業コピーに同期して、上流を同じコミットにし、`build_native.py --with-cli --test` でライブラリと公式 CLI を作る
（WSL はスクリプトファイルで実行する。`pymecari-dev-workflow` 参照）。続けて:

1. `.github/workflows/compatibility.yml` の比較手順で `scripts/ci/fetch_models.py --print-path` の結果を使用する。5モデルの `compare_with_cli.py`、読み・発音4モデルの `compare_markup_with_cli.py` を実行する。tenji は `--no-predict-accents --no-accent-metrics` を付ける。Linux 2系統を確認し、同じ SHA で `tenji-reference=true` の比較と上流テストを別途確認する。
2. 変更前の golden と差分を調べ、根拠がある場合だけ Linux または macOS で `PYMECARI_CACHE_DIR=… PYTHONPATH=src python scripts/update_golden.py` を実行する。追加学習の固定評価は別管理とし、再調整する前に新しい評価文と条件を固定する。`docs/TRAINING.md` の手順でキットの再現性も確認する。
3. テスト: `pytest tests`（WSL。`PYMECARI_CACHE_DIR`、`PYMECARI_OFFLINE=1`、`PYTHONPATH=src`、`MECARI_TEST_MODEL_DIR` に新モデルのディレクトリ）。
   ruff と mypy は現在の仮想環境を確認し、CI と同じ依存で実行する。過去のエラー件数を許容基準にしない。
   既存問題との切り分けには独立した変更前の checkout を使い、無関係な作業を stash しない。
4. README・API.md・PIPER_PLUS.md の出力例を新しいモデルで実行し、変わっていれば直す（「models-YYYYMMDD の出力」と書いてある箇所）。
   **WSL の `src/` を同期してから実行する。** 同期前の `models.py`（古い `MODEL_RELEASE`）のままだと、キャッシュにある旧モデルで動き、
   「変わっていない」と誤って判断してしまう（0.2.1 の作業で一度起きた）。実行時に `pymecari.models.MODEL_RELEASE` を表示して確かめる。

### 0.6 の比較対象

- モデル版や評価集合が変わる場合は `benchmarks/data/domain_baseline.json` の流用を避ける。両 Linux の変更行と採点対象を確認し、`docs/RELEASING.md` に沿って基準を更新する。
- CI の `quality` と `quality-aarch64` で `quality.json` を保存し、更新前後で同じ入力・設定・モデル種別を比較する。`readings_pitch` と `prons_pitch` は読みと発音の正解を分け、第一候補・別解、境界・核をそれぞれ照合する。`profile-timing.json` は性能の参考値とする。
- モデル配布が変わる場合は、専用キャッシュで `pymecari cache inspect`、`cache export` と別の空キャッシュへの `cache import` を確認する。`PYMECARI_OFFLINE=1` で読み直す。旧キャッシュは比較用に残す。
- 点字は上流ソース、分かち書きモデル、読みモデルを別々に記録する。辞書・部分指定を使う場合は原文からかな、かなから点字の位置をそれぞれ検査する。
- `benchmark.yml` の `external-evaluation=true` で外部評価を再測定する場合は、wheel の元の SHA、入力ハッシュと比較対象を記録する。異なるデータセットの件数を独立標本として合算しない。

### 出力の変化の扱い

- golden の差分は、文の id ごとに、変わったトークンを並べて読む（良くなったものと悪くなったものの両方がある）。
- 形式に互換性がある場合は、版を確認した新旧ライブラリと新旧モデルの組合せで同じ文を比較し、モデルと推論コードの影響を切り分ける。
- 既存テストの期待値が新しいモデルで外れたとき:
  - 正しい出力に変わった → 期待値を直す。
  - 誤った出力に変わった（例: 0.2.1 の「鉛筆を二本」→ ふたほん）→ `pytest.mark.xfail(strict=True, reason=…)` にする。
    上流で直ればテストが失敗して気づける。テストを消したり、誤った出力を期待値にしたりしない。
    CI の `scripts/ci/assert_no_skips.py` は skip を失敗扱いにするが、xfail（JUnit の `<skipped type="pytest.xfail">`）は数えない
    （0.2.1 で対応。それ以前のコミットでは xfail もエラーになる）。
  - CHANGELOG の「Output changes」に、文の数と良くなった例・悪くなった例を書く。
- 上流のモデルの不具合は、上流に issue を立てず、報告文を用意してユーザーに渡す（AGENTS.md）。

## 6. ドキュメント

- 現状を表す箇所は新しい値にする: `AGENTS.md`（構成の submodule の行）、`docs/BUILDING.md`、`docs/ARCHITECTURE.md`、`docs/MODELS.md`（版、サイズ表）、
  `docs/API.md`、`docs/design/python_api_contract.md`、`docs/TROUBLESHOOTING.md`、`docs/RELEASING.md`、`THIRD_PARTY_NOTICES.md`、README 2 つ、
  `tests/data/README.md`（golden を生成した環境）。
- **過去の測定記録は書き換えない**（BENCHMARKS.md の表、PIPER_PLUS.md の実測、README のベンチマーク。測った版が書いてある）。
- CHANGELOG の `[Unreleased]` に、上流コミット、モデルの版、出力の変化（golden の差分の要約）、パッチの変更を書く。
- 版の付け方は `pymecari-release` skill（API と C ABI が変わらなければ patch）。

## Mecari と Tenji の互換性を再確認する

Mecari の `b8abaefd` で旧ファイルAPIが削除された。これ以降を試すときは
Tenji の `514f4f39` 以降と合わせ、0015の重複を確認する。
[空白の境界例](../../../docs/audit/v070-upstream.md)は通常のJSUTと分け、
5モデルで文字位置・トークン・発音・アクセント句を比較する。
0013は0018・0019が使う一括検索も提供する。キャッシュだけを測るときは
インターフェースと候補順を維持し、モデル内蔵キャッシュ、否定判定用のフィルター、
追加の検索結果キャッシュを区別する。パッチ変更後は実体から
`scripts/ci/native_catalog.json` の `sdist.patches` を再計算して照合する。
