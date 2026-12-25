# v0.5.0 RC1 品質評価（ITA / JSUT）

実モデルを使った、v0.4.0 公開 wheel と v0.5.0 RC1 作業ツリーのラベル付き評価です。評価器は既存の [`benchmarks/eval_accuracy.py`](../../../benchmarks/eval_accuracy.py) を使用しました。モデル・評価データ・結果 JSON はリポジトリへ追加せず、再現用の私有作業領域 `.cache/v050/remaining-work/` に保存しています。

## 範囲とライセンス

- 評価対象モデル: `prons` と `prons_pitch`。`prons_pitch` は読みとピッチアクセント、`prons` は読みのみです。
- ITA: 424 文。`mmorise/ita-corpus` の固定 commit `994844bcac6925c900fd4ab45beab11b0b9ea7bd`。公開ドメイン。ITA にはアクセント正解ラベルがないため、読み・発音だけを評価しました。
- JSUT: basic5000 の 5,000 文。`sarulab-speech/jsut-label` の固定 commit `1978271ca6212e1ea742da8f149160f5679e8971`。テキスト由来のライセンス（CC-BY-SA 3.0/4.0、CC-BY 2.0）は同リポジトリの `LICENCE.txt` に従います。読みとアクセント句・核のラベルを評価しました。
- strict は既存評価器の厳密なカナ比較、loose は長音表記の差を許容した比較です。アクセントの `distinguish` は句末核を平板と区別し、`odaka_as_heiban` は句末核を平板と同一視します。

## 実行環境と固定物

| | v0.5.0 RC1 | v0.4.0 baseline |
|---|---|---|
| パッケージ | 作業ツリー `0.4.1.dev1+g0c0592e86.d20261224` | `pymecari==0.4.0` のインストール済み wheel |
| Python | CPython 3.12.13 | CPython 3.14.7 |
| OS | Windows 11 10.0.22631 | Windows 11 10.0.22631 |
| ネイティブ | `.cache/v050/windows-native-versioned3/mecari_capi.dll` | v0.4.0 wheel 内の `mecari_capi.dll` |
| モデル release | `models-20261223` | `models-20261217` |
| 物理 CPU | AMD64 Family 25 Model 33（論理 24、RC1 の記録） | baseline JSON の CPU 欄は空欄のため未記録 |

各実行は専用キャッシュへモデルをコピーし、`PYMECARI_NATIVE_LIB` と `PYMECARI_CACHE_DIR` を明示しました。import 時および評価中の暗黙ダウンロードは行っていません。

## 結果

### ITA（424 文、アクセントラベルなし）

| モデル | 版 | strict 文完全一致 | strict モーラ誤り率 | loose 文完全一致 | loose モーラ誤り率 |
|---|---|---:|---:|---:|---:|
| `prons` | v0.5.0 RC1 | 66.75% | 1.83% | 95.75% | 0.21% |
| `prons` | v0.4.0 | 67.22% | 1.81% | 95.75% | 0.21% |
| `prons_pitch` | v0.5.0 RC1 | 66.75% | 1.83% | 95.75% | 0.21% |
| `prons_pitch` | v0.4.0 | 67.22% | 1.81% | 95.75% | 0.21% |

RC1 は v0.4.0 と比較して strict で 2 文が新たに不一致になりました。loose の完全一致率は同じです。差分は次の 2 文で、いずれも新モデルの長音／母音表記差です。

- `EMOTION100_077`: `名前をテョといいます。` — `イイマス` → `イーマス`
- `RECITATION324_238`: `海沿いの旅館は眺めがいい。` — `イイ` → `イー`

ITA の正解にはアクセントがないため、アクセント精度を推定していません。

### JSUT basic5000（5,000 文、アクセントラベル 5,000 文）

| モデル | 版 | strict 文完全一致 | strict モーラ誤り率 | loose 文完全一致 | loose モーラ誤り率 |
|---|---|---:|---:|---:|---:|
| `prons` | v0.5.0 RC1 | 91.74% | 0.40% | 96.38% | 0.23% |
| `prons` | v0.4.0 | 91.80% | 0.40% | 96.44% | 0.22% |
| `prons_pitch` | v0.5.0 RC1 | 91.74% | 0.40% | 96.38% | 0.23% |
| `prons_pitch` | v0.4.0 | 91.80% | 0.40% | 96.44% | 0.22% |

`prons_pitch` のアクセント指標は次のとおりです。

| 対象 | 版 | 句境界 F1 | 核 F1（区別） | 核 F1（句末同一視） | 句単位一致（区別 / 同一視） |
|---|---|---:|---:|---:|---:|
| 全文（5,000） | RC1 | 98.68% | 81.84% | 96.49% | 69.53% / 94.02% |
| 全文（5,000） | v0.4.0 | 98.75% | 81.92% | 96.60% | 69.79% / 94.26% |
| 読み一致（RC1: 4,548 / v0.4.0: 4,552） | RC1 | 99.14% | 81.91% | 97.17% | 69.79% / 95.35% |
| 読み一致（RC1: 4,548 / v0.4.0: 4,552） | v0.4.0 | 99.24% | 81.99% | 97.29% | 70.09% / 95.64% |

strict の全 5,000 文では v0.4.0 の不一致が 410 文、RC1 が 413 文、共通が 404 文です。新たな不一致は 9 文、改善は 6 文でした。旧集計は表示用の先頭 400 件だけを比較していたため、全件の ID で訂正しました。主な新規差分は `日本` の `ニッポン` / `ニホン`、`方` の `ホー` / `カタ` などで、モデル release の変更に由来する出力差として記録します。ラッパーの JSON 欠落や行ずれはこの評価では確認されませんでした。

## 再現手順

評価データはコマンド初回実行時に固定 commit から取得されます。以下は Windows PowerShell の例です。モデルは事前に公式 release から取得し、各コマンドの専用キャッシュへ配置してください。

```powershell
# RC1（作業ツリー）
$env:PYTHONPATH = (Resolve-Path src).Path
$env:PYMECARI_NATIVE_LIB = (Resolve-Path .cache/v050/windows-native-versioned3/mecari_capi.dll).Path
$env:PYMECARI_CACHE_DIR = (Resolve-Path .cache/v050/remaining-work/quality-rc1/cache).Path
& (Resolve-Path .venv/Scripts/python.exe).Path benchmarks/eval_accuracy.py `
  --out .cache/v050/remaining-work/quality-rc1/results `
  --datasets ita,jsut --systems pymecari:prons,pymecari:prons_pitch --no-install

# v0.4.0 wheel baseline（ソースツリーを import しない環境）
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
Remove-Item Env:PYMECARI_NATIVE_LIB -ErrorAction SilentlyContinue
$env:PYMECARI_CACHE_DIR = (Resolve-Path .cache/v050/remaining-work/quality-v040/cache).Path
& (Resolve-Path .cache/release-v040-smoke/Scripts/python.exe).Path benchmarks/eval_accuracy.py `
  --out .cache/v050/remaining-work/quality-v040/results `
  --datasets ita,jsut --systems pymecari:prons,pymecari:prons_pitch --no-install
```

実測 JSON は次の場所にあります。

- RC1: `.cache/v050/remaining-work/quality-rc1/{results,jsut-results}/eval_accuracy.json`
- v0.4.0: `.cache/v050/remaining-work/quality-v040/{results,jsut-results}/eval_accuracy.json`

SHA-256（実行時の証拠）:

- RC1 モデル: `mecari_prons.bin` `f9f5d9151098537258e5b6f6f7287a9bba045c537b25f6841f155aab254cea63`、`mecari_prons_pitch.bin` `68955f7727927082857a9aa70e67cd40dfe916f0de6379a8996146db7a1031b9`
- v0.4.0 モデル: `mecari_prons.bin` `c2593581e9689c17b47ec26eee2016a3fd440689b843eb66187c1b68c5623b71`、`mecari_prons_pitch.bin` `addba190b3e97e6076aa93fbe03a1b392c6181ea09be5232b57dd441b0ec966a`
- RC1 native DLL: `a1ad64ef80e878224119ddc7245d6b171b501580d4ca8e2e9c1c2d4667c18b55`
- v0.4.0 wheel native DLL: `8e523f11494c10009a7fb9e7b53d95843447ab0bda2f2dfdb74bc3b8b2f39183`

## 判定と限界

- この測定範囲では、RC1 は v0.4.0 と比べて JSUT の読み・アクセント指標がわずかに低下し、ITA strict でもわずかな低下がありました。したがって「精度退行なし」とは判定しません。
- 一方、loose ITA 完全一致率は同じで、JSUT のモーラ誤り率は表示丸めでは同じです。差分は `models-20261223` と `models-20261217` のモデル更新を含むため、ラッパー退行とモデル意図差をこの評価だけで完全分離できません。
- Python 版が RC1 3.12.13、baseline 3.14.7 で一致していません。これは精度値への通常の影響は小さいと考えられますが、厳密なリリースゲートの同一環境比較ではありません。Windows 11 の同一ホストで実行しました。
- これはラベル付き品質評価であり、速度、メモリ、100 万件級の安定性、5 モデル全体、Google 公式 CLI との意味一致を代替しません。それらは対応する監査・比較記録で別に判定してください。

## 同一モデルバイトによる切り分け

モデル更新と native/wrapper の差を分離するため、`Analyzer(model, model_path=..., offline=True)` で旧 `.bin` と新 `.bin` を明示し、RC1 native と v0.4.0 wheel native の両方で実行しました。旧モデルを使った RC1 の結果は v0.4.0 baseline と一致し、新モデルを使った v0.4.0 native の結果は RC1 の結果と一致しました。したがって、この測定範囲の差は native ABI や Python wrapper ではなくモデルバイトの差として再現されます。

### 変更行の集計

- ITA: 出力が変わったのは 2/424 行で、2 行とも旧ラベル正解 → 新モデル不一致（`EMOTION100_077`, `RECITATION324_238`）。いずれも `イイ` と `イー` の長音実現差です。
- JSUT: 出力が変わったのは 30/5,000 行。旧正解 → 新不一致 9 行、旧不一致 → 新正解 6 行、両方不一致の出力変更 15 行、両方正解 4,581 行でした。strict 完全一致は 4,590 → 4,587 行（91.80% → 91.74%）です。
- JSUT の正解状態が変わった 15 行は、`日本`（ニッポン / ニホン）、`方`、`いう`、`行く`、`孔`、`麦の穂`、`誤って`、`清澄度`、`修験者`、`八ヶ条`、`下`、`描かれ` の語・文脈依存の読み分けです。行 ID と状態の全一覧は [`quality-crosscheck-20261225.json`](quality-crosscheck-20261225.json) に記録しています。コーパス本文・正解全文は再配布していません。

機械可読な同一モデル比較の結果、RC1 の精度値を「wrapper の退行」とは分類しません。ただし、新しい `models-20261223` を採用した場合のラベル精度は旧モデルと完全一致せず、上記の測定値をリリース記録として維持します。
