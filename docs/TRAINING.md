# 発音の追加学習（0.6 開発版）

`pymecari train` は手元の訂正を使い、`prons_pitch` の派生モデルを新しいディレクトリに作ります。
推論の標準モデルは変更しません。学習用ツールを実行できるのは Linux x86_64 と WSL2 の Linux x86_64 です。
現在はローカル検証段階です。配布用の学習キットと正式サポートの判定は[公開条件](design/v0.6.0-plan.md)に従います。
対象は発音です。アクセントの追加学習は含みません。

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
制御文字、注釈用の角括弧や波括弧、バックスラッシュ、行頭・末尾の空白は使えません。
同じ ID または同一文が学習・検証・任意の保留集合内で重複すると失敗します。類似文の重複は作成者が別途確認します。

```sh
pymecari train --train train.jsonl --dev dev.jsonl --check
```

`--check` はデータの形式と重複だけを検査します。任意の `--holdout held.jsonl` は同じ形式で、重複検査だけに使います。
モデルのダウンロードや学習は起きません。上の短い例は入力確認用です。

## ローカルでの構築と実行

[ビルド手順](BUILDING.md)に従って Mecari の固定版を準備します。Bazel 出力は信頼できる手元のソースから作ってください。

```sh
python scripts/build_native.py --prepare-only
(cd build/ws && bazelisk build --config=opt //mecari:mecari_train_main //mecari/tools:quantize_model_main)
python scripts/prepare_training_tools.py --workspace build/ws --output .cache/train-kit
pymecari download prons_pitch
PYMECARI_OFFLINE=1 pymecari train --train train.jsonl --dev dev.jsonl \
  --tools .cache/train-kit --output .cache/my-run --epochs 10
```

`--tools` の実行ファイルは利用者の権限で動きます。取得元が信頼できることを確認してください。
ツール一覧と SHA-256 の照合はファイルの取り違えを検出します。第三者が提供したツールの真正性は保証しません。
`--epochs` は 1〜100、既定は 10。検証用データは学習ツールのモデル選択に使われるため、最終評価と分けます。

出力は新規ディレクトリの `candidate.bin`（fixed8）と `report.json` です。
レポートに含むのはツール・入力・モデルのハッシュ、設定、検証文で発音が変化した ID です。ID に個人情報を含めないでください。
処理中は一時ファイルに本文を含みます。異常終了後は出力先を確認し、新しい名前でやり直してください。
終了コードは成功 0、入力や実行の失敗 1、引数エラー 2、割り込み 130、SIGTERM 143 です。

```python
from pymecari import Analyzer

with Analyzer("prons_pitch", model_path=".cache/my-run/candidate.bin") as custom:
    print(custom.pronunciation("目下の問題"))
```

モデルを別環境へ移すときは両ファイルを保持してハッシュを確認します。
`model_path` を省くと標準モデルに戻ります。候補は既定で有効になりません。
[比較方法](design/v0.6.0-uptraining.md)に従って対象外の文も調べてから採否を決めます。
[今回の評価](audit/v060.md)では対象外の出力が変わり、候補は公開条件を満たしませんでした。
