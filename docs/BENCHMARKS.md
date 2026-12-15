# ベンチマークと精度評価

pymecari（Google Mecari の非公式 Python バインディング）の速度・メモリ・精度を測るスクリプトと、その実測値です。

> **注意**: この文書には、測った場所が違う 2 組の実測値があります。
>
> 1. **CI（GitHub Actions の GitHub-hosted runner）**: [Benchmark run 49481571197](https://github.com/ayutaz/pymecari/actions/runs/49481571197)。
>    2026-12-15 08:14〜08:53 UTC、commit `879bfaf`（PR #1 で `main` にマージ済み）。同じ run がビルドした wheel（`0.0.1.dev29`）を入れて測った。
>    Linux x86_64 / macOS arm64 / Windows x64 の 3 環境。
> 2. **ローカル（開発機の macOS arm64、Apple M4 Max）**: 2026-12-15。`src/` から測った（`0.0.1.dev3`）。
>
> どちらも 1 回だけ実行した値です。共有 runner は物理マシンを他のジョブと分け合っていて、割り当てられる CPU も実行ごとに変わりうるので、速度の値はぶれます。
> 傾向を見るための値で、絶対値は保証しません。runner ごとに CPU も OS も違うので、環境どうし（例: Linux と Windows）の速度の差を、OS の差とハードウェアの差に切り分けることはできません。

<!-- RESULTS:BEGIN -->
## CI での実測値（GitHub Actions、2026-12-15）

- 実行: <https://github.com/ayutaz/pymecari/actions/runs/49481571197>（ワークフロー `benchmark.yml`、commit `879bfafc3b80102f39a85eba9aa408ae3b161588`）
- 測ったもの: 同じ run の `Build wheels` ジョブがビルドした wheel を、runner の Python に `pip install` したもの（`src/` は使わない）。
  モデルは models-20261212。SHA256 を確かめて先に取得し、計測中はダウンロードしない。
- コマンド: `python benchmarks/run_all.py --out benchmarks/results`（`--quick` なし。コーパス 318 文 / 7,722 文字、ウォームアップはコーパス 1 周、繰り返し 3、初期化は 5 回の中央値）
- 比較対象（3 環境とも同じ版）: pyopenjtalk 0.4.1、pyopenjtalk-plus 0.4.1.post10（onnxruntime 1.32.0）、numpy 2.5.5。どちらも同じ Python の専用 venv に入れる。
- 生データ: run の成果物 `benchmark-linux-x86_64` / `benchmark-macos-arm64` / `benchmark-windows-x64`（`*.json` に全数値と環境情報がある。成果物は保存期間を過ぎると消える）。

| 項目 | Linux x86_64 | macOS arm64 | Windows x64 |
|---|---|---|---|
| runner のラベル | `ubuntu-24.04` | `macos-15` | `windows-2025` |
| OS（記録値） | Linux 7.0.0-1020-azure（Ubuntu 24.04、glibc 2.39） | macOS 15.8.3（Darwin 24.6.0、仮想マシン） | Windows Server 2025（10.0.26100） |
| CPU（記録値） | AMD EPYC 7763 64-Core Processor | Apple M1 (Virtual) | AMD64 Family 26 Model 2 Stepping 1, AuthenticAMD |
| 論理 CPU 数 | 4 | 3 | 4 |
| メモリ | 15.6 GiB | 7.0 GiB | 記録なし |
| 計測側 Python | CPython 3.12.16（GIL あり） | CPython 3.12.10（GIL あり） | CPython 3.12.10（GIL あり） |
| wheel | `pymecari-0.0.1.dev29-py3-none-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl`（2.3 MiB） | `pymecari-0.0.1.dev29-py3-none-macosx_11_0_arm64.whl`（2.0 MiB） | `pymecari-0.0.1.dev29-py3-none-win_amd64.whl`（2.2 MiB） |
| Peak RSS の取り方 | `getrusage` の `ru_maxrss`（KiB） | `getrusage` の `ru_maxrss`（バイト） | psutil の `peak_wset` |

### 要点（CI）

- **単文推論は pyopenjtalk が速い。** 3 環境とも、1 文あたりの p50 で pyopenjtalk は pymecari より 5〜17 倍速い。
  (a) カタカナ発音（pymecari `prons`）: Linux 0.421 ms 対 0.049 ms（8.6 倍）、macOS 0.564 対 0.034 ms（16.6 倍）、Windows 0.272 対 0.026 ms（10.5 倍）。
  (b) アクセント付き情報（pymecari `prons_pitch`）: Linux 0.837 対 0.129 ms（6.5 倍）、macOS 1.389 対 0.141 ms（9.9 倍）、Windows 0.516 対 0.100 ms（5.2 倍）。
- **pyopenjtalk-plus との比較は環境で変わる。** (a) は Linux で pymecari が 1.2 倍速く（0.421 対 0.495 ms）、macOS で 2.2 倍遅く（0.564 対 0.262 ms）、Windows で 1.1 倍遅い（0.272 対 0.240 ms）。
  (b) は 3 環境とも pymecari が遅い（Linux 1.3 倍、macOS 3.7 倍、Windows 1.7 倍）。
- **初期化は pymecari が一桁遅い。** モデルの xz 展開を含めて `prons` 0.52〜0.70 秒、`prons_pitch` 0.82〜1.02 秒。pyopenjtalk は 0.06〜0.10 秒、pyopenjtalk-plus は 0.15〜0.25 秒。
- **メモリ**: 初期化後の RSS は pymecari `prons` が 51〜133 MiB、`prons_pitch` が 63〜176 MiB で、OS による差が大きい（macOS が Linux の約 2 倍）。
  pyopenjtalk は 35〜45 MiB、pyopenjtalk-plus は 80〜115 MiB（Peak は 179〜373 MiB）。
  <!-- TODO(verify): macOS の RSS が Linux / Windows の約 2 倍になる理由（測り方、アロケータ、ページの数え方）は調べていない。 -->
- **並列**: runner の論理 CPU は 3〜4 個しかない。`analyze_batch` の `prons` は 1 → 4 スレッドで Linux 1,323 → 2,360 文/秒（1.8 倍）、macOS 782 → 2,598 文/秒（3.3 倍）、Windows 2,329 → 4,251 文/秒（1.8 倍）。
  4 → 8 スレッドは、4 モデル・3 環境で −15 %〜+7 % とほぼ伸びない。
- **精度**: 表の値は 3 環境で同じ（下の「精度評価」）。JSUT basic5000 では pymecari が OpenJTalk 系を上回り、自作の hard_readings では pymecari が最も低い。
- **環境による出力の差**: 予測を文ごとに比べると、Windows x64 の `prons` で 5,000 文中 1 文だけ Linux / macOS と違う読みになった。Windows でだけ起きる上流の不具合が原因で、patches/0005 で修正済み（下の「精度評価」の注記）。

### Linux x86_64（`ubuntu-24.04`）

#### pymecari 性能

- 環境: Linux 7.0.0-1020-azure / x86_64 / AMD EPYC 7763 64-Core Processor / 論理 CPU 4 / 計測側 Python 3.12.16 / CI: True
- コーパス: 318 文（7722 文字）、ウォームアップ 318 文（コーパス 1 周）、繰り返し 3、quick=False

- wheel: `pymecari-0.0.1.dev29-py3-none-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl` 2.3 MiB

##### 初期化と単文推論

| モデル | ファイル MiB | 展開後 MiB | 初期化 ms（中央値） | 平均 ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（初期化前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|---|---|
| readings | 14.3 | 16.5 | 656 | 0.728 | 0.405 | 2.414 | 4.609 | 1374 | 17.2 → 66.2 | 112.1 |
| readings_pitch | 24.7 | 28.1 | 1025 | 1.500 | 0.868 | 4.649 | 8.752 | 667 | 17.3 → 77.9 | 130.3 |
| prons | 14.3 | 16.5 | 658 | 0.739 | 0.414 | 2.354 | 4.779 | 1352 | 17.2 → 66.2 | 112.1 |
| prons_pitch | 24.7 | 28.0 | 1028 | 1.555 | 0.904 | 4.849 | 9.119 | 643 | 17.2 → 77.7 | 129.8 |

##### 文長別（単文、p50 / p95 ms）

| モデル | 1-20 文字 | 21-60 文字 | 61-150 文字 | 151-400 文字 |
|---|---|---|---|---|
| readings | 0.307 / 0.619 (n=684) | 1.005 / 1.538 (n=183) | 2.404 / 4.510 (n=75) | 5.126 / 6.232 (n=12) |
| readings_pitch | 0.667 / 1.275 (n=684) | 2.148 / 3.217 (n=183) | 4.590 / 8.611 (n=75) | 9.596 / 12.018 (n=12) |
| prons | 0.319 / 0.620 (n=684) | 1.031 / 1.461 (n=183) | 2.284 / 4.585 (n=75) | 5.082 / 6.128 (n=12) |
| prons_pitch | 0.695 / 1.285 (n=684) | 2.219 / 3.209 (n=183) | 4.783 / 8.849 (n=75) | 10.338 / 12.675 (n=12) |

##### analyze_batch スループット（文/秒、中央値）

| モデル | threads=1 | threads=2 | threads=4 | threads=8 |
|---|---|---|---|---|
| readings | 1369 | 2321 | 2398 | 2339 |
| readings_pitch | 667 | 1257 | 1558 | 1439 |
| prons | 1323 | 2204 | 2360 | 2317 |
| prons_pitch | 652 | 1250 | 1596 | 1413 |

Peak RSS の取得方法: resource.getrusage(ru_maxrss, KiB)。各モデルは別プロセスで計測（Peak RSS はバッチ計測後の値）。

#### OpenJTalk 系との比較（速度・メモリ）

- 環境: Linux 7.0.0-1020-azure / x86_64 / AMD EPYC 7763 64-Core Processor / CI: True
- コーパス: 318 文（7722 文字）、ウォームアップ 318 文（コーパス 1 周）、繰り返し 3、プロセス 3 回（p50 が中央の回を採用）
- pymecari: 0.0.1.dev29, Python 3.12.16
- pyopenjtalk: pyopenjtalk 0.4.1, numpy 2.5.5, Python 3.12.16
- pyopenjtalk-plus: pyopenjtalk-plus 0.4.1.post10, onnxruntime 1.32.0, numpy 2.5.5, Python 3.12.16

##### (a) テキスト → カタカナ発音: `pyopenjtalk.g2p(kana=True)` / pymecari `prons`

| 実装 | 初期化 ms | 初回呼び出し ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|
| pymecari | 656 | 0.6 | 0.421 | 2.437 | 4.753 | 1336 | 17.4 → 66.4 | 112.3 |
| pyopenjtalk | 88 | 0.2 | 0.049 | 0.226 | 0.471 | 12877 | 17.4 → 45.2 | 94.0 |
| pyopenjtalk-plus | 250 | 0.6 | 0.495 | 2.848 | 4.988 | 1212 | 17.4 → 115.2 | 372.4 |

##### (b) テキスト → アクセント付き情報: `pyopenjtalk.extract_fullcontext` / pymecari `prons_pitch` の `analyze`

| 実装 | 初期化 ms | 初回呼び出し ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|
| pymecari | 1020 | 1.2 | 0.837 | 4.712 | 9.038 | 681 | 17.3 → 77.8 | 130.1 |
| pyopenjtalk | 88 | 0.2 | 0.129 | 0.784 | 1.648 | 4095 | 17.4 → 45.3 | 94.4 |
| pyopenjtalk-plus | 250 | 0.7 | 0.622 | 3.991 | 6.431 | 915 | 17.2 → 115.1 | 372.7 |

初期化 = import + 辞書/モデル読み込み（pyopenjtalk は辞書のダウンロードを計測前に済ませる。pymecari はキャッシュ済み .bin.xz の展開を含む）。各実装・各タスクを別プロセスで計測。

### macOS arm64（`macos-15`）

#### pymecari 性能

- 環境: Darwin 24.6.0 / arm64 / Apple M1 (Virtual) / 論理 CPU 3 / 計測側 Python 3.12.10 / CI: True
- コーパス: 318 文（7722 文字）、ウォームアップ 318 文（コーパス 1 周）、繰り返し 3、quick=False

- wheel: `pymecari-0.0.1.dev29-py3-none-macosx_11_0_arm64.whl` 2.0 MiB

##### 初期化と単文推論

| モデル | ファイル MiB | 展開後 MiB | 初期化 ms（中央値） | 平均 ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（初期化前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|---|---|
| readings | 14.3 | 16.5 | 741 | 1.778 | 0.787 | 4.888 | 13.019 | 562 | 18.4 → 131.0 | 140.2 |
| readings_pitch | 24.7 | 28.1 | 1246 | 3.494 | 1.962 | 11.998 | 24.328 | 286 | 18.1 → 177.2 | 191.4 |
| prons | 14.3 | 16.5 | 720 | 1.278 | 0.619 | 5.320 | 8.849 | 782 | 17.8 → 130.9 | 141.4 |
| prons_pitch | 24.7 | 28.0 | 1105 | 2.898 | 1.584 | 11.015 | 18.323 | 345 | 17.7 → 177.6 | 189.1 |

##### 文長別（単文、p50 / p95 ms）

| モデル | 1-20 文字 | 21-60 文字 | 61-150 文字 | 151-400 文字 |
|---|---|---|---|---|
| readings | 0.524 / 1.707 (n=684) | 1.693 / 4.022 (n=183) | 4.352 / 17.471 (n=75) | 9.932 / 22.445 (n=12) |
| readings_pitch | 1.442 / 4.428 (n=684) | 4.104 / 8.377 (n=183) | 10.630 / 19.542 (n=75) | 23.281 / 28.333 (n=12) |
| prons | 0.420 / 1.184 (n=684) | 1.471 / 3.752 (n=183) | 4.923 / 8.647 (n=75) | 7.674 / 11.984 (n=12) |
| prons_pitch | 1.048 / 3.206 (n=684) | 3.821 / 7.739 (n=183) | 9.010 / 17.740 (n=75) | 17.299 / 21.856 (n=12) |

##### analyze_batch スループット（文/秒、中央値）

| モデル | threads=1 | threads=2 | threads=4 | threads=8 |
|---|---|---|---|---|
| readings | 673 | 1362 | 1709 | 1451 |
| readings_pitch | 264 | 633 | 1141 | 1069 |
| prons | 782 | 1528 | 2598 | 2381 |
| prons_pitch | 369 | 761 | 1146 | 1191 |

Peak RSS の取得方法: resource.getrusage(ru_maxrss, bytes)。各モデルは別プロセスで計測（Peak RSS はバッチ計測後の値）。

#### OpenJTalk 系との比較（速度・メモリ）

- 環境: Darwin 24.6.0 / arm64 / Apple M1 (Virtual) / CI: True
- コーパス: 318 文（7722 文字）、ウォームアップ 318 文（コーパス 1 周）、繰り返し 3、プロセス 3 回（p50 が中央の回を採用）
- pymecari: 0.0.1.dev29, Python 3.12.10
- pyopenjtalk: pyopenjtalk 0.4.1, numpy 2.5.5, Python 3.12.10
- pyopenjtalk-plus: pyopenjtalk-plus 0.4.1.post10, onnxruntime 1.32.0, numpy 2.5.5, Python 3.12.10

##### (a) テキスト → カタカナ発音: `pyopenjtalk.g2p(kana=True)` / pymecari `prons`

| 実装 | 初期化 ms | 初回呼び出し ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|
| pymecari | 698 | 2.4 | 0.564 | 4.499 | 7.967 | 886 | 18.4 → 133.0 | 136.4 |
| pyopenjtalk | 62 | 0.1 | 0.034 | 0.162 | 0.318 | 18325 | 17.8 → 34.5 | 60.3 |
| pyopenjtalk-plus | 154 | 0.2 | 0.262 | 1.776 | 3.416 | 1928 | 18.4 → 80.7 | 206.5 |

##### (b) テキスト → アクセント付き情報: `pyopenjtalk.extract_fullcontext` / pymecari `prons_pitch` の `analyze`

| 実装 | 初期化 ms | 初回呼び出し ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|
| pymecari | 1004 | 2.0 | 1.389 | 7.313 | 15.756 | 419 | 17.9 → 176.2 | 179.5 |
| pyopenjtalk | 98 | 0.3 | 0.141 | 1.296 | 2.730 | 3310 | 18.1 → 35.5 | 61.9 |
| pyopenjtalk-plus | 181 | 0.5 | 0.375 | 3.563 | 6.594 | 1114 | 18.2 → 80.3 | 207.5 |

初期化 = import + 辞書/モデル読み込み（pyopenjtalk は辞書のダウンロードを計測前に済ませる。pymecari はキャッシュ済み .bin.xz の展開を含む）。各実装・各タスクを別プロセスで計測。

### Windows x64（`windows-2025`）

#### pymecari 性能

- 環境: Windows 2025Server / AMD64 / AMD64 Family 26 Model 2 Stepping 1, AuthenticAMD / 論理 CPU 4 / 計測側 Python 3.12.10 / CI: True
- コーパス: 318 文（7722 文字）、ウォームアップ 318 文（コーパス 1 周）、繰り返し 3、quick=False

- wheel: `pymecari-0.0.1.dev29-py3-none-win_amd64.whl` 2.2 MiB

##### 初期化と単文推論

| モデル | ファイル MiB | 展開後 MiB | 初期化 ms（中央値） | 平均 ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（初期化前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|---|---|
| readings | 14.3 | 16.5 | 517 | 0.528 | 0.283 | 1.713 | 3.618 | 1896 | 20.6 → 51.4 | 85.4 |
| readings_pitch | 24.7 | 28.1 | 816 | 1.178 | 0.639 | 3.742 | 7.753 | 849 | 20.6 → 63.0 | 114.2 |
| prons | 14.3 | 16.5 | 517 | 0.415 | 0.229 | 1.402 | 2.732 | 2411 | 20.7 → 51.1 | 84.9 |
| prons_pitch | 24.7 | 28.0 | 809 | 1.067 | 0.605 | 3.513 | 6.732 | 938 | 20.4 → 62.9 | 114.0 |

##### 文長別（単文、p50 / p95 ms）

| モデル | 1-20 文字 | 21-60 文字 | 61-150 文字 | 151-400 文字 |
|---|---|---|---|---|
| readings | 0.208 / 0.445 (n=684) | 0.755 / 1.171 (n=183) | 1.690 / 3.482 (n=75) | 3.667 / 4.629 (n=12) |
| readings_pitch | 0.493 / 0.993 (n=684) | 1.685 / 2.754 (n=183) | 3.671 / 7.335 (n=75) | 7.808 / 10.008 (n=12) |
| prons | 0.169 / 0.346 (n=684) | 0.581 / 0.845 (n=183) | 1.350 / 2.644 (n=75) | 2.964 / 3.592 (n=12) |
| prons_pitch | 0.439 / 0.883 (n=684) | 1.490 / 2.199 (n=183) | 3.490 / 6.633 (n=75) | 7.342 / 9.864 (n=12) |

##### analyze_batch スループット（文/秒、中央値）

| モデル | threads=1 | threads=2 | threads=4 | threads=8 |
|---|---|---|---|---|
| readings | 1909 | 3489 | 4293 | 4062 |
| readings_pitch | 753 | 1780 | 2662 | 2658 |
| prons | 2329 | 3550 | 4251 | 4546 |
| prons_pitch | 953 | 1803 | 2592 | 2583 |

Peak RSS の取得方法: psutil.memory_info().peak_wset。各モデルは別プロセスで計測（Peak RSS はバッチ計測後の値）。

#### OpenJTalk 系との比較（速度・メモリ）

- 環境: Windows 2025Server / AMD64 / AMD64 Family 26 Model 2 Stepping 1, AuthenticAMD / CI: True
- コーパス: 318 文（7722 文字）、ウォームアップ 318 文（コーパス 1 周）、繰り返し 3、プロセス 3 回（p50 が中央の回を採用）
- pymecari: 0.0.1.dev29, Python 3.12.10
- pyopenjtalk: pyopenjtalk 0.4.1, numpy 2.5.5, Python 3.12.10
- pyopenjtalk-plus: pyopenjtalk-plus 0.4.1.post10, onnxruntime 1.32.0, numpy 2.5.5, Python 3.12.10

##### (a) テキスト → カタカナ発音: `pyopenjtalk.g2p(kana=True)` / pymecari `prons`

| 実装 | 初期化 ms | 初回呼び出し ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|
| pymecari | 517 | 0.8 | 0.272 | 1.696 | 3.377 | 2045 | 20.6 → 51.4 | 85.3 |
| pyopenjtalk | 61 | 0.1 | 0.026 | 0.138 | 0.275 | 22810 | 20.7 → 36.0 | 47.8 |
| pyopenjtalk-plus | 205 | 0.3 | 0.240 | 1.573 | 3.015 | 2218 | 20.7 → 80.8 | 179.0 |

##### (b) テキスト → アクセント付き情報: `pyopenjtalk.extract_fullcontext` / pymecari `prons_pitch` の `analyze`

| 実装 | 初期化 ms | 初回呼び出し ms | p50 ms | p95 ms | p99 ms | 文/秒 | RSS MiB（前→後） | Peak RSS MiB |
|---|---|---|---|---|---|---|---|---|
| pymecari | 817 | 1.3 | 0.516 | 2.692 | 5.185 | 1166 | 20.7 → 63.0 | 114.2 |
| pyopenjtalk | 61 | 0.3 | 0.100 | 0.597 | 1.294 | 5399 | 20.6 → 36.2 | 48.2 |
| pyopenjtalk-plus | 195 | 0.5 | 0.306 | 2.043 | 4.539 | 1718 | 20.6 → 80.8 | 179.2 |

初期化 = import + 辞書/モデル読み込み（pyopenjtalk は辞書のダウンロードを計測前に済ませる。pymecari はキャッシュ済み .bin.xz の展開を含む）。各実装・各タスクを別プロセスで計測。

### 精度評価（3 環境で同じ値）

3 環境（Linux x86_64 / macOS arm64 / Windows x64）で、下の表の値はすべて同じでした。OpenJTalk 系の予測も 3 環境で文ごとに同じでした。

pymecari の予測を文ごとに比べると、違いは 1 文だけでした。

- Windows x64 の `pymecari:prons` は、JSUT の `BASIC5000_2258`（入力 `２１２ー８３６ー１７２５に、指名電話をかけたいんだけど。`）で
  `ニーイチニハチサンロクノイチナナ…` を返しました。Linux x86_64 と macOS arm64 は `ニーイチニノハチサンロクノイチナナ…` でした。
  参照（`ニーイチニハチサンロクイチナナ…`）とはどちらも一致しないので、表の値は変わりません。
- 同じ文の `prons_pitch` の結果は 3 環境で同じでした。ほかの予測ファイル（hard_readings の全システム、JSUT の `prons_pitch`）は 3 環境で文ごとに同じでした。
- 原因: 上流の依存ライブラリ subako_nlp の `EntryDecoder` が関数引数の評価順（仕様では未規定）に依存しており、
  clang-cl（右から左に評価）でビルドした Windows 版だけ、1 語に複数ある辞書エントリの 2 番目以降をずれた位置から読んでいた。
  表に出たのは 1 文だが、生の発音（`sil-s` などを含む）で比べると JSUT と tests/data の 5,359 文中 6〜7 文、数字とダッシュを
  組み合わせた 760 文では 515〜569 文が違っていた。`patches/0005-subako-nlp-entry-decoder-eval-order.patch` で直し、
  修正後は Windows x64・Linux x86_64・macOS arm64 で 5,359 文 × 3 モデルの出力が一致した（[probe の実行 49516968925](https://github.com/ayutaz/pymecari/actions/runs/49516968925)）。
  この表の Windows の値は修正前の測定。Linux / macOS の出力は修正で変わらない。

データセットと利用条件は下の「データセットと利用条件」を参照してください。
JSUT basic5000 のラベル（sarulab-speech/jsut-label、CC-BY-SA 4.0 ほか）は実行時にダウンロードし、このリポジトリには含めません。
hard_readings はこのリポジトリで作った 165 文です（Apache-2.0）。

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

## ローカルでの実測値（開発機の macOS arm64、Apple M4 Max、2026-12-15）

CI とは別に、開発機で `src/` から測った値です（wheel ではない）。精度評価の表の値は CI と同じでした。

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

ローカルで測った精度評価の表は、上の「CI での実測値」の「精度評価（3 環境で同じ値）」と同じ値でした（同じスクリプト、同じモデル models-20261212、同じ jsut-label の固定コミット）。

## 結果を読むときの注意（CI・ローカル共通）

- **学習データとの重複**: 公式 Mecari の学習データは公開されていない。JSUT basic5000 の文は Wikipedia と田中コーパスから取られており、Mecari の学習データと同じ文、または JSUT のラベルそのものを含んでいる可能性を否定できない。JSUT での pymecari の値は、未知の文に対する性能より高く出ている可能性がある。自作の hard_readings で pymecari が OpenJTalk 系を下回っているのは、その裏付けになりうる（ただし文数が少なく、難読語に偏っている）。
- **JSUT の参照も OpenJTalk 由来の書式**: jsut-label の README は「音韻・韻律情報は人手で付けた」と書いている。ただし書式は OpenJTalk のフルコンテキストラベルに合わせてあり、平板と句末核を区別していない（参照 5,000 文に句末核は 0 件）。そのため JSUT では「句末核を平板と同一視」の列が公平な比較になる。「区別」の列では、句末核を出す pymecari の適合率だけが下がる。
- **OpenJTalk 側も平板と句末核を区別できない**: フルコンテキストラベルでは平板の句が F:f2 = 句のモーラ数（句末核と同じ値）になる。そこで F:f2 = F:f1 の句は平板（0）として扱った。OpenJTalk 系の 2 条件の値が同じなのはこのため。
- **参照の誤り**: JSUT の参照には `サンンジュー`（BASIC5000_0376）のような誤記がわずかにある。また e2e_symbol 側のモーラ列は 100 文（2 %）で kana_level2 と一致しない（実際の発話 kana_level3 に合わせたものとみられる）。アクセントの評価ではモーラの整列でこの差を吸収している。
- **長音の書き方**: JSUT の参照には「ムズカシイ」と「マズシー」、「ムコウ」と「ムコー」が混在する。strict の文完全一致はこの表記揺れでも下がる。表記揺れを除いた値は loose の列を見る。
- **hard_readings のアクセント正解は 9 文だけ**（箸・橋・端などの対）。アクセントの比較には使えない。読みの比較が主目的。
- **速度の比較範囲**: (b) の pymecari は結果を Python の dataclass に変換する時間まで含む。pyopenjtalk はラベル文字列のリストを返すところまで。どちらも、利用者がそのまま使える形にするまでの時間。
- **CI の値のぶれ**: GitHub-hosted runner は共有の仮想マシンで、同じラベルでも実行ごとに CPU やほかの負荷が変わりうる。この文書の CI の値は 1 回の実行の値で、繰り返して測ったばらつきは出していない。速度は「どちらが何倍くらい速いか」の目安として使い、小さな差（1.2 倍程度）で優劣を判断しない。
  <!-- TODO(verify): 同じ runner で複数回実行し、ばらつきの幅を載せる。 -->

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
