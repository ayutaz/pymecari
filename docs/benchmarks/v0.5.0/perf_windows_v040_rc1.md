# Windows x64: v0.4.0 と 0.5.0rc1 の比較

実施: 2026-12-25 JST（raw JSON: `2026-12-24T16:36:47Z`）

## 条件

- Windows 11 `10.0.22631` / AMD64
- CPython 3.12.7 x64（両環境で同一）
- v0.4.0: PyPI `pymecari==0.4.0`、native upstream `00416d6d72baf77b68d848cb88bb68dd93cab6fe`
- RC1: `pymecari-0.5.0rc1-py3-none-win_amd64.whl`、native upstream `e6e47b6bf48fe26dff37d8eb224374674626a676`
- RC1 wheel SHA-256: `0FD786B138C74F6F80C5E812D32B836A821341676A309CBBA074969D8D22E654`
- 同一の `models-20261223/mecari_prons_pitch.bin` を両方の `Analyzer(model_path=...)` に明示指定。SHA-256: `68955f7727927082857a9aa70e67cd40dfe916f0de6379a8996146db7a1031b9`
- 16 固定日本語文を 8 回反復した 128 行。3 outer repeats、warm は各プロセスで 4 inner samples。
- 各 outer repeat で v0.4.0/RC1 の実行順を反転。
- `cold`: 新規プロセスの `Analyzer` 構築から最初の `analyze` まで。
- `warm`: 構築後に 1 回ウォームアップし、`analyze_iter` だけを計測。
- `pron`: `output="pron"`（選択出力）。`full`: `output="result"`（完全 `AnalysisResult` 構築）。
- RSS は Windows `GetProcessMemoryInfo` の peak working set と開始時の差。PSS/USS ではない。

## 結果

`seconds` は 128 行処理の中央値。`RC1 vs v0.4.0` は RC1 の速度変化で、負数は RC1 が遅いことを示す。

| case | v0.4.0 sec | RC1 sec | RC1 vs v0.4.0 | v0.4.0 rows/s | RC1 rows/s | v0.4.0 RSS MiB | RC1 RSS MiB | 出力 |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| cold | 0.133593 | 0.167806 | -20.4% | - | - | 29.3 | 27.7 | 一致 |
| warm pron / 1 | 0.282380 | 0.262733 | +7.5% | 453.3 | 487.2 | 37.2 | 32.3 | 一致 |
| warm full / 1 | 0.206338 | 0.312010 | -33.9% | 620.3 | 410.2 | 47.5 | 42.7 | 一致 |
| warm pron / 4 | 0.065660 | 0.081397 | -19.3% | 1,949.4 | 1,572.5 | 38.3 | 33.3 | 一致 |
| warm full / 4 | 0.092092 | 0.093002 | -1.0% | 1,389.9 | 1,376.3 | 49.3 | 43.4 | 一致 |
| warm pron / 8 | 0.036347 | 0.045956 | -20.9% | 3,521.6 | 2,785.3 | 40.1 | 35.8 | 一致 |
| warm full / 8 | 0.051980 | 0.072628 | -28.4% | 2,462.5 | 1,762.4 | 51.1 | 46.0 | 一致 |

意味的出力 SHA-256 は全ケースで v0.4.0/RC1 が一致した（`model` の版/path メタデータは除外）。

## 判定と制限

- この測定では RC1 の RSS は全ケースで約 1.6〜5.9 MiB 少ない。
- 速度は RC1 が一貫して速いとは言えない。`warm pron / 1` のみ中央値で +7.5% だが、他は -1.0〜-33.9%。
- warm の outer-repeat 範囲も広く（例: `warm full / 1` v0.4.0 `0.197942–0.233527 s`、RC1 `0.231307–0.337087 s`）、共有ホストの scheduler 等の影響を含む。性能改善の根拠にはせず、RC1 の速度ゲートは未達/未確定として扱う。
- 同一モデル・同一入力で全件の意味出力が一致したため、今回の比較で推論互換性の差異は検出されなかった。

## 再実行

モデル、venv のパスは実行環境に合わせて置き換える。スクリプトはホスト名・絶対パスを JSON に保存しない。

```powershell
$model = (Resolve-Path '.../models/models-20261223/mecari_prons_pitch.bin').Path
python benchmarks/bench_windows_v040_rc1.py --orchestrate --model $model `
  --v040-python (Resolve-Path '.../windows-v040-venv312/Scripts/python.exe').Path `
  --rc-python (Resolve-Path '.../windows-wheel-versioned-venv312-20261225-005946/Scripts/python.exe').Path `
  --repeats 3 --inner-repeats 4 `
  --out docs/benchmarks/v0.5.0/perf_windows_v040_rc1.json
```

raw 計測値: [`perf_windows_v040_rc1.json`](perf_windows_v040_rc1.json)
再現スクリプト: [`bench_windows_v040_rc1.py`](../../../benchmarks/bench_windows_v040_rc1.py)

## 追加調査: PDEP と低負荷 CPU 時間

DLL の逆アセンブルでは v0.4.0 に PDEP が 11 箇所、RC1 に 0 箇所あった。固定 Gloop の `nthbit.h` は `__BMI2__` と `__builtin_elementwise_pdep` がある場合だけ PDEP 経路をコンパイルし、`nthbit.cc` の `SupportsBmi2()` と AMD Naples/Rome 除外で実行時にもガードする。RC1 の Windows `.bazelrc` は `GLOOP_PORTABLE_BUILD` を設定するが `-mbmi2` は設定しないため、clang-cl では `__BMI2__` が定義されず `NthbitSlow` のみが DLL に入る。v0.4.0 の DLL は同じ Windows x64 環境でも PDEP を含むビルドだった。

1論理 CPU に各子プロセスを固定し、同じモデル・256行・5 outer repeats（各4 inner samples）で CPU 時間も取得した結果:

| output | v0.4.0 wall / CPU | RC1 wall / CPU | RC1 スループット差（旧秒数 / 新秒数 − 1） | semantic output |
|---|---:|---:|---:|---|
| pron | 0.484088 / 0.445313 s | 0.621073 / 0.585938 s | -22.1% | 一致 |
| full | 0.649846 / 0.585938 s | 0.753354 / 0.679688 s | -13.7% | 一致 |

CPU 時間でも同じ方向の差が出たため、通常計測の差は scheduler だけでは説明しにくく、PDEP 経路の有無は原因候補の一つ。ただし、PDEP を有効にした TEST-only DLL は、隔離 Bazel の Bzlmod 解析が実用時間内に完了せず生成できなかった。従って `-mbmi2` を配布 wheel に追加せず、今回の調査は「有力な原因の特定」までとする。低負荷 raw データと命令数は [`perf_windows_dispatch.json`](perf_windows_dispatch.json)、再現スクリプトは [`bench_windows_dispatch.py`](../../../benchmarks/bench_windows_dispatch.py) に保存した。
