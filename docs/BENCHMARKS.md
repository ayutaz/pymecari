# ベンチマークと精度評価

pymecari（Google Mecari の非公式 Python バインディング）の速度・メモリ・精度の実測値と、その測り方です。
導入を検討している人は「要約」と「要点」を、計測を再現・更新する人は「測定条件」以降を読んでください。

## 要約

測った場所は 2 か所です。GitHub Actions の 3 環境（[Benchmark run 49734974940](https://github.com/ayutaz/pymecari/actions/runs/49734974940)、2026-12-16、commit `353bfc5`、wheel `0.0.1.dev58`）と、開発機 1 台（2026-12-15、`src/` から `0.0.1.dev3`）。
どれも 1 回だけ実行した値で、傾向を見るためのものです（「結果を読むときの注意」）。

> **0.2.0 の変更より前の値です。** この文書の公開値は、推論を速くする `patches/0006`、ネイティブ一括 API、
> 展開済みモデルの mmap（いずれも pymecari 0.2.0 以降）を入れる前の wheel で測りました。変更後の実測値は、
> 1 台のマシンで変更前後を交互に測った「[大規模処理と 0.2.0 の最適化（実測）](#大規模処理と-020-の最適化実測)」
> （推論・一括処理・初期化とメモリ・大量データ）にあります。
> この文書の CI の値は、まだ測り直していません。<!-- TODO(verify): 0.2.0 の wheel で Benchmark ワークフローを実行し、要約と表を更新する。 -->

### 測定環境

| | CI: Linux x86_64 | CI: macOS arm64 | CI: Windows x64 | ローカル: macOS arm64 |
|---|---|---|---|---|
| runner / マシン | `ubuntu-24.04` | `macos-15` | `windows-2025` | 開発機 |
| CPU（論理 CPU 数） | Intel(R) Xeon(R) 6975P-C（4） | Apple M1 (Virtual)（3） | AMD64 Family 25 Model 17 Stepping 1, AuthenticAMD（4） | Apple M4 Max（16） |
| OS | Ubuntu 24.04 | macOS 15.8.3 | Windows Server 2025 | macOS（Darwin 25.2.0） |
| 計測側 Python | CPython 3.12.16 | CPython 3.12.10 | CPython 3.12.10 | 3.12.12 |
| pymecari | wheel `0.0.1.dev58` | wheel `0.0.1.dev58` | wheel `0.0.1.dev58` | `src/` から `0.0.1.dev3` |

### 速度（1 文あたりの p50、ms。小さいほど速い）

| タスク | 実装 | Linux | macOS | Windows | ローカル |
|---|---|---|---|---|---|
| (a) テキスト → カタカナ発音 | pymecari `prons` | 0.315 | 0.569 | 0.496 | 0.233 |
| | pyopenjtalk `g2p(kana=True)` | 0.039 | 0.061 | 0.041 | 0.019 |
| | pyopenjtalk-plus | 0.277 | 0.304 | 0.383 | 0.155 |
| (b) テキスト → アクセント付き情報 | pymecari `prons_pitch` | 0.767 | 1.582 | 1.381 | 0.446 |
| | pyopenjtalk `extract_fullcontext` | 0.093 | 0.147 | 0.136 | 0.064 |
| | pyopenjtalk-plus | 0.360 | 0.514 | 0.485 | 0.195 |

### 初期化とメモリ

| 項目 | Linux | macOS | Windows | ローカル |
|---|---|---|---|---|
| pymecari の初期化 ms（`prons` / `prons_pitch`） | 556 / 874 | 742 / 1037 | 573 / 886 | 401 / 620 |
| pymecari の初期化後 RSS MiB（`prons` / `prons_pitch`） | 66.2 / 77.7 | 133.6 / 176.4 | 51.2 / 62.9 | 131.2 / 175.8 |
| pyopenjtalk の初期化後 RSS MiB（(a)） | 45.1 | 35.2 | 36.1 | 38.0 |
| pyopenjtalk-plus の初期化後 RSS MiB（(a)） | 115.1 | 80.6 | 80.8 | 88.0 |

速度・初期化・メモリの値は、どれも下の「OpenJTalk 系との比較」の表から取った。初期化はモデルの xz 展開を含む。

### 精度（全環境で同じ値）

| 指標 | pymecari `prons` | pymecari `prons_pitch` | pyopenjtalk | pyopenjtalk-plus |
|---|---|---|---|---|
| JSUT basic5000: 読みの文完全一致 %（strict） | 91.72 | 90.98 | 71.54 | 75.64 |
| hard_readings（自作 165 文）: 読みの文完全一致 %（strict） | 86.06 | 87.27 | 89.09 | 92.12 |
| JSUT basic5000: アクセント句単位の一致率 %（句末核を平板と同一視） | — | 94.27 | 59.60 | 67.60 |

- JSUT の値は、Mecari の学習データと重なっていて高く出ている可能性がある（「結果を読むときの注意」）。
- CI の値はすべて commit `353bfc5` で測った。Windows でだけ辞書を誤って読む上流の不具合を直す `patches/0005` を含む。
  この run では、3 環境の予測が文ごとにすべて一致した（「精度評価」の注記）。

## 要点

### CI（GitHub Actions の 3 環境）

- **単文推論は pyopenjtalk が速い。** 3 環境とも、1 文あたりの p50 で pyopenjtalk は pymecari より 8〜12 倍速い。
  (a) カタカナ発音（pymecari `prons`）: Linux 0.315 ms 対 0.039 ms（8.1 倍）、macOS 0.569 対 0.061 ms（9.3 倍）、Windows 0.496 対 0.041 ms（12.1 倍）。
  (b) アクセント付き情報（pymecari `prons_pitch`）: Linux 0.767 対 0.093 ms（8.2 倍）、macOS 1.582 対 0.147 ms（10.8 倍）、Windows 1.381 対 0.136 ms（10.2 倍）。
- **pyopenjtalk-plus と比べても、3 環境とも pymecari が遅い。** (a) は Linux 1.1 倍（0.315 対 0.277 ms）、macOS 1.9 倍（0.569 対 0.304 ms）、Windows 1.3 倍（0.496 対 0.383 ms）。
  Linux の差は小さく、実行ごとのぶれの範囲かもしれない（「結果を読むときの注意」）。
  (b) は Linux 2.1 倍、macOS 3.1 倍、Windows 2.8 倍遅い。
- **初期化は pymecari が一桁遅い。** モデルの xz 展開を含めて `prons` 556〜742 ms、`prons_pitch` 874〜1037 ms。pyopenjtalk は 58〜112 ms、pyopenjtalk-plus は 163〜285 ms。
- **メモリ**: 初期化後の RSS は pymecari `prons` が 51.2〜133.6 MiB、`prons_pitch` が 62.9〜176.4 MiB で、OS による差が大きい（macOS が Linux の約 2 倍）。
  pyopenjtalk は 35.2〜45.1 MiB、pyopenjtalk-plus は 80.6〜115.1 MiB（Peak は 179.1〜372.9 MiB）。
  <!-- TODO(verify): macOS の RSS が Linux / Windows の約 2 倍になる理由（測り方、アロケータ、ページの数え方）は調べていない。 -->
- **並列**: runner の論理 CPU は 3〜4 個しかない。`analyze_batch` の `prons` は 1 → 4 スレッドで Linux 1,643 → 3,521 文/秒（2.1 倍）、macOS 878 → 2,443 文/秒（2.8 倍）、Windows 1,126 → 2,904 文/秒（2.6 倍）。
  4 → 8 スレッドは、4 モデル・3 環境で −15 %〜+30 % とばらつき、安定しては伸びない。
- **精度**: 表の値は 3 環境で同じ（下の「精度評価」）。JSUT basic5000 では pymecari が OpenJTalk 系を上回り、自作の hard_readings では pymecari が最も低い。
- **環境による出力の差**: この run では、予測を文ごとに比べても 3 環境で違いは無かった。patches/0005 を入れる前の前回の run では、Windows x64 の `prons` で 5,000 文中 1 文だけ違う読みになっていた（下の「精度評価」の注記）。

### ローカル（開発機の Apple M4 Max）

- **初期化**: pymecari はモデルの xz 展開を含めて 0.39 秒（`readings` / `prons`）〜 0.62–0.65 秒（`*_pitch`）。pyopenjtalk は 0.03 秒、pyopenjtalk-plus は 0.09 秒で、pymecari が一桁以上遅い。サーバーのように 1 度だけ初期化する用途向き。
- **単文推論**: `prons` の p50 は 0.21–0.23 ms、`prons_pitch` は 0.45–0.47 ms。pyopenjtalk（`g2p(kana=True)` p50 0.019 ms、`extract_fullcontext` 0.064 ms）より 7〜12 倍遅い。pyopenjtalk-plus（0.16 / 0.20 ms）と比べると、(a) で 1.5 倍、(b) で 2.3 倍遅い。
- **並列**: `analyze_batch` は 8 スレッドで 1 スレッドの約 4〜6 倍（`prons` 約 2,400 → 10,100 文/秒、`prons_pitch` 約 1,200 → 7,400 文/秒）。
- **メモリ**: 初期化後の RSS は `prons` で約 131 MiB、`prons_pitch` で約 177 MiB（Python 本体の約 21 MiB を含む）。pyopenjtalk は 38 MiB（辞書は mmap で、触れたページだけ数える）、pyopenjtalk-plus は 88 MiB（Peak 215 MiB）。
- **読みの精度**: JSUT basic5000 では pymecari の文完全一致が 91–92 %（strict）で、pyopenjtalk 72 %、pyopenjtalk-plus 76 % を大きく上回る。ただし下の「学習データとの重複」に注意。自作の難読文（165 文）では pymecari 86–87 %、pyopenjtalk 89 %、pyopenjtalk-plus 92 % で、pymecari が最も低い。
- **アクセント（JSUT、句末核を平板と同一視）**: 句境界 F1 は pymecari 98.7 / pyopenjtalk 86.6 / pyopenjtalk-plus 91.3、核 F1 は 96.6 / 72.4 / 79.6、句単位の一致率は 94.3 / 59.6 / 67.6 %。読みと同じく、学習データとの重複の可能性がある。

## 性能退行の検知（CI）

`benchmark.yml` の `regression` ジョブ（linux-x86_64）は、測る wheel と基準の wheel（main への直前の push でビルドしたもの。
手動実行では `baseline-run` で実行 ID を指定できる）を同じランナー上の別々の venv に入れる。そのうえで、
`benchmarks/ab_regress.py` で両者をラウンドごとに交互に測る（既定 6 ラウンド、A→B と B→A を交互）。

- `single`: テスト文 345 文を `analyze()` で 1 文ずつ 3 周する時間
- `batch`: 同じ文を 20 倍にして `reading_batch()`（2 スレッド）で処理する時間
  （`reading_batch` の無い古い wheel では `analyze_batch()` で代用し、結果にどちらを使ったかを記録する）

判定には「測る wheel / 基準」の時間の比の中央値を使い、1.25 を超えたときだけジョブを失敗にする。
共有ランナーでは数 % の差は誤差なので、比は記録するが判定はしない。
それぞれの wheel は、自分が固定しているモデルのリリース（`pymecari.models.MODEL_RELEASE`）で測る。
計測しない最初の 1 回でだけ、`PYMECARI_OFFLINE=1` でもそのモデルを取得する。両者のリリースが違うとき（モデルの更新）は、
比にモデルの違いの影響も入るので、結果にそのことを書く。
（0.2.1 を main に入れたときの実行 50215207940 は、基準の 0.2.0 が使う `models-20261212` を取得していなかったため失敗した。）
<!-- TODO(verify): 25% のしきい値は、CI で何度か動かした後の比のばらつきを見て見直す -->

CI での初回の結果（2026-12-17、実行 49949312385、GitHub の ubuntu-24.04 ランナー、手動実行）:
測る wheel は `ci/perf-regression` ブランチ（develop に近い開発版）、基準は main の wheel（0.0.1.dev61、
`reading_batch` が無いので `analyze_batch` で測定）。

| 指標 | 基準（中央値 秒） | 測る wheel（中央値 秒） | 比の中央値（最小〜最大、6 ラウンド） | 判定 |
|---|---:|---:|---:|---|
| single | 1.070 | 1.023 | 0.963（0.927〜0.971） | ok |
| batch | 3.981 | 2.700 | 0.684（0.671〜0.689） | ok |

`batch` は API が違う（基準は全文の解析結果、測る wheel は読みだけ）ので、エンジンの速さだけの比較ではない。

ローカルでも同じように使える。

```bash
python benchmarks/ab_regress.py --baseline old.whl --candidate new.whl --out benchmarks/results/ab.json
```

## 大規模処理と 0.2.0 の最適化（実測）

pymecari 0.2.0 に入った性能の変更（ネイティブ一括 API・compact JSON・`analyze_iter`、推論を速くする `patches/0006`、
展開済みモデルの mmap）の前後を、同じ 1 台のマシンで測った値です。GitHub-hosted runner の値（この文書の要約と詳細）とは直接比べないでください。

- 「変更前」は、この作業の前の `develop`（`a2e72e0`、ツリーは `main` `67c351f` と同一）をそのままビルドしたライブラリです。
- 変更前後は交互に（A B A B …）測りました。回数は各表に書きます。

### 計測環境

| 名前 | 内容 |
|---|---|
| マシン | AMD Ryzen 9 5900X（12 コア / 24 スレッド）、メモリ 64 GiB |
| `local-wsl` | WSL2 Ubuntu 24.04.3、カーネル 6.18.58.1-microsoft-standard-WSL2、24 論理 CPU、メモリ 31 GiB 割り当て。Ubuntu clang 18.1.3（libstdc++）、`--config=opt`。CPython 3.12.3。perf（linux-tools 6.8.0-155） |
| `local-win` | Windows 11 Education 23H2（10.0.22631）。clang-cl 22.1.3（Visual Studio 18 同梱、MSVC STL、`/MT`）、`--config=opt`。CPython 3.12.13（uv） |
| モデル | models-20261212（`prons` SHA256 `c013b553…5bad5`、`prons_pitch` `43c1a804…7f3`、`readings` `2f7ab8d8…6cbe6ca`、`readings_pitch` `dfc832f0…cbe6ca`。全桁は `src/pymecari/models.py`） |
| 変更前のライブラリ | Linux `libmecari_capi.so` SHA256 `41cffa36…4aa1f`、Windows `mecari_capi.dll` `9b9f36e9…f7f8f7`（どちらも `pymecari_native_version` `0.1.dev67+ga2e72e0`） |
| コーパス | `benchmarks/gen_corpus.py`（版 `synth-v1`、seed 0）。下の表 |

| 文数 | 文字数 | SHA256 |
|---|---|---|
| 10,000 | 424,694 | `e0aeabdb9c86b5a71282591a0afa5efc865f96997c6e7fcef140a2bb8cd56de5` |
| 100,000 | 4,184,679 | `edf467e6bd5193dcee03b97e8c19896d304c6ff7484ae19910763a5255589e54` |
| 1,000,000 | 41,632,871 | `e7580290528f1984a8e2e63df3f1fa91b6e4b1768ddaf9f5205a362cfb4b9c4c` |

- ローカルの Linux は clang 18、CI の Linux wheel は manylinux_2_28 の clang 22 でビルドしている。コンパイラが違うので、Linux の絶対値は wheel と同じではない。
- デスクトップ機なので常駐プロセスはある。WSL と Windows は同じ CPU を共有するので、両方を同時には測らない。

### スレッド数と一括処理

`benchmarks/bench_scale.py`、`local-wsl`、`synth-100000.txt`（10 万文）、`prons_pitch`、入出力を含めない、1,024 文ずつ渡す。各 1 回の計測。

**変更前**（`analyze_batch`、2026-12-16 16:00〜16:23 UTC）:

| スレッド | 1 | 2 | 4 | 8 | 12 | 16 | 24 | 32 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 文/秒 | 250 | 428 | 770 | 932 | 1,107 | 1,058 | 993 | 1,002 |
| 使ったコア数（CPU 時間 / 実時間） | 1.07 | 2.06 | 3.64 | 5.35 | 5.64 | 5.63 | 5.74 | 5.81 |
| 最大 RSS MiB | 128.4 | 128.7 | 129.0 | 143.2 | 157.1 | 171.1 | 194.2 | 215.9 |

- 8 スレッドより先はほとんど伸びず、24 論理 CPU のうち約 5.8 コア分しか使えていなかった。
- 上限を決めていたのは、ネイティブ呼び出しの外で GIL を持ったまま走る処理（JSON デコード + 結果の構築）で、1 文あたり約 285〜350 µs（`prons` / `prons_pitch` で JSON デコード 90.8 / 91.5 µs、結果の構築 194.4 / 257.9 µs）
  （`benchmarks/profile_python.py`、1 万文、3 周の中央値）。スレッドを足しても上限は約 1 / 0.3 ms ≒ 3,000 文/秒になる。
- スレッドを増やすと RSS が 1 スレッドあたり約 3 MiB 増え、閉じた後も残った（glibc malloc のスレッドごとの arena と考えられるが、未確認）。

**変更後**（PR #19、2026-12-16 16:49〜17:06 UTC）。比は変更前の最良値（12 スレッドの 1,107 文/秒）との比:

| API | スレッド | 文/秒 | 変更前の最良値との比 | 使ったコア数 | RSS MiB: 定常 | 最大 | 閉じた後 |
|---|---|---|---|---|---|---|---|
| `analyze_batch` | 1 | 232 | — | 1.08 | 129.8 | 131.2 | 93.6 |
| `analyze_batch` | 4 | 683 | — | 3.21 | 135.5 | 135.8 | 102.3 |
| `analyze_batch` | 8 | 1,274 | 1.15 倍 | 4.86 | 146.5 | 146.2 | 111.7 |
| `analyze_batch` | 12 | 1,457 | 1.32 倍 | 6.14 | 155.3 | 155.4 | 121.9 |
| `analyze_batch` | 16 | 1,532 | 1.38 倍 | 7.17 | 166.9 | 166.8 | 130.8 |
| `analyze_batch` | 24 | 1,687 | 1.52 倍 | 9.10 | 185.8 | 184.8 | 151.1 |
| `analyze_iter` | 24 | 2,499 | 2.26 倍 | 14.05 | 161.9 | 160.6 | 126.4 |
| `analyze_iter(output="pron")` | 24 | 3,697 | 3.34 倍 | 19.79 | 150.5 | 149.1 | 115.9 |

- この表の `analyze_batch` は、1,024 文を 1 回のネイティブ呼び出しで処理していた版。4 つ以上のバッチに分けて、ネイティブの解析と
  Python での結果の組み立てを重ねる版（commit `4fe50e7`）で測り直すと、12 スレッドで **1,991 文/秒**（6.64 コア、最大 RSS 149.6 MiB）、
  24 スレッドで **1,999 文/秒**（8.10 コア、175.4 MiB）。変更前の最良値の約 1.8 倍（各 1 回、2026-12-16 17:3x UTC）。
- `analyze_iter` は解析と組み立てを重ねて処理する。結果オブジェクトを作る場合は Python 側の組み立てが上限を決め、
  読みだけ（`output="pron"`）なら 24 スレッドで約 20 コア分を使える。
- この変更（シリアライザの分離、段階別タイマー）による単文のネイティブ速度の遅れは、同じ条件（`CC=clang CXX=clang++`、`--config=opt`）で
  ビルドし直した変更前との交互計測で、回ごとのばらつき（±15 % 程度）の範囲内だった。
- 複数プロセスに分けた場合（4 プロセス × 6 スレッドで全結果 3,161 件/秒など）は [DATASET_PREPROCESSING.md](DATASET_PREPROCESSING.md) §4。

### 単文の速度（`patches/0006`）

`local-wsl`、2026-12-17。C++ だけの計測は `native/tools/mecari_profile`（合成コーパスの先頭 2,000 文）。

**変更前の内訳**（段階別タイマーあり、`--repeat=3 --warmup=1`）:

| モデル | ms/文 | 検証 | 正規化 | 解析（上流） | アクセント（上流） | 抽出 | シリアライズ |
|---|---:|---:|---:|---:|---:|---:|---:|
| `prons_pitch` | 3.74 | 0.0% | 0.3% | 41.2% | 57.9% | 0.3% | 0.3% |
| `prons` | 1.10 | 0.0% | 0.6% | 98.0% | — | 0.6% | 0.8% |
| `readings_pitch` | 2.99 | 0.0% | 0.3% | 40.5% | 58.6% | 0.2% | 0.3% |
| `readings` | 1.07 | 0.0% | 0.6% | 97.9% | — | 0.6% | 0.8% |

pymecari 自身の処理は 1〜2% で、残りは上流の解析とアクセント推定です。perf（`prons_pitch`、`perf record -F 999 -g`）では、
推論の時間の約 6 割が、特徴量の fingerprint を重みの番号に変える検索（gloop の Elias-Fano 列への `LowerBound` / `IteratorAt` など）でした。

**変更:** `patches/0006` は、この検索の結果をインデクサごとの直接写像の表（2^18 エントリ、2 MiB、全スレッドで共有）に覚え、
表に無いときは gloop に足した `Decoder::Find` で select 1 回で引きます。返す値はいつも元の検索と同じです。
合成コーパス 2 万文で、変更前と出力がすべて完全に一致しました（4 モデル × JSON / pron 出力 × 1 スレッド / 8 スレッドのネイティブ一括処理）。
gtest 37 件は通常のビルド・TSan（警告 0）・ASan（エラー 0）で通り、pytest は 960 件成功・1 件スキップ（ゴールデンテストと公式 CLI との一致を含む）。

**速度**（変更前の develop と変更後を交互に計測。1 スレッドは 2,000 文 × 3 周を 6 往復、一括は 2 万文を 4 往復。値は中央値）:

| 計測 | 変更前 → 変更後 | 変化 |
|---|---|---:|
| `prons_pitch` 1 スレッド（ms/文） | 3.22 → 2.23 | −31% |
| `prons` 1 スレッド（ms/文） | 1.09 → 0.79 | −28% |
| `prons_pitch` 一括 8 スレッド（文/秒） | 2,577 → 3,261 | +27% |
| `prons_pitch` 一括 24 スレッド（文/秒） | 4,055 → 5,366 | +32% |

Python から（`Analyzer.analyze()` を 1 文ずつ。2,000 文 × 2 周の平均と 1,000 文の p50。`PYMECARI_NATIVE_LIB` で交互に 6 往復した中央値）:

| モデル | 平均（ms/文） | p50（ms） |
|---|---|---|
| `prons_pitch` | 3.37 → 2.42（−28%） | 1.67 → 1.15（−31%） |
| `prons` | 1.83 → 1.63（−11%） | 1.11 → 0.68（−38%） |

- `prons` の値はばらつきが大きく、平均は 1.03〜2.07 ms だった（同じ PC で別の処理も動いていたためと考えられる）。
- 最大 RSS（`prons_pitch`、8 スレッド、計測ツールはモデルをコピーして読む）: 519,628 KB → 525,444 KB（+5.7 MiB）。
- 目標だった単文 −50% には届いていない。さらに縮めるには、上流の特徴量抽出（文字列を組み立ててハッシュする部分）を変える必要があり、未着手。

試したほかの方式（どれも変更前と交互に計測）:

| 方式 | 結果 |
|---|---|
| 共有の表だけ（`Find` なし） | `prons_pitch` −27%、`prons` −21% |
| 共有の表に `Find` を追加（採用） | 共有の表だけの版と比べて、`prons_pitch` −12%（10 往復すべてで速い）、`prons` −10%（6 往復すべてで速い） |
| スレッドごとの表、4,096 エントリ | `prons_pitch` −6%、`prons` −10% |
| スレッドごとの表、65,536 エントリ（1 スレッドあたり 1 MiB） | `prons_pitch` 約 −15% |
| 共有の表、2^20 エントリ（8 MiB） | 2^18 との差は計測のばらつきの範囲内（4 往復） |

**コンパイラの最適化オプション**（`local-wsl`、clang 18.1.3、依存ライブラリと上流の C++ を含めて同じフラグでビルド）。
`mecari_profile --threads=1 --repeat=3 --warmup=1 --no-stages`、`prons_pitch`、2,000 文。基準 → ThinLTO → `-O3` の順に交互に 6 往復:

| 名前 | 追加したフラグ | 件/秒（6 回の中央値） |
|---|---|---:|
| 基準 | なし（`-c opt`。clang では `-O2 -DNDEBUG`） | 321.2 |
| ThinLTO | `--copt=-flto=thin --linkopt=-flto=thin --linkopt=-fuse-ld=lld` | 333.7（+3.9%） |
| `-O3` | `--copt=-O3` | 314.1 |

- 出力（先頭 2,000 文の JSON）は 4 通りとも同じだった。
- `-march=x86-64-v3`（AVX2 必須で配布 wheel には使えない。上限の目安）は、別の 3 往復で 314.5〜328.5 件/秒で、基準（317.0〜320.8）と差がなかった。
- `-O3` の 6 回の値には 208 / 232 という外れ値があり、同じ PC の別の負荷によるものと考えられる（`-O3` で遅くなったとは判断していない）。
- `-O3` と v3 には効果が見られず、ThinLTO の差（約 4%）は共有の PC での計測のゆらぎと同じくらいなので、どれも採用していない。
  PGO は計測していない。<!-- TODO(verify): PGO（clang の -fprofile-instr-generate / -fprofile-instr-use）と、専用マシンでの再計測。 -->

### モデルの読み込みとメモリ

0.2.0 からは、初回に `.bin.xz` を展開した `.bin` をキャッシュに置き、以後は `mmap` でコピーせずに読みます（読み込むたびに SHA256 を確認。
`PYMECARI_MMAP=0` で以前の方式）。使い方は [API.md](API.md#model-loading) と [MODELS.md](MODELS.md#cache)。

計測は `benchmarks/bench_init_memory.py`。環境: WSL2（Linux 6.18.58.1-microsoft-standard-WSL2、Ubuntu 24.04、glibc 2.39）、x86_64、
AMD Ryzen 9 5900X（12 コア / 24 スレッド）、Python 3.12.3（CPython）、perf/mmap-init ブランチを `scripts/build_native.py`（clang、opt）でビルドしたライブラリ、
ページキャッシュは温まった状態。

- 初期化: 新しいプロセスで `Analyzer(model)` を 7 回実行し、2 回目以降の中央値。xz → mmap → xz → mmap の順に 2 巡し、各巡の値を「/」で区切る。
- メモリ: K 個のプロセスがそれぞれ `Analyzer` を作って 3 文を解析し、全員がそろった時点の値。**PSS の合計が、K 個のプロセスが実際に使っている物理メモリ。**

**初期化時間**（`Analyzer(model)`、ms、中央値）:

| モデル | xz | mmap | 変化 |
|---|---:|---:|---:|
| `readings` | 542 / 552 | 52 / 54 | 約 −90% |
| `readings_pitch` | 837 / 919 | 70 / 77 | 約 −91% |
| `prons` | 526 / 526 | 47 / 54 | 約 −90% |
| `prons_pitch` | 813 / 835 | 66 / 71 | 約 −92% |

- mmap の初期化時間の大半は `.bin` の SHA256 の確認（29 MB で約 60 ms）。
- 初回（`.bin` を作る回、ページキャッシュを捨てて 3 回）: `prons_pitch` 1079 / 1101 / 1094 ms、`prons` 745 / 782 / 780 ms。
- 最初の `analyze()` の時間（1〜2 ms）は、xz と mmap で差がなかった。

**メモリ**（`prons_pitch`、MiB）:

| プロセス数 | xz: PSS 合計 | mmap: PSS 合計 | 変化 | xz: RSS / プロセス | mmap: RSS / プロセス |
|---:|---:|---:|---:|---:|---:|
| 1 | 69.5 | 56.7 | −18% | 74.9 | 62.1 |
| 2 | 129.6 | 75.9 | −41% | 74.6 | 61.7 |
| 4 | 248.7 | 113.0 | −55% | 74.8 | 61.7 |
| 8 | 485.6 | 185.8 | −62% | 74.8 | 62.0 |
| 16 | 956.6 | 329.8 | −66% | 74.8 | 62.0 |

- 単一プロセスのピーク RSS（`ru_maxrss` の中央値）: xz 125.5 MiB → mmap 61.9 MiB（**−51%**）。xz では読み込み中に展開用のバッファとコピー先が同時に存在する。
- プロセスあたりの PSS は、mmap では 2 プロセスで 38.0 MiB、16 プロセスで 20.6 MiB。減らない部分は Python インタプリタとプロセスごとのヒープ。
- RSS は共有ページも数えるので、複数プロセスの比較には PSS を使う。

その他のモデル（PSS 合計、MiB）:

| モデル | 1 プロセス xz | 1 プロセス mmap | 8 プロセス xz | 8 プロセス mmap |
|---|---:|---:|---:|---:|
| `readings` | 58.0 | 45.0 | 392.4 | 173.1 |
| `readings_pitch` | 69.5 | 56.8 | 485.3 | 186.4 |
| `prons` | 57.3 | 44.4 | 392.3 | 172.6 |

**Windows**（Windows 11 Education（10.0.22631）、同じ PC、Python 3.12.13、PR #20 の CI で作った `win_amd64` の wheel（`0.0.1.dev80`、
[Build wheels run 49866929268](https://github.com/ayutaz/pymecari/actions/runs/49866929268)）の DLL、`prons_pitch`）。
Windows には PSS がないので、プロセスごとの専有メモリ（USS、psutil の `memory_full_info().uss`）の合計で比べる:

| 項目 | xz | mmap |
|---|---:|---:|
| 初期化（中央値、2 巡） | 910 / 1,410 ms | 224 / 192 ms |
| 単一プロセスのピーク working set | 109.5 MiB | 61.3 MiB（−44%） |
| USS 合計: 1 プロセス | 47.7 MiB | 19.6 MiB |
| USS 合計: 4 プロセス | 190.8 MiB | 79.0 MiB（−59%） |
| USS 合計: 8 プロセス | 381.5 MiB | 157.2 MiB（−59%） |

- 初回の `.bin` の作成（`ensure_model_bin`）は 1.03 s。
- xz の初期化時間は 2 巡の間で大きく揺れた（910 / 1,410 ms）。同じ PC で別の作業が動いていた可能性がある。

<!-- TODO(verify): macOS での初期化時間とメモリ。 -->

### 大量データ

`local-wsl`、`prons_pitch`、合成コーパス（`benchmarks/gen_corpus.py`）を `pymecari preprocess` で処理。

| 入力 | 実行のしかた | 時間 | 件数/秒 | 最大 RSS | エラー |
|---|---|---:|---:|---:|---:|
| 100 万文 | 1 プロセス、`--fields pron -t 24` | 366.5 s | 2,728 | 144 MiB | — |
| 1,000 万文 | 4 プロセス（`split -n l/4`）、各 `--fields pron,accent -t 6` | 3,866 s（約 64 分） | 2,587 | 各プロセス 98〜100 MiB | 0 件 |

- どちらも最大 RSS は入力の件数に比例せず、ほぼ一定だった（ストリーミング処理のため）。
- 1,000 万文の実行中は、同じ WSL で別の Python も動いていたので、件数/秒はその影響を受けている。
- 条件と内訳（RSS の推移、複数プロセスの分け方）は [DATASET_PREPROCESSING.md](DATASET_PREPROCESSING.md) の §3 と §4.0。他の CPU・OS では未計測。

### 品質の確認

**サニタイザ**（`local-wsl`）: 上流の `.bazelrc` にある `--config=asan` / `--config=ubsan` / `--config=tsan` で、
`//pymecari_native/tests:capi_test` を 4 モデル（`MECARI_TEST_MODEL_DIR`）で実行した。

| 構成 | 結果 | 時間 |
|---|---|---:|
| ASan（Linux の既定で LeakSanitizer も有効） | 26 件すべて通過 | 186 s |
| UBSan（`halt_on_error=1`） | 26 件すべて通過 | 109 s |
| TSan | 26 件すべて通過。ThreadSanitizer の警告 0 件 | 672 s |

対象には、バッチ API（1 / 3 / 16 スレッド、不正な UTF-8 の文、取り消し）と `MECARI_CREATE_NO_COPY`（4 モデル）を含む。
`patches/0006` 入りでは、37 件が TSan（警告 0）と ASan（エラー 0）で通った。

**連続稼働**（約 2 時間）: `benchmarks/soak.py`（`prons_pitch`、8 スレッド）で、1,000 万文の合成コーパスを 20 万文ずつ `analyze_iter` に流した。
1 ラウンドごとに `Analyzer` を作り直し、固定の 2,000 文の出力のハッシュが最初と一致するかを確かめている。
8,069 秒（約 2 時間 14 分）で、実行環境（開発用エージェント）が Windows 側のメモリ不足でジョブを終了した（pymecari のエラーではない）。

| 項目 | 結果 |
|---|---|
| 処理した文 | 13,833,792 |
| 解析エラー | 0 |
| ラウンド（`Analyzer` の作り直し） | 69 |
| 固定 2,000 文の出力ハッシュ | 69 / 69 一致 |
| RSS | 開始直後 28.7 MiB、30 分以降は 139.4〜141.3 MiB の範囲で横ばい |

- 同じ時間帯に別のビルドやテストも動かしていたので、処理速度は記録しない。約 2 時間ではメモリの増加傾向は見られなかった。これより長い稼働は確認していない。
- 24 時間の連続稼働試験は、メンテナが不要と判断したため行わない（2026-12-17）。

## 結果を読むときの注意

- **学習データとの重複**: 公式 Mecari の学習データは公開されていない。JSUT basic5000 の文は Wikipedia と田中コーパスから取られており、Mecari の学習データと同じ文、または JSUT のラベルそのものを含んでいる可能性を否定できない。JSUT での pymecari の値は、未知の文に対する性能より高く出ている可能性がある。自作の hard_readings で pymecari が OpenJTalk 系を下回っているのは、その裏付けになりうる（ただし文数が少なく、難読語に偏っている）。
- **JSUT の参照も OpenJTalk 由来の書式**: jsut-label の README は「音韻・韻律情報は人手で付けた」と書いている。ただし書式は OpenJTalk のフルコンテキストラベルに合わせてあり、平板と句末核を区別していない（参照 5,000 文に句末核は 0 件）。そのため JSUT では「句末核を平板と同一視」の列が公平な比較になる。「区別」の列では、句末核を出す pymecari の適合率だけが下がる。
- **OpenJTalk 側も平板と句末核を区別できない**: フルコンテキストラベルでは平板の句が F:f2 = 句のモーラ数（句末核と同じ値）になる。そこで F:f2 = F:f1 の句は平板（0）として扱った。OpenJTalk 系の 2 条件の値が同じなのはこのため。
- **参照の誤り**: JSUT の参照には `サンンジュー`（BASIC5000_0376）のような誤記がわずかにある。また e2e_symbol 側のモーラ列は 100 文（2 %）で kana_level2 と一致しない（実際の発話 kana_level3 に合わせたものとみられる）。アクセントの評価ではモーラの整列でこの差を吸収している。
- **長音の書き方**: JSUT の参照には「ムズカシイ」と「マズシー」、「ムコウ」と「ムコー」が混在する。strict の文完全一致はこの表記揺れでも下がる。表記揺れを除いた値は loose の列を見る。
- **hard_readings のアクセント正解は 9 文だけ**（箸・橋・端などの対）。アクセントの比較には使えない。読みの比較が主目的。
- **速度の比較範囲**: (b) の pymecari は結果を Python の dataclass に変換する時間まで含む。pyopenjtalk はラベル文字列のリストを返すところまで。どちらも、利用者がそのまま使える形にするまでの時間。
- **CI の値のぶれ**: GitHub-hosted runner は共有の仮想マシンで、同じラベルでも実行ごとに CPU やほかの負荷が変わりうる。この文書の CI の値は 1 回の実行の値で、繰り返して測ったばらつきは出していない。速度は「どちらが何倍くらい速いか」の目安として使い、小さな差（1.2 倍程度）で優劣を判断しない。
  <!-- TODO(verify): 同じ runner で複数回実行し、ばらつきの幅を載せる。 -->
  実際に、前回の run（[49481571197](https://github.com/ayutaz/pymecari/actions/runs/49481571197)、2026-12-15、commit `879bfaf`）と今回の run では、同じラベルでも CPU が違った。
  Linux は AMD EPYC 7763 から Intel(R) Xeon(R) 6975P-C に、Windows は AMD64 Family 26 Model 2 から Family 25 Model 17 に変わった（macOS はどちらも Apple M1 (Virtual)）。
  そのため、run どうしの速度の差を、コードの変更によるものとは言えない。
- **Windows x64 の pymecari が前回より遅いのは、`patches/0005` のせいではない。** 単文 p50 は前回から今回で (a) 0.272 → 0.496 ms、(b) 0.516 → 1.381 ms と遅くなった
  （pyopenjtalk は (a) 0.026 → 0.041 ms、(b) 0.100 → 0.136 ms）。これを切り分けるため、同じ Windows VM の上で、0005 を外したライブラリ（A）と入れたライブラリ（B）を交互に測った
  （[run 49804895986](https://github.com/ayutaz/pymecari/actions/runs/49804895986)、2026-12-16、`windows-2025`、Windows Server 2025（10.0.26100）、CPython 3.12.10）。
  - 方法: commit `e0b0e55`（develop）から、B は wheel と同じ手順で、A は `patches/0005` だけを外してビルドした（どちらも `--config opt`）。
    `PYMECARI_NATIVE_LIB` で読み込むライブラリを切り替え、`compare_openjtalk.py --backends pymecari`（コーパス 318 文、条件は CI のベンチマークと同じ）を A B / B A / A B / B A の順に 4 回ずつ実行した。
    値は 12 プロセス（4 回 × 3 プロセス）の p50 の中央値。2 つのジョブを同時に起動し、別々の VM に割り当てられた。
  - A が 0005 前のビルドを再現していることは、出力で確かめた。JSUT の `BASIC5000_2258` を `prons` で読ませると、A は前回の Windows と同じく「212」と「836」のあいだに「ノ」が無い読み（`にーいちにはち…`）、
    B は Linux / macOS と同じ読み（`にーいちにのはち…`）を返した。2 つの VM でビルドした A どうし、B どうしの DLL は SHA256 が一致した。
  - 測定用の workflow は一時ブランチに置き、測定後にブランチを消した。生データは run の成果物 `win-ab-rep1` / `win-ab-rep2`（7 日で消える）。

  | VM の CPU（記録値、論理 CPU 数） | (a) `prons` A（0005 なし） | (a) B（0005 あり） | (b) `prons_pitch` A | (b) B |
  |---|---|---|---|---|
  | AMD EPYC 9V74 80-Core Processor（AMD64 Family 25 Model 17、4） | 0.507 | 0.516 | 1.145 | 1.169 |
  | Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz（Intel64 Family 6 Model 106、4） | 0.549 | 0.556 | 1.292 | 1.300 |

  - 同じ VM での A と B の差（中央値どうし）は 0.6〜2.1 % で、ばらつきより小さい。12 プロセスの p50 の最小〜最大の幅は、各セルで中央値の 10〜33 %。
    回ごとに比べると B/A は 0.91〜1.24 で、B が速い回も遅い回もあった。
  - 0005 を外した A でも、Family 25 の VM では (a) 0.507 ms、(b) 1.145 ms で、前回の run（Family 26 Model 2 の VM、0.272 / 0.516 ms）より大きく遅い。
    前回から今回への遅くなり方は、0005 ではなく、割り当てられた VM の違いで説明できる。
  - A のコードは前回の commit `879bfaf` そのものではない。`879bfaf` から `e0b0e55` までの変更のうち、Windows のライブラリのビルドに効くのは `patches/0005` だけ
    （ほかは Linux のリンカ引数、Android 用の `patches/0004`、`build_native.py` の版番号の決め方）。Python 側の変更はアクセント句の組み立て（`_convert.py`）の条件分岐だけ。
  <!-- TODO(verify): Family 26 Model 2 の VM は割り当てられなかったので、VM の違いのうち CPU が原因か（runner image の版やほかの負荷も違う）は確かめていない。 -->

## 測定条件

この文書には、測った場所が違う 2 組の実測値があります。

1. **CI（GitHub Actions の GitHub-hosted runner）**: [Benchmark run 49734974940](https://github.com/ayutaz/pymecari/actions/runs/49734974940)。
   2026-12-16 06:27〜07:22 UTC、commit `353bfc5`（PR #9 のマージで `main` に push）。同じ run がビルドした wheel（`0.0.1.dev58`）を入れて測った。
   Linux x86_64 / macOS arm64 / Windows x64 の 3 環境。
2. **ローカル（開発機の macOS arm64、Apple M4 Max）**: 2026-12-15。`src/` から測った（`0.0.1.dev3`）。

どちらも 1 回だけ実行した値です。共有 runner は物理マシンを他のジョブと分け合っていて、割り当てられる CPU も実行ごとに変わりうるので、速度の値はぶれます。
傾向を見るための値で、絶対値は保証しません。runner ごとに CPU も OS も違うので、環境どうし（例: Linux と Windows）の速度の差を、OS の差とハードウェアの差に切り分けることはできません。

### 共通の条件

- コーパス: 318 文（7722 文字）、ウォームアップ 318 文（コーパス 1 周）、繰り返し 3、quick=False。
- pymecari の性能: 各モデルは別プロセスで計測（Peak RSS はバッチ計測後の値）。
- OpenJTalk 系との比較: 各実装・各タスクを別プロセスで計測し、プロセス 3 回のうち p50 が中央の回を採用。
- 初期化 = import + 辞書/モデル読み込み（pyopenjtalk は辞書のダウンロードを計測前に済ませる。pymecari はキャッシュ済み .bin.xz の展開を含む）。
- 測り方の詳細は「何を測っているか」。

### CI（GitHub Actions、2026-12-16）

- 実行: <https://github.com/ayutaz/pymecari/actions/runs/49734974940>（ワークフロー `benchmark.yml`、commit `353bfc52c22f167fed10a0243a37a6044af6f5c9`）
- 前回の実行: <https://github.com/ayutaz/pymecari/actions/runs/49481571197>（2026-12-15、commit `879bfaf`、wheel `0.0.1.dev29`、`patches/0005` を入れる前）。
  この文書の CI の値はすべて今回の実行のもので、前回の値は「結果を読むときの注意」と「精度評価」の注記で比べるときだけ使う。
- 測ったもの: 同じ run の `Build wheels` ジョブがビルドした wheel を、runner の Python に `pip install` したもの（`src/` は使わない）。
  モデルは models-20261212。SHA256 を確かめて先に取得し、計測中はダウンロードしない。
- コマンド: `python benchmarks/run_all.py --out benchmarks/results`（`--quick` なし。コーパス 318 文 / 7,722 文字、ウォームアップはコーパス 1 周、繰り返し 3、初期化は 5 回の中央値）
- 比較対象（3 環境とも同じ版）: pyopenjtalk 0.4.1、pyopenjtalk-plus 0.4.1.post10（onnxruntime 1.32.0）、numpy 2.5.5。どちらも同じ Python の専用 venv に入れる。
- 生データ: run の成果物 `benchmark-linux-x86_64` / `benchmark-macos-arm64` / `benchmark-windows-x64`（`*.json` に全数値と環境情報がある。成果物は保存期間を過ぎると消える）。

| 項目 | Linux x86_64 | macOS arm64 | Windows x64 |
|---|---|---|---|
| runner のラベル | `ubuntu-24.04` | `macos-15` | `windows-2025` |
| OS（記録値） | Linux 7.0.0-1018-aws（Ubuntu 24.04、glibc 2.39） | macOS 15.8.3（Darwin 24.6.0、仮想マシン） | Windows Server 2025（10.0.26100） |
| CPU（記録値） | Intel(R) Xeon(R) 6975P-C | Apple M1 (Virtual) | AMD64 Family 25 Model 17 Stepping 1, AuthenticAMD |
| 論理 CPU 数 | 4 | 3 | 4 |
| メモリ | 15.3 GiB | 7.0 GiB | 記録なし |
| 計測側 Python | CPython 3.12.16（GIL あり） | CPython 3.12.10（GIL あり） | CPython 3.12.10（GIL あり） |
| wheel | `pymecari-0.0.1.dev58-py3-none-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl`（2.3 MiB） | `pymecari-0.0.1.dev58-py3-none-macosx_11_0_arm64.whl`（2.0 MiB） | `pymecari-0.0.1.dev58-py3-none-win_amd64.whl`（2.2 MiB） |
| Peak RSS の取り方 | `getrusage` の `ru_maxrss`（KiB） | `getrusage` の `ru_maxrss`（バイト） | psutil の `peak_wset` |

### ローカル（開発機の macOS arm64、Apple M4 Max、2026-12-15）

CI とは別に、開発機で `src/` から測った値です（wheel ではない）。精度評価の表の値は CI と同じでした（同じスクリプト、同じモデル models-20261212、同じ jsut-label の固定コミット）。

| 項目 | 値 |
|---|---|
| マシン | Apple M4 Max（論理 16 コア）、メモリ 64 GiB、macOS（Darwin 25.2.0）arm64 |
| 計測側 Python | 3.12.12（pymecari・pyopenjtalk・pyopenjtalk-plus とも同じ版。オーケストレータは 3.14.5） |
| pymecari | 0.0.1.dev3（`src/` から、`PYTHONPATH=src`）、ネイティブライブラリ `src/pymecari/_lib/libmecari_capi.dylib`、モデル models-20261212 |
| 比較対象 | pyopenjtalk 0.4.1、pyopenjtalk-plus 0.4.1.post10（onnxruntime 1.32.0） |
| CI か | いいえ（開発機。他のプロセスも動いている状態） |
| コマンド | `PYMECARI_CACHE_DIR=$PWD/.cache PYTHONPATH=src python3 benchmarks/run_all.py --python <uv の 3.12> --out benchmarks/results` |
| Peak RSS の取り方 | `getrusage` の `ru_maxrss`（バイト） |

1 回の実行の値です。同じマシンで 2 回走らせた比較（計測側 Python 3.14 と 3.12）では、単文の p50 は 10 % 程度、`analyze_batch` の 8 スレッドの値は最大 40 % 近くぶれました。スレッド数の多いバッチの値は特に目安として見てください。

<!-- RESULTS:BEGIN -->
## 詳細: CI での実測値

### Linux x86_64（`ubuntu-24.04`）

#### 初期化と単文推論

| モデル | ファイル MiB | 展開後 MiB | 初期化 ms（中央値） | 平均 ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（初期化前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|---|---|
| readings | 14.3 | 16.5 | 556 | 0.581 | 0.307 | 2.000 | 3.848 | 1721 | 17.3 → 66.3 | 112.1 |
| readings_pitch | 24.7 | 28.1 | 877 | 1.404 | 0.804 | 4.388 | 8.059 | 712 | 17.2 → 77.7 | 130.1 |
| prons | 14.3 | 16.5 | 558 | 0.593 | 0.321 | 2.005 | 3.878 | 1687 | 17.2 → 66.1 | 112.0 |
| prons_pitch | 24.7 | 28.0 | 872 | 1.389 | 0.797 | 4.346 | 8.109 | 720 | 17.4 → 77.8 | 130.1 |

#### 文長別（単文、p50 / p95 ms）

| モデル | 1-20 文字 | 21-60 文字 | 61-150 文字 | 151-400 文字 |
|---|---|---|---|---|
| readings | 0.227 / 0.487 (n=684) | 0.843 / 1.196 (n=183) | 1.925 / 3.810 (n=75) | 4.121 / 4.863 (n=12) |
| readings_pitch | 0.608 / 1.199 (n=684) | 2.078 / 2.970 (n=183) | 4.357 / 7.873 (n=75) | 8.907 / 11.087 (n=12) |
| prons | 0.230 / 0.490 (n=684) | 0.858 / 1.303 (n=183) | 1.947 / 3.786 (n=75) | 4.215 / 5.027 (n=12) |
| prons_pitch | 0.599 / 1.199 (n=684) | 2.041 / 2.925 (n=183) | 4.320 / 7.962 (n=75) | 8.761 / 11.017 (n=12) |

#### analyze_batch スループット（文/秒、中央値）

| モデル | threads=1 | threads=2 | threads=4 | threads=8 |
|---|---|---|---|---|
| readings | 1640 | 2998 | 3652 | 3389 |
| readings_pitch | 689 | 1348 | 2078 | 1868 |
| prons | 1643 | 2815 | 3521 | 3360 |
| prons_pitch | 697 | 1381 | 2132 | 1872 |

#### OpenJTalk 系との比較 (a) テキスト → カタカナ発音: `pyopenjtalk.g2p(kana=True)` / pymecari `prons`

| 実装 | 初期化 ms | 初回呼び出し ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|
| pymecari | 556 | 0.6 | 0.315 | 1.971 | 3.834 | 1704 | 17.2 → 66.2 | 112.0 |
| pyopenjtalk | 58 | 0.1 | 0.039 | 0.196 | 0.386 | 15798 | 17.3 → 45.1 | 93.8 |
| pyopenjtalk-plus | 163 | 0.3 | 0.277 | 1.526 | 3.390 | 2057 | 17.4 → 115.1 | 372.3 |

#### OpenJTalk 系との比較 (b) テキスト → アクセント付き情報: `pyopenjtalk.extract_fullcontext` / pymecari `prons_pitch` の `analyze`

| 実装 | 初期化 ms | 初回呼び出し ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|
| pymecari | 874 | 1.2 | 0.767 | 4.322 | 8.007 | 749 | 17.3 → 77.7 | 130.0 |
| pyopenjtalk | 58 | 0.2 | 0.093 | 0.621 | 1.340 | 5389 | 17.4 → 45.2 | 94.4 |
| pyopenjtalk-plus | 163 | 0.4 | 0.360 | 1.980 | 4.393 | 1572 | 17.3 → 115.0 | 372.9 |

### macOS arm64（`macos-15`）

#### 初期化と単文推論

| モデル | ファイル MiB | 展開後 MiB | 初期化 ms（中央値） | 平均 ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（初期化前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|---|---|
| readings | 14.3 | 16.5 | 779 | 1.391 | 0.588 | 5.374 | 10.704 | 719 | 18.0 → 132.7 | 143.2 |
| readings_pitch | 24.7 | 28.1 | 1087 | 3.005 | 1.736 | 9.916 | 19.042 | 333 | 17.8 → 176.4 | 188.2 |
| prons | 14.3 | 16.5 | 702 | 1.222 | 0.668 | 4.707 | 8.321 | 818 | 18.3 → 132.6 | 142.6 |
| prons_pitch | 24.7 | 28.0 | 959 | 2.689 | 1.627 | 8.884 | 16.708 | 372 | 18.4 → 177.5 | 189.7 |

#### 文長別（単文、p50 / p95 ms）

| モデル | 1-20 文字 | 21-60 文字 | 61-150 文字 | 151-400 文字 |
|---|---|---|---|---|
| readings | 0.357 / 1.744 (n=684) | 1.627 / 4.130 (n=183) | 4.808 / 10.508 (n=75) | 10.903 / 17.629 (n=12) |
| readings_pitch | 1.287 / 3.275 (n=684) | 3.592 / 7.310 (n=183) | 9.360 / 19.568 (n=75) | 16.998 / 24.654 (n=12) |
| prons | 0.466 / 1.388 (n=684) | 1.511 / 3.284 (n=183) | 4.194 / 8.341 (n=75) | 7.022 / 10.531 (n=12) |
| prons_pitch | 1.129 / 2.852 (n=684) | 3.640 / 6.675 (n=183) | 8.665 / 16.238 (n=75) | 16.904 / 20.988 (n=12) |

#### analyze_batch スループット（文/秒、中央値）

| モデル | threads=1 | threads=2 | threads=4 | threads=8 |
|---|---|---|---|---|
| readings | 698 | 1684 | 2352 | 2009 |
| readings_pitch | 352 | 796 | 1146 | 1404 |
| prons | 878 | 1683 | 2443 | 2609 |
| prons_pitch | 357 | 701 | 1250 | 1364 |

#### OpenJTalk 系との比較 (a) テキスト → カタカナ発音: `pyopenjtalk.g2p(kana=True)` / pymecari `prons`

| 実装 | 初期化 ms | 初回呼び出し ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|
| pymecari | 742 | 0.8 | 0.569 | 3.536 | 9.309 | 912 | 18.0 → 133.6 | 136.6 |
| pyopenjtalk | 112 | 0.1 | 0.061 | 0.394 | 0.870 | 8436 | 17.5 → 35.2 | 60.7 |
| pyopenjtalk-plus | 176 | 0.2 | 0.304 | 1.639 | 3.508 | 1836 | 18.2 → 80.6 | 205.9 |

#### OpenJTalk 系との比較 (b) テキスト → アクセント付き情報: `pyopenjtalk.extract_fullcontext` / pymecari `prons_pitch` の `analyze`

| 実装 | 初期化 ms | 初回呼び出し ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|
| pymecari | 1037 | 1.4 | 1.582 | 9.080 | 17.880 | 360 | 18.0 → 176.4 | 180.1 |
| pyopenjtalk | 110 | 0.1 | 0.147 | 1.013 | 2.158 | 3479 | 17.9 → 35.8 | 61.7 |
| pyopenjtalk-plus | 246 | 0.3 | 0.514 | 3.703 | 6.137 | 1018 | 17.4 → 79.6 | 205.9 |

### Windows x64（`windows-2025`）

#### 初期化と単文推論

| モデル | ファイル MiB | 展開後 MiB | 初期化 ms（中央値） | 平均 ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（初期化前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|---|---|
| readings | 14.3 | 16.5 | 564 | 0.844 | 0.473 | 2.836 | 5.490 | 1185 | 20.6 → 51.2 | 84.9 |
| readings_pitch | 24.7 | 28.1 | 875 | 1.826 | 1.030 | 6.320 | 12.020 | 548 | 20.6 → 63.0 | 114.1 |
| prons | 14.3 | 16.5 | 566 | 0.940 | 0.536 | 3.363 | 5.880 | 1064 | 20.6 → 51.3 | 85.3 |
| prons_pitch | 24.7 | 28.0 | 875 | 2.265 | 1.258 | 7.547 | 14.618 | 441 | 20.7 → 63.1 | 114.5 |

#### 文長別（単文、p50 / p95 ms）

| モデル | 1-20 文字 | 21-60 文字 | 61-150 文字 | 151-400 文字 |
|---|---|---|---|---|
| readings | 0.340 / 0.734 (n=684) | 1.220 / 1.850 (n=183) | 2.772 / 5.279 (n=75) | 5.671 / 7.603 (n=12) |
| readings_pitch | 0.773 / 1.617 (n=684) | 2.384 / 3.714 (n=183) | 6.256 / 11.368 (n=75) | 12.797 / 15.538 (n=12) |
| prons | 0.394 / 0.817 (n=684) | 1.314 / 1.859 (n=183) | 3.265 / 5.785 (n=75) | 6.055 / 7.205 (n=12) |
| prons_pitch | 0.948 / 2.137 (n=684) | 3.092 / 4.487 (n=183) | 7.337 / 13.708 (n=75) | 15.744 / 19.442 (n=12) |

#### analyze_batch スループット（文/秒、中央値）

| モデル | threads=1 | threads=2 | threads=4 | threads=8 |
|---|---|---|---|---|
| readings | 917 | 1631 | 2345 | 3041 |
| readings_pitch | 493 | 959 | 1741 | 1640 |
| prons | 1126 | 2025 | 2904 | 2805 |
| prons_pitch | 495 | 844 | 1508 | 1625 |

#### OpenJTalk 系との比較 (a) テキスト → カタカナ発音: `pyopenjtalk.g2p(kana=True)` / pymecari `prons`

| 実装 | 初期化 ms | 初回呼び出し ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|
| pymecari | 573 | 0.9 | 0.496 | 2.771 | 5.941 | 1141 | 20.6 → 51.2 | 84.9 |
| pyopenjtalk | 95 | 0.2 | 0.041 | 0.218 | 0.419 | 14332 | 20.6 → 36.1 | 48.0 |
| pyopenjtalk-plus | 281 | 0.4 | 0.383 | 2.262 | 5.254 | 1454 | 20.7 → 80.8 | 179.1 |

#### OpenJTalk 系との比較 (b) テキスト → アクセント付き情報: `pyopenjtalk.extract_fullcontext` / pymecari `prons_pitch` の `analyze`

| 実装 | 初期化 ms | 初回呼び出し ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|
| pymecari | 886 | 1.6 | 1.381 | 7.626 | 14.663 | 415 | 20.6 → 62.9 | 113.8 |
| pyopenjtalk | 94 | 0.2 | 0.136 | 0.786 | 1.683 | 3996 | 20.5 → 36.0 | 48.0 |
| pyopenjtalk-plus | 285 | 0.5 | 0.485 | 2.692 | 5.875 | 1162 | 20.7 → 81.3 | 179.6 |

## 詳細: ローカルでの実測値（Apple M4 Max）

### 初期化と単文推論

| モデル | ファイル MiB | 展開後 MiB | 初期化 ms（中央値） | 平均 ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（初期化前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|---|---|
| readings | 14.3 | 16.5 | 390 | 0.423 | 0.231 | 1.479 | 2.828 | 2366 | 20.8 → 130.6 | 144.8 |
| readings_pitch | 24.7 | 28.1 | 647 | 0.972 | 0.511 | 3.335 | 6.349 | 1029 | 21.1 → 176.4 | 193.3 |
| prons | 14.3 | 16.5 | 394 | 0.391 | 0.206 | 1.363 | 2.635 | 2560 | 21.4 → 131.7 | 145.9 |
| prons_pitch | 24.7 | 28.0 | 622 | 0.871 | 0.473 | 3.022 | 5.747 | 1148 | 21.2 → 177.6 | 192.6 |

### 文長別（単文、p50 / p95 ms）

| モデル | 1-20 文字 | 21-60 文字 | 61-150 文字 | 151-400 文字 |
|---|---|---|---|---|
| readings | 0.168 / 0.342 (n=684) | 0.585 / 0.891 (n=183) | 1.459 / 2.745 (n=75) | 2.939 / 3.634 (n=12) |
| readings_pitch | 0.377 / 0.833 (n=684) | 1.392 / 2.329 (n=183) | 3.265 / 6.194 (n=75) | 6.474 / 8.320 (n=12) |
| prons | 0.149 / 0.322 (n=684) | 0.561 / 0.874 (n=183) | 1.346 / 2.544 (n=75) | 2.824 / 3.440 (n=12) |
| prons_pitch | 0.351 / 0.709 (n=684) | 1.193 / 1.876 (n=183) | 2.973 / 5.620 (n=75) | 6.084 / 7.586 (n=12) |

### analyze_batch スループット（文/秒、中央値）

| モデル | threads=1 | threads=2 | threads=4 | threads=8 |
|---|---|---|---|---|
| readings | 2448 | 4439 | 7811 | 10097 |
| readings_pitch | 1084 | 2253 | 3562 | 6708 |
| prons | 2437 | 4684 | 8154 | 10138 |
| prons_pitch | 1233 | 2144 | 4438 | 7360 |

### OpenJTalk 系との比較 (a) テキスト → カタカナ発音: `pyopenjtalk.g2p(kana=True)` / pymecari `prons`

| 実装 | 初期化 ms | 初回呼び出し ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|
| pymecari | 401 | 0.6 | 0.233 | 1.459 | 3.108 | 2322 | 20.9 → 131.2 | 136.0 |
| pyopenjtalk | 34 | 0.1 | 0.019 | 0.100 | 0.198 | 31372 | 22.2 → 38.0 | 63.4 |
| pyopenjtalk-plus | 95 | 0.2 | 0.155 | 0.867 | 1.960 | 3665 | 21.9 → 88.0 | 214.9 |

### OpenJTalk 系との比較 (b) テキスト → アクセント付き情報: `pyopenjtalk.extract_fullcontext` / pymecari `prons_pitch` の `analyze`

| 実装 | 初期化 ms | 初回呼び出し ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|
| pymecari | 620 | 1.0 | 0.446 | 2.767 | 5.190 | 1164 | 21.0 → 175.8 | 181.1 |
| pyopenjtalk | 31 | 0.1 | 0.064 | 0.396 | 0.884 | 8102 | 22.1 → 37.9 | 64.1 |
| pyopenjtalk-plus | 88 | 0.2 | 0.195 | 1.116 | 2.486 | 2837 | 21.9 → 87.7 | 215.0 |

## モデルのリリース間の比較（models-20261212 → models-20261217）

pymecari 0.2.1 はモデルを `models-20261217` に上げた（上流のコミットも `00416d6` に上げた）。
出力の変化が、モデルによるものか pymecari のコードによるものかを分けるため、
コード（PyPI の 0.2.0 と 0.2.1 の wheel）とモデル（2 つのリリース、`model_path` で指定）の 4 通りを、
正解のあるデータで比べた（`benchmarks/compare_models.py`）。

- 環境: WSL2 Ubuntu 24.04、AMD Ryzen 9 5900X、計測側 Python 3.12.3、2026-12-19。
- データ: hard_readings（自作 165 文、カテゴリつき）、JSUT basic5000（5,000 文。Mecari の学習データと重なっている可能性がある）、
  テスト文 391 文（`tests/data/test_sentences.tsv`。正解が無いので、出力が変わった文の数だけを数える）。
- 指標: 読みの文完全一致（strict）、モーラ誤り率（MER）、音素誤り率（PER。両側を `kana_to_phonemes` で音素にした編集距離）、
  アクセント句境界 F1、アクセント核 F1（句末核と平板を区別）、アクセント句単位の一致率（句の範囲と型が一致）。
  hard_readings のアクセントの正解は一部の文にしかない。

**コードの影響: なし。** 同じモデルなら、0.2.0 と 0.2.1 の出力（発音とアクセント句）は 3 つのデータのすべての文で一致した。
0.2.1 で変わった出力は、すべてモデルの更新によるもの。

`prons_pitch`（発音＋アクセント）:

| データ | モデル | 文完全一致 % | MER % | PER % | 句境界 F1 % | 核 F1 % | 句単位一致 % |
|---|---|---:|---:|---:|---:|---:|---:|
| hard_readings | 20261212 | 87.27 | 2.47 | 2.03 | 100.00 | 96.55 | 94.44 |
| hard_readings | 20261217 | 89.70 | 1.79 | 1.39 | 100.00 | 96.55 | 94.44 |
| JSUT basic5000 | 20261212 | 90.98 | 0.45 | 0.26 | 98.74 | 81.74 | 69.44 |
| JSUT basic5000 | 20261217 | 91.80 | 0.40 | 0.22 | 98.75 | 81.92 | 69.79 |

`prons`（発音のみ）:

| データ | モデル | 文完全一致 % | MER % | PER % |
|---|---|---:|---:|---:|
| hard_readings | 20261212 | 86.06 | 2.68 | 2.21 |
| hard_readings | 20261217 | 89.70 | 1.79 | 1.39 |
| JSUT basic5000 | 20261212 | 91.72 | 0.41 | 0.23 |
| JSUT basic5000 | 20261217 | 91.80 | 0.40 | 0.22 |

hard_readings のカテゴリ別（読みの文完全一致の件数、`prons_pitch`、旧 → 新）: 同形異音語 homograph 40 文中 26 → 29、
数詞 numeral 42 文中 39 → 41、難読漢字 kanji_rare 43 文中 41 → 40、連濁 15 文中 14 → 14、長音 11 文中 11 → 11、
アクセント対 9 文中 8 → 8、記号 5 文中 5 → 5。

出力が変わった文の内訳（旧モデル → 新モデル。改善: 旧が誤りで新が正解、悪化: その逆、誤りのまま: 両方とも誤り。
`prons_pitch` は読みとアクセント句の両方が正解と一致したときだけ正解とする）:

| データ・モデル | 変化した文 | 改善 | 悪化 | 誤りのまま |
|---|---:|---:|---:|---:|
| hard_readings、`prons_pitch` | 24 / 165 | 6 | 2 | 5 |
| hard_readings、`prons` | 10 / 165 | 7 | 1 | 2 |
| JSUT、`prons_pitch` | 1,032 / 5,000 | 58 | 48 | 926 |
| JSUT、`prons` | 37 / 5,000 | 12 | 8 | 17 |
| テスト文、`prons_pitch`（正解なし） | 98 / 391 | — | — | — |
| テスト文、`prons`（正解なし） | 28 / 391 | — | — | — |

hard_readings の `prons_pitch` には、上の 4 つに加えて、読みは同じでアクセントだけが変わり、そのアクセントに正解の無い文が 11 文ある（両方とも正解に数える）。
JSUT の `prons_pitch` で「誤りのまま」が多いのは、アクセント句の区切りと型まで完全に一致する文が少ないため（変化の多くはアクセントだけの変化）。
テスト文の数は `Analyzer.analyze()` の発音とアクセント句の比較で、CHANGELOG の 0.2.1 の数（`prons` 34 文、`prons_pitch` 100 文）は、
トークンの区切りの変化も含む golden 出力の比較なので、少し多い。

例（`prons` と `prons_pitch` の結果から）:

- 改善: 舞台の**上手**から → カミテ（旧: ジョーズ）、**生物**は早めに冷蔵庫へ → ナマモノ（旧: セーブツ）、**人気**のない夜道 → ヒトケ（旧: ニンキ）、
  書道の**大家** → タイカ（旧: オーヤ）、傘が**6本** → ロッポン（旧: ロッホン）
- 悪化: **目下**の課題 → モクカ（旧: モッカ、正解はモッカ）、何の**あいさつ**もない → ナニノ（旧: ナンノ）、**八ヶ条** → ハッカジョー（正解はハチカジョー）、
  鉛筆を**二本** → フタホン（`readings` / `prons`。`prons_pitch` は旧モデルでもフタホン。`tests/integration/test_inputs.py` で strict な xfail にしている）

まとめ: 新モデルはどの指標でも同等か改善で、悪化した文もある（hard_readings で 2 文、JSUT で 48 文）。
旧モデルの出力が必要なら、pymecari 0.2.0 を使うか、旧リリースのモデルファイルを `model_path`（CLI では `--model-path`）で指定する。
0.2.1 のコードと旧モデルの組み合わせは、0.2.0 と同じ出力になることを上の比較で確かめた。モデルのキャッシュはリリースごとのディレクトリ
（`<cache>/models/<release>/`）に分かれているので、2 つのリリースは共存できる。

再現:

```bash
python benchmarks/compare_models.py \
  --system 020_m1212=/venv020/bin/python,<cache>/models/models-20261212 \
  --system 021_m1217=/venv021/bin/python,<cache>/models/models-20261217 \
  --system 021_m1212=/venv021/bin/python,<cache>/models/models-20261212 \
  --pair 020_m1212,021_m1212 --pair 021_m1212,021_m1217 --out benchmarks/results/models
```

## 精度評価（全環境で同じ値）

3 環境（Linux x86_64 / macOS arm64 / Windows x64）で、下の表の値はすべて同じでした（[Benchmark run 49734974940](https://github.com/ayutaz/pymecari/actions/runs/49734974940)、commit `353bfc5`）。
予測ファイル（`predictions/*.jsonl`。hard_readings 165 文と JSUT 5,000 文、それぞれ 4 システム）も、3 環境で文ごとにすべて同じでした
（各行の JSON を読んで比べた。Windows のファイルは改行が CRLF なので、バイト単位では一致しない）。

`patches/0005` を入れる前の前回の run（[49481571197](https://github.com/ayutaz/pymecari/actions/runs/49481571197)、commit `879bfaf`）では、pymecari の予測が 1 文だけ違っていました。表の値は前回と今回で同じです。

- 前回、Windows x64 の `pymecari:prons` は、JSUT の `BASIC5000_2258`（入力 `２１２ー８３６ー１７２５に、指名電話をかけたいんだけど。`）で
  `ニーイチニハチサンロクノイチナナ…` を返しました。Linux x86_64 と macOS arm64 は `ニーイチニノハチサンロクノイチナナ…` でした。
  参照（`ニーイチニハチサンロクイチナナ…`）とはどちらも一致しないので、表の値は変わりませんでした。
  今回は Windows x64 も `ニーイチニノハチサンロクノイチナナ…` を返し、3 環境で同じになりました。
- 原因: 上流の依存ライブラリ subako_nlp の `EntryDecoder` が関数引数の評価順（仕様では未規定）に依存しており、
  clang-cl（右から左に評価）でビルドした Windows 版だけ、1 語に複数ある辞書エントリの 2 番目以降をずれた位置から読んでいた。
  表に出たのは 1 文だが、生の発音（`sil-s` などを含む）で比べると JSUT と tests/data の 5,359 文中 6〜7 文、数字とダッシュを
  組み合わせた 760 文では 515〜569 文が違っていた。`patches/0005-subako-nlp-entry-decoder-eval-order.patch` で直し、
  修正後は Windows x64・Linux x86_64・macOS arm64 で 5,359 文 × 3 モデルの出力が一致した（[probe の実行 49516968925](https://github.com/ayutaz/pymecari/actions/runs/49516968925)）。
  Linux / macOS の出力は修正で変わらない。

データセットと利用条件は下の「データセットと利用条件」を参照してください。
JSUT basic5000 のラベル（sarulab-speech/jsut-label、CC-BY-SA 4.0 ほか）は実行時にダウンロードし、このリポジトリには含めません。
hard_readings はこのリポジトリで作った 165 文です（Apache-2.0）。

### hard_readings（自作の難読・読み分け文）

- 文数: 165、アクセント正解付き: 9
- 出典: benchmarks/data/hard_readings.tsv（本リポジトリで作成）

読み（発音）

| システム | 文完全一致 % (strict) | モーラ誤り率 % (strict) | 文完全一致 % (loose) | モーラ誤り率 % (loose) |
|---|---|---|---|---|
| pymecari:prons_pitch | 87.27 | 2.47 | 88.48 | 2.31 |
| pymecari:prons | 86.06 | 2.68 | 87.27 | 2.52 |
| pyopenjtalk | 89.09 | 2.10 | 89.09 | 2.10 |
| pyopenjtalk-plus | 92.12 | 1.63 | 92.12 | 1.63 |

アクセント: 全文（モーラ整列あり）（P / R / F1 %）

| システム | 文数 | 句境界 | 核（尾高と平板を区別） | 核（句末核を平板と同一視） | 句単位の一致率 %（区別 / 同一視） |
|---|---|---|---|---|---|
| pymecari:prons_pitch | 9 | 100.00 / 100.00 / 100.00 | 93.33 / 100.00 / 96.55 | 93.33 / 100.00 / 96.55 | 94.44 / 94.44 |
| pyopenjtalk | 9 | 100.00 / 100.00 / 100.00 | 100.00 / 100.00 / 100.00 | 100.00 / 100.00 / 100.00 | 100.00 / 100.00 |
| pyopenjtalk-plus | 9 | 100.00 / 100.00 / 100.00 | 100.00 / 100.00 / 100.00 | 100.00 / 100.00 / 100.00 | 100.00 / 100.00 |

アクセント: 読みが一致した文のみ（P / R / F1 %）

| システム | 文数 | 句境界 | 核（尾高と平板を区別） | 核（句末核を平板と同一視） | 句単位の一致率 %（区別 / 同一視） |
|---|---|---|---|---|---|
| pymecari:prons_pitch | 8 | 100.00 / 100.00 / 100.00 | 100.00 / 100.00 / 100.00 | 100.00 / 100.00 / 100.00 | 100.00 / 100.00 |
| pyopenjtalk | 9 | 100.00 / 100.00 / 100.00 | 100.00 / 100.00 / 100.00 | 100.00 / 100.00 / 100.00 | 100.00 / 100.00 |
| pyopenjtalk-plus | 9 | 100.00 / 100.00 / 100.00 | 100.00 / 100.00 / 100.00 | 100.00 / 100.00 / 100.00 | 100.00 / 100.00 |

### JSUT basic5000（sarulab-speech/jsut-label）

- 文数: 5000、アクセント正解付き: 5000
- 出典: https://github.com/sarulab-speech/jsut-label/tree/1978271ca6212e1ea742da8f149160f5679e8971（text_kana/basic5000.yaml の text_level2 / kana_level2、e2e_symbol/katakana.yaml の句境界・核）。実行時にダウンロード、リポジトリには含めない

読み（発音）

| システム | 文完全一致 % (strict) | モーラ誤り率 % (strict) | 文完全一致 % (loose) | モーラ誤り率 % (loose) |
|---|---|---|---|---|
| pymecari:prons_pitch | 90.98 | 0.45 | 95.62 | 0.26 |
| pymecari:prons | 91.72 | 0.41 | 96.36 | 0.23 |
| pyopenjtalk | 71.54 | 1.83 | 80.94 | 1.37 |
| pyopenjtalk-plus | 75.64 | 1.42 | 85.62 | 0.93 |

アクセント: 全文（モーラ整列あり）（P / R / F1 %）

| システム | 文数 | 句境界 | 核（尾高と平板を区別） | 核（句末核を平板と同一視） | 句単位の一致率 %（区別 / 同一視） |
|---|---|---|---|---|---|
| pymecari:prons_pitch | 5000 | 98.75 / 98.72 / 98.74 | 70.24 / 97.76 / 81.74 | 95.44 / 97.76 / 96.58 | 69.44 / 94.27 |
| pyopenjtalk | 5000 | 79.72 / 94.68 / 86.55 | 72.77 / 72.08 / 72.42 | 72.77 / 72.08 / 72.42 | 59.60 / 59.60 |
| pyopenjtalk-plus | 5000 | 93.35 / 89.31 / 91.29 | 81.82 / 77.42 / 79.56 | 81.82 / 77.42 / 79.56 | 67.60 / 67.60 |

アクセント: 読みが一致した文のみ（P / R / F1 %）

| システム | 文数 | 句境界 | 核（尾高と平板を区別） | 核（句末核を平板と同一視） | 句単位の一致率 %（区別 / 同一視） |
|---|---|---|---|---|---|
| pymecari:prons_pitch | 4512 | 99.23 / 99.26 / 99.25 | 69.95 / 98.51 / 81.81 | 96.09 / 98.51 / 97.28 | 69.73 / 95.66 |
| pyopenjtalk | 3543 | 80.52 / 95.64 / 87.43 | 74.06 / 73.37 / 73.72 | 74.06 / 73.37 / 73.72 | 61.29 / 61.29 |
| pyopenjtalk-plus | 3746 | 94.34 / 89.53 / 91.87 | 82.93 / 78.48 / 80.64 | 82.93 / 78.48 / 80.64 | 68.59 / 68.59 |

<!-- RESULTS:END -->

## 実行方法

```bash
# ソースツリーから（src/pymecari/_lib にネイティブライブラリがあるとき）
PYMECARI_CACHE_DIR=$PWD/.cache PYTHONPATH=src python benchmarks/run_all.py --out benchmarks/results

# 小さな設定での確認（CI の動作確認向け）
python benchmarks/run_all.py --out benchmarks/results --quick

# 個別に
python benchmarks/bench_pymecari.py   --out benchmarks/results [--wheel dist/pymecari-*.whl]
python benchmarks/compare_openjtalk.py --out benchmarks/results
python benchmarks/eval_accuracy.py     --out benchmarks/results --datasets hard,jsut
```

- 出力: `benchmarks/results/`（git 管理外）に `*.json`（全数値と環境情報）と `*.md`（表）。
  `eval_accuracy` は各システムの予測を `predictions/*.jsonl` にも残す。
- pymecari は `--pythonpath auto`（既定）のとき、`src/pymecari/_lib` にライブラリがあれば `src/` を使い、無ければインストール済みの wheel を使う。CI はインストール済み wheel を測る。
- モデルはキャッシュ済みのものを使う（ベンチマーク中にダウンロードしない。`offline=True` で開く）。
- pyopenjtalk / pyopenjtalk-plus は uv で `.cache/bench-venvs/<名前>/` に専用の venv を作って入れる（uv が無ければ `python -m venv` + venv 内の pip）。グローバル環境には入れない。`--no-install` で作成を止められる。
- 任意依存: `benchmarks/requirements.txt`（psutil）。Windows の Peak RSS は psutil があるときだけ出す。無いときは JSON に `unavailable (Windows without psutil)` と書く。

## 何を測っているか

### 1. pymecari の性能（`bench_pymecari.py`）

公式 4 モデル（`readings` / `readings_pitch` / `prons` / `prons_pitch`）それぞれについて、**モデルごとに別プロセス** で測る（RSS が他のモデルで汚れないように）。

| 項目 | 内容 |
|---|---|
| 初期化時間 | `Analyzer(model, model_path=<キャッシュ済み .bin.xz>, offline=True)` の時間。ファイル読み込み・xz 展開・FlatBuffers 検証・エンジン構築を含む。新しいプロセスで 5 回（`--quick` は 1 回）測り中央値。初回の `analyze` は別に記録。 |
| 単文推論 | `Analyzer.analyze(text)` 1 回ごとの時間。コーパス 1 周のウォームアップ後、コーパスを 3 周（`--quick` は 1 周）。平均・p50・p95・p99・文/秒・文字/秒。 |
| 文長別 | 1–20 / 21–60 / 61–150 / 151–400 / 401+ 文字のバケットごとの p50・p95。 |
| バッチ | `analyze_batch(texts, num_threads=1,2,4,8)` のスループット（文/秒、3 回の中央値）。 |
| メモリ | 初期化前後の RSS（psutil、無ければ `/proc/self/statm` または `ps`）と Peak RSS（`resource.getrusage` の `ru_maxrss`。macOS はバイト、Linux は KiB を換算）。 |
| サイズ | モデルファイル（圧縮）と展開後のサイズ、`--wheel` で渡した wheel のサイズ（CI では `_wheel/*.whl` を自動検出）。 |
| 環境 | CPU、論理コア数、メモリ、OS、Python、GIL の有無、GitHub Actions の runner 情報。 |

コーパスは `benchmarks/data/hard_readings.tsv` の文（自作、165 文）と、それを 2・4・8・16 文ずつ連結した長文。外部データに依存しないので毎回同じ入力になる。

### 2. OpenJTalk 系との比較（`compare_openjtalk.py`）

| 実装 | PyPI 名 | import 名 | 環境 |
|---|---|---|---|
| pyopenjtalk | `pyopenjtalk` | `pyopenjtalk` | 専用 venv |
| pyopenjtalk-plus | `pyopenjtalk-plus`（`[onnxruntime]` extra 付き。「何」の読み分け推定が有効になる推奨構成） | `pyopenjtalk`（同じ名前なので同居できない） | 専用 venv |
| pymecari | `pymecari` | `pymecari` | 実行中の Python |

処理範囲をそろえた 2 つのタスクを、実装ごと・タスクごとに別プロセスで測る。

| タスク | OpenJTalk 系 | pymecari |
|---|---|---|
| (a) テキスト → カタカナ発音 | `pyopenjtalk.g2p(text, kana=True)` | `Analyzer("prons").analyze(text).pron` |
| (b) テキスト → アクセント付き情報 | `pyopenjtalk.extract_fullcontext(text)`（フルコンテキストラベル） | `Analyzer("prons_pitch").analyze(text)`（アクセント句・核を含む構造化結果。JSON の解析と dataclass の構築を含む） |

- 初期化 = import + 辞書/モデルの読み込み。pyopenjtalk は初回に辞書をダウンロードするので、計測前に別プロセスで済ませる。pyopenjtalk は辞書を最初の呼び出しで読むため、初期化の中で 1 回 `g2p` を呼ぶ。
- ウォームアップはコーパス 1 周。OpenJTalk の辞書は mmap されるので、ウォームアップが短いと最初の数十文にページフォールトが混ざる（実際に p50 が 2 倍以上ぶれた）。
- 各タスクを 3 プロセス（`--quick` は 1）で測り、p50 が中央の回を代表値にする。

### 3. 精度評価（`eval_accuracy.py`）

評価するシステム: `pymecari:prons_pitch`（発音 + アクセント）、`pymecari:prons`（発音のみ）、`pyopenjtalk`、`pyopenjtalk-plus`。

**発音**

- 文単位完全一致率と、モーラ誤り率 = Σ（モーラ列の編集距離）/ Σ（参照のモーラ数）。
- 正規化は 2 種類。
  - strict: カタカナと「ー」だけを残し、同音の表記揺れ ヲ→オ、ヅ→ズ、ヂ→ジ をそろえる。
  - loose: strict に加えて長音を母音に書き下す（ー → 直前の母音、エ段 + イ → エ段 + エ、オ段 + ウ → オ段 + オ）。モーラ数は変わらない。長音の表記規約の違いだけによる差を除くための参考値。
- モーラ分割: 小書きのャュョァィゥェォヮは直前と 1 モーラ。ッ・ン・ーは 1 モーラ。

**アクセント**

- アクセント句境界の P/R/F1 と、アクセント核の P/R/F1。
- 予測のモーラ列を参照のモーラ列に編集距離で整列し、句の開始位置・核の位置が整列先で一致したものを正解とする（読みが少し違う文も評価に入る）。読みが完全に一致した文だけの値も別に出す。
- 句末の核（尾高型の語が句末に来た場合）と平板は、後ろに助詞が付かないと音として区別できず、データによっては区別して付いていない。そこで 2 条件を出す。
  - 区別する: 核の位置をそのまま比べる。
  - 句末核を平板と同一視: 句の最終モーラにある核を、参照・予測の両方から取り除いてから比べる。
- 句単位の一致率: 参照の句と同じ範囲の句が予測にあり、アクセント型（核の位置、0 = 平板）も一致した割合。
- OpenJTalk 系のアクセントは `extract_fullcontext` のフルコンテキストラベルから取り出す。句は (I:i3 = 呼気段落の番号, F:f5 = 呼気段落内の句番号) で区別し、F:f1 = 句のモーラ数、F:f2 = アクセント型（核のモーラ位置、0 = 平板）。A:a2（句内のモーラ位置）で実際のモーラ数を照合する。句ごとのカナは `g2p(kana=True)` のモーラ列を F:f1 で区切って得る。
- pymecari は `AnalysisResult.accent_phrases`（`moras`, `accent_type`）をそのまま使う。

<!-- DATASETS:BEGIN -->
## データセットと利用条件

### JSUT basic5000 のラベル（sarulab-speech/jsut-label）

| 項目 | 内容 |
|---|---|
| 出典 | https://github.com/sarulab-speech/jsut-label（コミット `1978271ca6212e1ea742da8f149160f5679e8971` に固定。master の最終 push は 2021-09-02） |
| 利用条件の一次情報 | [LICENCE.txt](https://github.com/sarulab-speech/jsut-label/blob/1978271ca6212e1ea742da8f149160f5679e8971/LICENCE.txt)、README の License 節 |
| ライセンス | LICENCE.txt の原文: "Text in corpus is licensed as follows. The text data were modified and pronunciation information is added." basic5000 は Wikipedia 由来（CC-BY-SA 3.0）、田中コーパス由来（CC-BY 2.0）、JSUT（CC-BY-SA 4.0）。README: "The label data is licensed with the CC-BY-SA 4.0, etc." |
| 商用利用 | 可（CC-BY / CC-BY-SA は商用利用を制限しない） |
| 再配布 | 可。ただし表示（クレジット）と、CC-BY-SA 部分は同じライセンスでの配布（継承）が必要 |
| 本リポジトリでの扱い | **含めない**。継承条件のある CC-BY-SA のデータを Apache-2.0 のリポジトリに混ぜないため。`benchmarks/jsut_label.py` が実行時に `raw.githubusercontent.com` から固定コミットの 2 ファイルを `benchmarks/data/downloads/`（git 管理外）に取得する。評価結果（数値）は配布してよい |
| 使うファイル | `text_kana/basic5000.yaml`（入力: `text_level2`、発音の正解: `kana_level2` をカタカナにしたもの）、`e2e_symbol/katakana.yaml`（アクセント句境界 `#`、ポーズ `_`（句境界として扱う）、核 `]`、上昇 `[`） |
| 取得したファイルの SHA256 | basic5000.yaml `9879f4157f057630e095d6397a10ecbd7b459231b5eb009b7f64a4e7c8caef70`、katakana.yaml `04736f800638821484b87e032024071ad2079d95a555be3dba41eb8bf6325b89`（結果 JSON の `meta.sha256` にも記録） |
| 中身 | 5,000 文すべてに読み（発音形: は→わ、長音「ー」、を はそのまま）とアクセント（句境界・核）がある。平板と句末核は区別していない（句末の `]` は 0 件） |
| クレジット | JSUT: R. Sonobe, S. Takamichi, H. Saruwatari, "JSUT corpus: free large-scale Japanese speech corpus for end-to-end speech synthesis," arXiv:1711.00354, 2017. ラベル: T. Koriyama, S. Takamichi（jsut-label） |

**JSUT 本体の条件**（https://sites.google.com/site/shinnosuketakamichi/publication/jsut と、配布 zip 内の `jsut_ver1.1/LICENCE.txt`）: テキストは "The text data is licensed with the CC-BY-SA 4.0 etc."（basic5000 は Wikipedia CC-BY-SA 3.0 / TANAKA CC-BY 2.0 / オリジナル文 CC-BY-SA 4.0）。音声は "Re-distribution is not permitted" で、商用は要問い合わせ。この評価は音声を使わず、テキストとラベルだけを使う。

**確認できていないこと**: 各文の出典（Wikipedia / 田中コーパス / オリジナル）はファイルに書かれていない。実行時ダウンロードなら CC-BY-SA の継承がリポジトリのコードに及ばない、という点は解釈で、法的な確認はしていない。

**検討して使わなかったデータ**: ITA コーパス（mmorise/ita-corpus、Unlicense）は読みだけでアクセントが無い。あみたろ版 ITA のアクセント（y-chan/amitaro-ita-corpus、Unlicense、424 文）は OpenJTalk の推定を手で直したもので、OpenJTalk 系に有利な偏りが出るおそれがある。r9y9/jsut-lab は OpenJTalk の自動生成で正解にならない。JVS とつくよみちゃんにはアクセントの正解が無く、つくよみちゃんは再配布も原則禁止。

### hard_readings（本リポジトリで作成）

- `benchmarks/data/hard_readings.tsv`、165 文。すべて自作の短文で、著作物からの引用はない。リポジトリのライセンス（Apache-2.0）で配布する。
- 列: `id`, `category`, `text`, `pron`（発音形のカタカナ。は→ワ、へ→エ、を→オ、長音「ー」、句読点なし）, `accent`, `note`。
- カテゴリ: 同形異音語の読み分け（homograph）40、難読語（kanji_rare）43、数詞・助数詞（numeral）42、連濁（rendaku）15、長音（long_vowel）11、アクセントの対（accent_pair）9、記号・英字（symbol）5。
- 読みが揺れるもの（例: 日本 ニホン/ニッポン、10本 ジュッポン/ジッポン、3階 サンカイ/サンガイ、明日 アシタ/アス、市場 イチバ/シジョー で文脈が弱いもの）は入れていない。文脈で一意に決まる文だけにした。
- アクセントの正解は、辞書的に確かな 9 文（箸/橋/端、雨/飴、柿/牡蠣、紙/神）だけに付けた。形式は「句の発音:核の位置」を `/` で区切る（0 = 平板）。
- 正解は作成者の判断で、第三者の検証は受けていない。
<!-- DATASETS:END -->
