---
name: pymecari-upstream-update
description: 上流 google/mecari の新しいコミットやモデルのリリース（models-YYYYMMDD）に pymecari を追従させる手順（submodule と native/UPSTREAM_COMMIT、patches の当て直し、モデルの SHA256・サイズ、golden の作り直し、公式 CLI との互換確認、ドキュメント）。「上流を更新して」「新しいモデルに対応して」「上流に追従して」と言われたとき、または上流に新しいコミットやモデルが出ているのを見つけたときに使う。
---

# 上流 Mecari への追従

AGENTS.md のルール「submodule の SHA を勝手に動かさない。上流の更新は専用の変更で、互換テストの結果と一緒に行う」に従い、
**この作業だけの作業ブランチ**（例: `chore/upstream-models-YYYYMMDD`）で行う。進め方の基本は `pymecari-dev-workflow` skill。
0.2.1 の更新例（`8c688b8` / `models-20261212` から `00416d6` / `models-20261217`）を
踏まえ、現行の更新では実行時点の固定 SHA とモデルタグを必ず再取得する。v0.5候補の比較点は
Mecari `e6e47b6bf48fe26dff37d8eb224374674626a676` と `models-20261223` である。

## 1. 調べる

```bash
gh api repos/google/mecari/commits --jq '.[0:10][]|.sha[0:7]+" "+.commit.committer.date+" "+(.commit.message|split("\n")[0])'
gh api repos/google/mecari/releases --jq '.[0:3][]|.tag_name+" "+.published_at'
gh api repos/google/mecari/git/ref/tags/models-YYYYMMDD --jq .object.sha   # モデルのタグが指すコミット
git -C third_party/mecari fetch -q origin
git -C third_party/mecari diff --stat <固定中> <新> ; git -C third_party/mecari diff <固定中> <新> -- MODULE.bazel .bazelrc ci/
```

- **submodule は、モデルのリリースタグが指すコミットに合わせる**（モデルと推論コードの組を上流と同じにするため）。
- 推論に関係する変更か見る: `mecari/web_demo/` や `trainer`、`importers/` は推論に影響しない。`counter_suffix/`、`semiotic/`、
  `*.proto`、`pitch_accent/`（学習用を除く）、`io.cc` は影響しうる。
- `MODULE.bazel` で依存（subako_nlp、gloop、tcmalloc など）のコミットが変わっていないか見る。変わっていれば、
  その依存の差分（`git clone` して `git diff --stat 旧 新`）が、pymecari のパッチを当てているファイルに触れていないか確認する。
  新しい依存や削除された依存があれば `THIRD_PARTY_NOTICES.md` と `licenses/` も見直す。

## 2. 新しいモデルを取得して検証する

```bash
mkdir -p <scratchpad>/mYYYYMMDD && cd <scratchpad>/mYYYYMMDD
for f in SHA256SUMS.txt mecari_readings.bin mecari_readings_pitch.bin mecari_prons.bin mecari_prons_pitch.bin mecari_tenji.bin mecari_pron_aligner.bin mecari_foreign_to_kana.bin; do
  curl -sSLf -o $f https://github.com/google/mecari/releases/download/models-YYYYMMDD/$f; done
sha256sum -c SHA256SUMS.txt
```

展開後のサイズと SHA256（`ModelSpec.bin_size` / `bin_sha256` に使う。tenji と補助モデルも
省略せず、実際の形式に合わせて記録する）:

```python
import hashlib
import lzma
from pathlib import Path

for n in ["readings", "readings_pitch", "prons", "prons_pitch", "tenji",
          "pron_aligner", "foreign_to_kana"]:
    path = Path(f"mecari_{n}.bin")
    if not path.exists():
        path = path.with_suffix(".bin.xz")
    raw = path.read_bytes()
    decoded = lzma.decompress(raw) if path.suffix == ".xz" else raw
    print(n, hashlib.sha256(raw).hexdigest(), len(raw),
          len(decoded), hashlib.sha256(decoded).hexdigest())
```

まず今のライブラリのまま `Analyzer(model_path=…)` で 5 つのモデルを読めるか試すと、形式の互換性が早くわかる
旧版モデルとの互換性は履歴として記録し、現行候補の5モデルと補助モデルを実モデルで検証する。

## 3. submodule とパッチ

```bash
git switch -c chore/upstream-models-YYYYMMDD develop
git -C third_party/mecari checkout -q <新コミット全桁>
printf '<新コミット全桁>\n' > native/UPSTREAM_COMMIT     # 合わないと build_native.py が止まる
```

パッチの試し当て（scratchpad に書き出して確かめる。`build/ws` は使わない）:

```bash
S=<scratchpad>; rm -rf $S/ws_new && mkdir -p $S/ws_new
git -C third_party/mecari archive HEAD | tar -x -C $S/ws_new
cd $S/ws_new && git init -q
for p in <repo>/patches/*.patch; do GIT_CEILING_DIRECTORIES=$S git apply -p1 --whitespace=nowarn "$p" && echo "OK $p" || echo "NG $p"; done
```

- 当たらないときは、多くがハンクの前後の行（例: `MODULE.bazel` の依存の `commit = "…"` 行）が変わったため。
  その行だけを新しい値に直す（0.2.1 では 0005 の subako_nlp のコミット行）。後のパッチ（0006）は前のパッチを前提にしているので、
  前のパッチが当たれば連鎖して当たる。
- パッチの中身（`ci/*.patch` が当てる依存側のファイル）が変わった場合は、`patches/README.md` の説明も更新する。

## 4. コードと CI の値を書き換える

次のファイルの旧い版・SHA256・サイズを、新しい値に置き換える（旧値で grep して漏れを探す）:

- `src/pymecari/models.py`（`MODEL_RELEASE`、各 `_spec` の sha256・size・bin_size・bin_sha256）
- `scripts/ci/fetch_models.py`（`RELEASE`、`MODELS`）、`scripts/compare_with_cli.py`（使用例）
- `tests/unit/test_models.py`、`tests/unit/test_convert.py`、`tests/integration/test_model_mmap.py`（展開後サイズ）
- `.github/actions/install-test/action.yml`、`.github/workflows/{ci,benchmark,compatibility}.yml`（キャッシュキーとモデルのパス）

```bash
grep -rnE "<旧版>|<旧コミット短縮>|<旧 SHA256 の先頭 8 桁>|<旧サイズ>" --exclude-dir=third_party --exclude-dir=.git --exclude-dir=build --exclude-dir=__pycache__ --exclude-dir=.mypy_cache --exclude-dir=_lib .
```

## 5. ビルドと検証（WSL）

WSL の作業コピーに同期して、上流を同じコミットにし、`build_native.py --with-cli --test` でライブラリと公式 CLI を作る
（WSL はスクリプトファイルで実行する。`pymecari-dev-workflow` 参照）。続けて:

1. 公式 CLI との一致（4 読み・発音モデル＋tenji。tenji は pitch/markup を要求せず、点字変換は Tenji 参照系で別比較）:
   `scripts/compare_with_cli.py --cli build/bin/mecari_analyze_main --model <M>/mecari_<m>.bin --input tests/data/test_sentences.tsv --backend pymecari`
   と `scripts/compare_markup_with_cli.py`。すべて一致してから次へ。
2. golden の作り直し: `PYMECARI_CACHE_DIR=… PYTHONPATH=src python scripts/update_golden.py`（Linux か macOS で。Windows では作らない）。
   差分（`git diff --stat tests/data/golden`）を見て、変わった文と内容を把握する。CHANGELOG に書く材料になる。
3. テスト: `pytest tests`（WSL。`PYMECARI_CACHE_DIR`、`PYMECARI_OFFLINE=1`、`PYTHONPATH=src`、`MECARI_TEST_MODEL_DIR` に新モデルのディレクトリ）。
   ruff と mypy は現在の仮想環境を確認し、CI と同じ依存で実行する。過去のエラー件数を許容基準にしない。
   既存問題との切り分けには独立した変更前の checkout を使い、無関係な作業を stash しない。
4. README・API.md・PIPER_PLUS.md の出力例を新しいモデルで実行し、変わっていれば直す（「models-YYYYMMDD の出力」と書いてある箇所）。
   **WSL の `src/` を同期してから実行する。** 同期前の `models.py`（古い `MODEL_RELEASE`）のままだと、キャッシュにある旧モデルで動き、
   「変わっていない」と誤って判断してしまう（0.2.1 の作業で一度起きた）。実行時に `pymecari.models.MODEL_RELEASE` を表示して確かめる。

### 出力の変化の扱い

- golden の差分は、文の id ごとに、変わったトークンを並べて読む（良くなったものと悪くなったものの両方がある）。
- 原因の切り分け: **古いライブラリ（前の上流コミット）+ 新しいモデル** で同じ文を解析する。同じ出力なら原因はモデル、違えば推論コード。
  Windows ホストの `src/pymecari/_lib/mecari_capi.dll` は前の版のままのことが多いので、`Analyzer(model_path=…)` ですぐ試せる。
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
