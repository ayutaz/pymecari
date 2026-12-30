# 発音の追加学習（0.6）

`pymecari train` は手元の訂正を使い、`prons_pitch` の派生モデルを新しいディレクトリに作ります。
推論の標準モデルは変更しません。学習用ツールを実行できるのは Linux x86_64 と WSL2 の Linux x86_64 です。
[Linux CI と WSL2 での検証記録](audit/v060.md)と[公開条件](design/v0.6.0-plan.md)を参照してください。
対象は発音です。アクセントの追加学習は含みません。

## 動作確認した環境と必要なライブラリ

[PR #117 の検証記録](audit/v060.md#pr-117)では Ubuntu 24.04 x86_64 と
WSL2 上の Ubuntu 24.04 x86_64 で確認しました。キットは glibc 環境用です。
推論用 wheel とは別に、動的ローダー `/lib64/ld-linux-x86-64.so.2`、
libc、libm、libpthread、libgcc_s、libstdc++ が必要です。学習ツールは libdl も使います。
Alpine などの musl 環境は対象外です。

| 実行ファイル | GLIBC | GLIBCXX | CXXABI |
|---|---|---|---|
| mecari_train_main | 2.27 | 3.4.21 | 1.3.11 |
| quantize_model_main | 2.17 | 3.4.21 | 1.3.9 |

表は PR 版の ELF を GNU readelf で確認した各シンボルの最大要求版です。
古いディストリビューションの動作下限は未確認です。ライブラリが見つからない場合は
確認済みの Ubuntu 環境で、同じ版のキットと wheel を使用してください。
<!-- TODO(verify): タグ対象と同じキットで各シンボル要件と導入を再確認する。 -->

## 入力

権利を確認した UTF-8 JSONL に、1 文につき人が確認した訂正を 1 件記録します。
`train.jsonl` の例を示します。

```json
{"id":"t1","text":"目下の問題を解く。","start":0,"end":2,"surface":"目下","pron":"もっか","approved":true,"reason":"現在の意味"}
```

`dev.jsonl` には学習に使わない別の例を入れます。

```json
{"id":"d1","text":"目下の問題を整理する。","start":0,"end":2,"surface":"目下","pron":"もっか","approved":true,"reason":"現在の意味"}
```

`start` と `end` は Python の文字位置です。原文と範囲が一致し、発音がひらがなであることを検査します。
`accent_type` は省略または null にします。前後の文を学習に使います。文脈辞書の `left` と `right` は学習時の制約になりません。
制御文字、注釈用の記号 `{}()[]<>#`、バックスラッシュ、行頭・末尾の空白は使えません。
同じ ID または同一文が学習・検証・任意の保留集合内で重複すると失敗します。類似文の重複は作成者が別途確認します。

```sh
pymecari train --train train.jsonl --dev dev.jsonl --check
```

`--check` はデータの形式と重複だけを検査します。任意の `--holdout held.jsonl` は同じ形式で、重複検査だけに使います。
モデルのダウンロードや学習は起きません。上の短い例は入力確認用です。

## アーカイブからの導入と再現

0.6 の推論パッケージ、サンプル、学習キットの版をそろえます。0.5.1 では実行できません。
公開版では [GitHub Releases](https://github.com/ayutaz/pymecari/releases) の同じ版から
ソース、下記のアーカイブと `.sha256` を取得します。公開前の検証では同一コミットの
CI 成果物 `training-kit-linux-x86_64` と `wheel-linux-x86_64` を使います。
アーカイブと照合値を空のディレクトリに置きます。
利用者側での学習には Bazel は不要です。モデルは含まれません。

```sh
sha256sum -c pymecari-training-linux-x86_64.tar.gz.sha256
tar -xzf pymecari-training-linux-x86_64.tar.gz
export KIT="$PWD/pymecari-training"
```

サンプルを含むソースのルートへ移動します。辞書の訂正履歴からは
[確認済みの行](DATASET_PREPROCESSING.md)を上記の形式で書き出し、
同じ文が両方に入らないよう学習用と検証用に分けます。以下は自作の例です。

```sh
data=benchmarks/data
pymecari download prons_pitch
export PYMECARI_OFFLINE=1
pymecari train --check --train "$data/adaptation_train.jsonl" --dev "$data/adaptation_dev.jsonl"
pymecari train --tools "$KIT" --train "$data/adaptation_train.jsonl" \
  --dev "$data/adaptation_dev.jsonl" --output my-run --arow-r 200 --keep-unquantized
base=$(python -c 'from pymecari import Analyzer
with Analyzer("prons_pitch", offline=True) as a:
    print(a.model_info.path)')
python benchmarks/eval_adaptation.py --base "$base" --candidate my-run/candidate.bin \
  --unquantized my-run/unquantized.bin --context-dict "$data/adaptation.context.json" \
  --regression tests/data/golden/prons_pitch.jsonl > comparison.json
```

`comparison.json` の `matches` は対象の読みの一致数、`changed_controls` は対照の変更 ID、
`regression` は一般文での標準モデルとの差です。`quantization` と
`quantization_regression` は量子化の前後だけを比較します。句の比較には文字範囲、
発音、核を使います。核が不明な場合と平板を区別します。変更件数は誤読件数とは限りません。

## 開発者向けのキット作成

[ビルド手順](BUILDING.md)に従って Mecari の固定版を準備します。Bazel 出力は信頼できる手元のソースから作ってください。

```sh
python scripts/build_native.py --prepare-only
(cd build/ws && bazelisk build --config=opt //mecari:mecari_train_main //mecari/tools:quantize_model_main)
mkdir -p .cache
python scripts/prepare_training_tools.py --workspace build/ws --output .cache/train-kit \
  --archive .cache/pymecari-training-linux-x86_64.tar.gz
pymecari download prons_pitch
PYMECARI_OFFLINE=1 pymecari train --train train.jsonl --dev dev.jsonl \
  --tools .cache/train-kit --output .cache/my-run --epochs 10
```

`--tools` の実行ファイルは利用者の権限で動きます。取得元が信頼できることを確認してください。
ツール一覧と SHA-256 の照合はファイルの取り違えを検出します。第三者が提供したツールの真正性は保証しません。
`--epochs` は 1〜100、既定は 10。検証用データは学習ツールのモデル選択に使われるため、最終評価と分けます。
`--arow-r`（既定 5）、`--arow-c`（0.0001）、`--margin-bonus`（0.25）は
それぞれ 1e-8〜1e4 の有限値を受け付けます。例の 200 はこのデータ用の設定です。

出力は新規ディレクトリの `candidate.bin`（fixed8）と `report.json` です。
`--keep-unquantized` を指定した場合だけ `unquantized.bin` も残ります。
標準出力とレポートは同じ JSON オブジェクト（`pymecari-training-v1`）です。
`inputs` は元の JSONL、`train_sha256` と `dev_sha256` は変換後の注釈の SHA-256 です。
`tools`、`base_sha256`、`unquantized_sha256`、`sha256` は順にツール、標準モデル、
量子化前、量子化後を識別します。`optimizer` に設定、`changed_ids` と `phrase_changed_ids` に
標準モデルから変わった検証文の ID を保存します。`quantization_` 付きの同名キーは量子化だけの差です。
ID に個人情報を含めないでください。
処理中は一時ファイルに本文を含みます。異常終了後は出力先を確認し、新しい名前でやり直してください。
終了コードは成功 0、入力や実行の失敗 1、引数エラー 2、割り込み 130、SIGTERM 143 です。

```python
from pymecari import Analyzer

with Analyzer("prons_pitch", model_path="my-run/candidate.bin") as custom:
    print(custom.pronunciation("目下の問題"))
```

モデルを別環境へ移すときは両ファイルを保持してハッシュを確認します。
`model_path` を省くと標準モデルに戻ります。候補は既定で有効になりません。
[比較方法](design/v0.6.0-uptraining.md)に従って対象外の文も調べてから採否を決めます。
[第2回の評価](benchmarks/v0.6.0.md)では指定の読みと対照の条件を満たしました。一般文では対象外の出力も変わりました。
この評価は「目下」「人気」の別の文脈での読み分けに限ります。
未知語やアクセントの精度向上を示すものではありません。

## 固定した評価の再現

通常の比較には上記の開発用コマンドを使用します。第2回の結果を再現する場合に限り、
同じ比較に `--release-check --second-holdout` を追加します。
候補の隣の `report.json`、学習・検証 JSONL、設定、標準・量子化前・量子化後モデル、
文脈辞書、回帰集合、評価集合を固定記録と照合します。不一致があると採点前に停止します。
モデルの再調整には新しい独立評価集合が必要です。
