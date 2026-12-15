# ベンチマークと精度評価

pymecari（Google Mecari の非公式 Python バインディング）の速度・メモリ・精度を測るスクリプトと、その実測値です。

> **注意**: この文書の数値は特記のない限り **ローカルの macOS arm64（Apple M4 Max）1 台での実測値** です。
> CI（GitHub-hosted runner）の値は `benchmark.yml` の成果物とジョブサマリーにあり、runner の混雑や CPU の個体差で変動します。
> 傾向を見るためのもので、絶対値の保証ではありません。

<!-- RESULTS:BEGIN -->
## 実測値（ローカル macOS arm64、2026-12-15）

| 項目 | 値 |
|---|---|
| マシン | Apple M4 Max（論理 16 コア）、メモリ 64 GiB、macOS（Darwin 25.2.0）arm64 |
| 計測側 Python | 3.12.12（pymecari・pyopenjtalk・pyopenjtalk-plus とも同じ版。オーケストレータは 3.14.5） |
| pymecari | 0.0.1.dev3（`src/` から、`PYTHONPATH=src`）、ネイティブライブラリ `src/pymecari/_lib/libmecari_capi.dylib`、モデル models-20261212 |
| 比較対象 | pyopenjtalk 0.4.1、pyopenjtalk-plus 0.4.1.post10（onnxruntime 1.32.0） |
| CI か | いいえ（開発機。他のプロセスも動いている状態） |
| コマンド | `PYMECARI_CACHE_DIR=$PWD/.cache PYTHONPATH=src python3 benchmarks/run_all.py --python <uv の 3.12> --out benchmarks/results` |

1 回の実行の値です。同じマシンで 2 回走らせた比較（計測側 Python 3.14 と 3.12）では、単文の p50 は 10 % 程度、`analyze_batch` の 8 スレッドの値は最大 40 % 近くぶれました。スレッド数の多いバッチの値は特に目安として見てください。

### 要点

- **初期化**: pymecari はモデルの xz 展開を含めて 0.39 秒（`readings` / `prons`）〜 0.62–0.65 秒（`*_pitch`）。pyopenjtalk は 0.03 秒、pyopenjtalk-plus は 0.09 秒で、pymecari が一桁以上遅い。サーバーのように 1 度だけ初期化する用途向き。
- **単文推論**: `prons` の p50 は 0.21–0.23 ms、`prons_pitch` は 0.45–0.47 ms。pyopenjtalk（`g2p(kana=True)` p50 0.019 ms、`extract_fullcontext` 0.064 ms）より 7〜12 倍遅い。pyopenjtalk-plus（0.16 / 0.20 ms）と比べると、(a) で 1.5 倍、(b) で 2.3 倍遅い。
- **並列**: `analyze_batch` は 8 スレッドで 1 スレッドの約 4〜6 倍（`prons` 約 2,400 → 10,100 文/秒、`prons_pitch` 約 1,200 → 7,400 文/秒）。
- **メモリ**: 初期化後の RSS は `prons` で約 131 MiB、`prons_pitch` で約 177 MiB（Python 本体の約 21 MiB を含む）。pyopenjtalk は 38 MiB（辞書は mmap で、触れたページだけ数える）、pyopenjtalk-plus は 88 MiB（Peak 215 MiB）。
- **読みの精度**: JSUT basic5000 では pymecari の文完全一致が 91–92 %（strict）で、pyopenjtalk 72 %、pyopenjtalk-plus 76 % を大きく上回る。ただし下の「学習データとの重複」に注意。自作の難読文（165 文）では pymecari 86–87 %、pyopenjtalk 89 %、pyopenjtalk-plus 92 % で、pymecari が最も低い。
- **アクセント（JSUT、句末核を平板と同一視）**: 句境界 F1 は pymecari 98.7 / pyopenjtalk 86.6 / pyopenjtalk-plus 91.3、核 F1 は 96.6 / 72.4 / 79.6、句単位の一致率は 94.3 / 59.6 / 67.6 %。読みと同じく、学習データとの重複の可能性がある。

### pymecari 性能

- 環境: Darwin 25.2.0 / arm64 / Apple M4 Max / 論理 CPU 16 / 計測側 Python 3.12.12 / CI: False
- コーパス: 318 文（7722 文字）、ウォームアップ 318 文（コーパス 1 周）、繰り返し 3、quick=False

#### 初期化と単文推論

| モデル | ファイル MiB | 展開後 MiB | 初期化 ms（中央値） | 平均 ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（初期化前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|---|---|
| readings | 14.3 | 16.5 | 390 | 0.423 | 0.231 | 1.479 | 2.828 | 2366 | 20.8 → 130.6 | 144.8 |
| readings_pitch | 24.7 | 28.1 | 647 | 0.972 | 0.511 | 3.335 | 6.349 | 1029 | 21.1 → 176.4 | 193.3 |
| prons | 14.3 | 16.5 | 394 | 0.391 | 0.206 | 1.363 | 2.635 | 2560 | 21.4 → 131.7 | 145.9 |
| prons_pitch | 24.7 | 28.0 | 622 | 0.871 | 0.473 | 3.022 | 5.747 | 1148 | 21.2 → 177.6 | 192.6 |

#### 文長別（単文、p50 / p95 ms）

| モデル | 1-20 文字 | 21-60 文字 | 61-150 文字 | 151-400 文字 |
|---|---|---|---|---|
| readings | 0.168 / 0.342 (n=684) | 0.585 / 0.891 (n=183) | 1.459 / 2.745 (n=75) | 2.939 / 3.634 (n=12) |
| readings_pitch | 0.377 / 0.833 (n=684) | 1.392 / 2.329 (n=183) | 3.265 / 6.194 (n=75) | 6.474 / 8.320 (n=12) |
| prons | 0.149 / 0.322 (n=684) | 0.561 / 0.874 (n=183) | 1.346 / 2.544 (n=75) | 2.824 / 3.440 (n=12) |
| prons_pitch | 0.351 / 0.709 (n=684) | 1.193 / 1.876 (n=183) | 2.973 / 5.620 (n=75) | 6.084 / 7.586 (n=12) |

#### analyze_batch スループット（文/秒、中央値）

| モデル | threads=1 | threads=2 | threads=4 | threads=8 |
|---|---|---|---|---|
| readings | 2448 | 4439 | 7811 | 10097 |
| readings_pitch | 1084 | 2253 | 3562 | 6708 |
| prons | 2437 | 4684 | 8154 | 10138 |
| prons_pitch | 1233 | 2144 | 4438 | 7360 |

Peak RSS の取得方法: resource.getrusage(ru_maxrss, bytes)。各モデルは別プロセスで計測（Peak RSS はバッチ計測後の値）。

### OpenJTalk 系との比較（速度・メモリ）

- 環境: Darwin 25.2.0 / arm64 / Apple M4 Max / CI: False
- コーパス: 318 文（7722 文字）、ウォームアップ 318 文（コーパス 1 周）、繰り返し 3、プロセス 3 回（p50 が中央の回を採用）
- pymecari: 0.0.1.dev3, Python 3.12.12
- pyopenjtalk: pyopenjtalk 0.4.1, numpy 2.5.5, Python 3.12.12
- pyopenjtalk-plus: pyopenjtalk-plus 0.4.1.post10, onnxruntime 1.32.0, numpy 2.5.5, Python 3.12.12

#### (a) テキスト → カタカナ発音: `pyopenjtalk.g2p(kana=True)` / pymecari `prons`

| 実装 | 初期化 ms | 初回呼び出し ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|
| pymecari | 401 | 0.6 | 0.233 | 1.459 | 3.108 | 2322 | 20.9 → 131.2 | 136.0 |
| pyopenjtalk | 34 | 0.1 | 0.019 | 0.100 | 0.198 | 31372 | 22.2 → 38.0 | 63.4 |
| pyopenjtalk-plus | 95 | 0.2 | 0.155 | 0.867 | 1.960 | 3665 | 21.9 → 88.0 | 214.9 |

#### (b) テキスト → アクセント付き情報: `pyopenjtalk.extract_fullcontext` / pymecari `prons_pitch` の `analyze`

| 実装 | 初期化 ms | 初回呼び出し ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|
| pymecari | 620 | 1.0 | 0.446 | 2.767 | 5.190 | 1164 | 21.0 → 175.8 | 181.1 |
| pyopenjtalk | 31 | 0.1 | 0.064 | 0.396 | 0.884 | 8102 | 22.1 → 37.9 | 64.1 |
| pyopenjtalk-plus | 88 | 0.2 | 0.195 | 1.116 | 2.486 | 2837 | 21.9 → 87.7 | 215.0 |

初期化 = import + 辞書/モデル読み込み（pyopenjtalk は辞書のダウンロードを計測前に済ませる。pymecari はキャッシュ済み .bin.xz の展開を含む）。各実装・各タスクを別プロセスで計測。

### 精度評価

#### hard_readings（自作の難読・読み分け文）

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

#### JSUT basic5000（sarulab-speech/jsut-label）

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

### 結果を読むときの注意

- **学習データとの重複**: 公式 Mecari の学習データは公開されていない。JSUT basic5000 の文は Wikipedia と田中コーパスから取られており、Mecari の学習データと同じ文、または JSUT のラベルそのものを含んでいる可能性を否定できない。JSUT での pymecari の値は、未知の文に対する性能より高く出ている可能性がある。自作の hard_readings で pymecari が OpenJTalk 系を下回っているのは、その裏付けになりうる（ただし文数が少なく、難読語に偏っている）。
- **JSUT の参照も OpenJTalk 由来の書式**: jsut-label の README は「音韻・韻律情報は人手で付けた」と書いている。ただし書式は OpenJTalk のフルコンテキストラベルに合わせてあり、平板と句末核を区別していない（参照 5,000 文に句末核は 0 件）。そのため JSUT では「句末核を平板と同一視」の列が公平な比較になる。「区別」の列では、句末核を出す pymecari の適合率だけが下がる。
- **OpenJTalk 側も平板と句末核を区別できない**: フルコンテキストラベルでは平板の句が F:f2 = 句のモーラ数（句末核と同じ値）になる。そこで F:f2 = F:f1 の句は平板（0）として扱った。OpenJTalk 系の 2 条件の値が同じなのはこのため。
- **参照の誤り**: JSUT の参照には `サンンジュー`（BASIC5000_0376）のような誤記がわずかにある。また e2e_symbol 側のモーラ列は 100 文（2 %）で kana_level2 と一致しない（実際の発話 kana_level3 に合わせたものとみられる）。アクセントの評価ではモーラの整列でこの差を吸収している。
- **長音の書き方**: JSUT の参照には「ムズカシイ」と「マズシー」、「ムコウ」と「ムコー」が混在する。strict の文完全一致はこの表記揺れでも下がる。表記揺れを除いた値は loose の列を見る。
- **hard_readings のアクセント正解は 9 文だけ**（箸・橋・端などの対）。アクセントの比較には使えない。読みの比較が主目的。
- **速度の比較範囲**: (b) の pymecari は結果を Python の dataclass に変換する時間まで含む。pyopenjtalk はラベル文字列のリストを返すところまで。どちらも、利用者がそのまま使える形にするまでの時間。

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
