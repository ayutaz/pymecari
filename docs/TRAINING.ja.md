# 発音の追加学習（0.7）

`pymecari train` は手元の訂正を使い、指定したモデル（既定は `prons_pitch`）の派生モデルを新しいディレクトリに作ります。
推論の標準モデルは変更しません。学習用ツールを実行できるのは Linux x86_64（WSL2 を含む）と Linux aarch64 です。
[0.7 開発版の試験記録](audit/v070.md)と[公開条件](design/v0.7.0-plan.md)を参照してください。
0.7の開発版では、Linuxの両環境で学習と再読み込みを確認しました。
<!-- TODO(verify): 公開用の学習キットとwheelでも確認する。 -->
既定は読み・発音の追加学習です。アクセントも学習する場合は、後述のピッチ付きモデルと注釈を使います。

## アクセントの変化を調べる

学習後に `pymecari readings report my-run/report.json` を実行します。
開発用の文（dev）と最終評価用の文（holdout）で、学習前から量子化前まで（training）、
学習前から8ビット化後まで（overall）、量子化だけ（quantization）の差を確認できます。

| 項目 | 数える文 |
|---|---|
| Boundary | アクセント句が始まる位置か終わる位置が変わった文 |
| Nucleus | 位置と発音が同じ句で、核の位置や平板の判定が変わった文 |
| Nucleus only | 文全体の発音と全句の位置・発音が同じで、核だけが変わった文 |
| Availability | 位置と発音が同じ句で、核の情報の有無が変わった文。平板の0は情報あり |

変更は1文につき各項目で1回数えます。別の句で境界と核が変わることもあるため、
各項目は合算できません。outside は訓練データの対象表記を一つも含まない文です。
部分文字列で判定するので、未知語の評価とは異なります。

正解を付けた箇所は1か所ずつ採点します。核の改善と悪化を判定するのは、
両モデルの発音と句の範囲が正解に一致し、核を比較できた箇所だけです。
判定できなかった件数（Unscored）も確認してください。

### 正解付きの文章で比べる

リポジトリを取得し、`JSUT` に [jsut-labelの固定版](https://github.com/sarulab-speech/jsut-label/tree/1978271ca6212e1ea742da8f149160f5679e8971)
のディレクトリを指定します。入力2ファイルのハッシュを照合し、オフラインで実行します。

```bash
python benchmarks/eval_accent_changes.py --train train.jsonl \
  --candidate my-run/candidate.bin --jsut-dir "$JSUT" > accent.json
```

既定では保存済みの標準モデル `prons_pitch` と比べます。核の学習だけの効果を見るには、
同じ条件で核の注釈を外して学習した候補を `--base pronunciation-only/candidate.bin` で渡します。
正解のない文では `--jsut-dir "$JSUT"` を `--regression rows.jsonl` に置き換えます。
各行に一意の文字列 `id` と `text` が必要です。出力に残るIDには原文や個人情報を使わないでください。
[実際の検証結果](benchmarks/v0.7.0.md#accent-training-comparison)では、学習した語で核が改善しても、別の文で悪化する例がありました。

## 動作確認した環境と必要なライブラリ

[正式版の検証記録](audit/v060.md#pr-117)では Ubuntu 24.04 x86_64・aarch64 と
WSL2 上の Ubuntu 24.04 x86_64 で確認しました。キットは glibc 環境用です。
x86_64 では推論用 wheel とは別に、動的ローダー `/lib64/ld-linux-x86-64.so.2`、
libc、libm、libpthread、libgcc_s、libstdc++ が必要です。学習ツールは libdl も使います。
Alpine などの musl 環境は対象外です。

| 実行ファイル | GLIBC | GLIBCXX | CXXABI |
|---|---|---|---|
| mecari_train_main | 2.27 | 3.4.21 | 1.3.11 |
| quantize_model_main | 2.17 | 3.4.21 | 1.3.9 |

[Linux ARM64 用のキット](https://github.com/ayutaz/pymecari/actions/runs/53086910439/job/164405532327)は Ubuntu 24.04 ARM64、CPython 3.12.16 でオフライン学習を確認しました。
ローダーは `/lib/ld-linux-aarch64.so.1` です。学習と量子化の両方に GLIBC 2.38 と GLIBCXX 3.4.31 が必要です。
CXXABI は学習が 1.3.11、量子化が 1.3.9 です。以下の手順ではアーカイブ、チェックサム、wheel の `x86_64` を `aarch64` に読み替えます。

表は 0.6.0 で配布した x86_64 版の実行ファイルが要求するシンボルの最大バージョンです。
古いディストリビューションの動作下限は未確認です。ライブラリが見つからない場合は
確認済みの Ubuntu 環境で、同じ版のキットと wheel を使用してください。

## 入力

権利を確認した JSONL、CSV、TSV、Parquet に、1 文につき人が確認した訂正を 1 件記録します。テキストファイルは UTF-8 です。
`readings page` の承認済み JSONL を使えます。同じ文に複数の訂正があれば、範囲ごとに一行ずつ記録します。CSV・TSV は JSONL と同名のヘッダーを用意し、`approved` は小文字の `true`、`start` と `end` は整数で指定します。Parquet は pyarrow が必要です。核を含むときは `--train-accent` を指定します。

`train.jsonl` の例を示します。

```json
{"id":"t1","text":"目下の問題を解く。","start":0,"end":2,"surface":"目下","pron":"もっか","approved":true,"reason":"現在の意味"}
```

`dev.jsonl` には学習に使わない別の例を入れます。

```json
{"id":"d1","text":"目下の問題を整理する。","start":0,"end":2,"surface":"目下","pron":"もっか","approved":true,"reason":"現在の意味"}
```

`start` と `end` は Python の文字位置です。原文と範囲が一致し、発音がひらがなであることを検査します。
通常は `accent_type` を省略するか null にします。前後の文を学習に使います。文脈辞書の `left` と `right` は学習時の制約になりません。
制御文字、注釈用の記号 `{}()[]<>#`、バックスラッシュ、行頭・末尾の空白は使えません。
同じ文の訂正は集合を分けずに入れます。例えば上の学習例に次の行を追加すると、一文の中で「目下」と「問題」を同時に指定できます。

```json
{"id":"t1","text":"目下の問題を解く。","start":3,"end":5,"surface":"問題","pron":"もんだい","approved":true,"reason":"読みの確認"}
```

範囲の重なり、別の文での ID の再利用、集合をまたぐ ID または文の重複はエラーです。
同じ文で ID を共有した場合、`load_examples` と評価結果は `t1@0-2`、`t1@3-5` のように範囲を付けて識別します。
`split_examples` に直接渡す場合も訂正ごとに固有の ID を使います。文ごとにまとめて分割されます。
レポートの `train`、`dev`、`holdout` は訂正数、`sentences` は各集合の文数です。
類似文の重複は作成者が別途確認します。

```sh
pymecari train --train train.jsonl --dev dev.jsonl --check
```

`--check` はデータの形式と重複だけを検査します。`--holdout held.jsonl` は同じ形式で指定します。`--check` では重複検査、実際の学習時には学習後の独立評価に使います。
モデルのダウンロードや学習は起きません。上の短い例は入力確認用です。

### 独立したユーザー辞書

学習データに含まれない読みを学習器の辞書へ追加する場合は、`--user-dictionary`
で UTF-8 の TSV または CSV を指定します。各行は表記と発音の2列で、発音は
ひらがなです。学習用辞書は上流の `dictionary.ltsv` 形式に合わせるため、
`accent_type` 付きの行は受け付けません。重複した表記や、承認済み学習データと
異なる発音の衝突は、学習前と `--check` の両方でエラーになります。同じ表記と
発音が学習データと追加辞書の両方にある場合は1件に統合します。

```sh
pymecari train --check --train train.jsonl --dev dev.jsonl \
  --user-dictionary user-dictionary.tsv
pymecari train --train train.jsonl --dev dev.jsonl \
  --user-dictionary user-dictionary.tsv --tools "$KIT" --output user-run
```

レポートには辞書ファイルの SHA-256、エントリ数、dev と holdout で表記が一致した件数を記録します。評価時は重なりを確認してください。辞書の内容は
入力データとは別に管理し、学習結果の `report.json` に文や表記そのものは保存しません。
学習用辞書は学習器の補助入力で、推論時に自動適用される `UserDictionary` ではありません。

### 合成データによる再現可能な演習

学習キットの動作確認だけを行う場合は、評価文を流用せずに合成した入力を
`benchmarks/bench_training_exercise.py` で作れます。`--size` は全件数で、対応する
値は 100、1,000、10,000 です。学習・開発・holdout は異なる生成番号から作られるため、
holdout は学習に渡されません。入力と生成条件の SHA-256 は
`exercise_inputs.json` に保存されます。

```sh
python benchmarks/bench_training_exercise.py --size 100 \
  --output .cache/training-exercise
python benchmarks/bench_training_exercise.py --size 100 --run \
  --kit "$KIT" --probe-continuation --probe-pitch-only \
  --output .cache/training-exercise
```

`--run` は Linux/WSL の学習キットを呼び出し、候補の再読込、非量子化/8ビット版の
SHA-256、各段階の経過時間・子プロセスのピーク RSS（Linux では `/usr/bin/time -v`）、holdout 件数を
`exercise_report.json` に記録します。継続学習は base の非量子化モデルを親にし、pitch-only は
独立したアクセント付き `.mcorpus` を使います。これは再現性と資源見積りの演習であり、
精度の採用判定や固定評価の代わりにはなりません。継続学習と pitch-only の親には、
量子化前の `unquantized.bin` を使います（fixed8 の `candidate.bin` は推論用です）。

現行の上流学習器は一つの `.mcorpus` を完全に作ってから実行するため、10,000 件でも
入力をストリーミングするとは主張しません。大規模実行ではレポートのピーク RSS と
ディスク使用量を確認し、必要ならクラウド/WSL の容量を先に確保してください。

### 継続学習と学習対象の選択

`--initial-model PATH` を指定すると、公式モデルの代わりに互換性のある
手元の Mecari `.bin` を親モデルとして使います。親ファイルは読み取り専用で、
出力の `candidate.bin` に上書きされません。レポートには親モデルの SHA-256、
入力データ、学習キットの上流版、実行環境が `lineage` として保存されます。
モデルの種類は `--model` で明示してください。異なる種類のモデルを渡した場合は
読み込み時に拒否されます。

既定では読み・発音の経路を学習します。`--train-accent` を付けるとピッチ付き
モデルのアクセントも同時に学習します。アクセントだけを継続する場合は、上流が
生成した `.mcorpus` を用意して次のように指定します。

```sh
pymecari train --model prons_pitch --initial-model parent.bin \
  --no-train-best-path --train-accent \
  --accent-only-train accent-train.mcorpus \
  --accent-only-dev accent-dev.mcorpus \
  --train train.jsonl --dev dev.jsonl --tools "$KIT" --output accent-run
```

`--allow-uptraining-alignment-failures` は、継続学習時に整列できない注釈を
警告として残す明示的な救済策です。既定では整列失敗で停止します。`--best-tolerant-epochs`
と `--lattice-builder-threads` で早期停止とラティス構築の並列数を指定できます。
`holdout` を渡した実行では、holdout は学習器へ渡さず、学習前・非量子化後・量子化後の
スコアを `report.json` の `holdout_scores` に保存します。

## アーカイブからの導入と再現

推論パッケージは `pymecari==0.6.0` を使います。[GitHub Release v0.6.0](https://github.com/ayutaz/pymecari/releases/tag/v0.6.0)
から同じ版のサンプルを含むソースを取得します。学習に Bazel は不要です。モデルは別途取得してください。

初回にキットを自動で取得するには `--tools "$KIT"` の代わりに `--auto-tools` を指定します。
アーカイブのサイズと SHA-256 をパッケージ内の固定値および同梱の照合値と比較し、キャッシュ再利用時も展開済みファイルを照合します。
`PYMECARI_OFFLINE=1` ではモデルとキットをあらかじめ取得してください。

手動で導入する場合は、上記のリリースから使用する CPU のアーカイブと `.sha256` を空のディレクトリに保存します。以下は x86_64 の例です。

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
`inputs` は元の入力ファイル、`train_sha256` と `dev_sha256` は変換後の注釈の SHA-256 です。
`tools`、`base_sha256`、`unquantized_sha256`、`sha256` は順にツール、標準モデル、
量子化前、量子化後を識別します。`optimizer` に設定、`changed_ids` と `phrase_changed_ids` に
標準モデルから変わった検証文の ID を保存します。`quantization_` 付きの同名キーは量子化だけの差です。
`lineage` には親モデルと学習キットの上流版、`environment` には pymecari・Python・OS・CPU、
`seed` には固定版学習器の既定 seed（`std::mt19937_64::default_seed`）を保存します。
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

## Python API

入力の形式確認と、学習・検証・保留集合に似た文が含まれていないかの確認は、
モデルや学習キットなしで実行できます。

```python
from pymecari.training import validate_training_data

checked = validate_training_data(
    "train.jsonl", "dev.jsonl", "holdout.jsonl", near_duplicate_threshold=0.9
)
for pair in checked.near_duplicates:
    print(pair.left_id, pair.right_id, pair.ratio)
```

近似重複は採否を自動決定しません。文脈が異なる正当な例もあるため、表示された組を人が確認します。
採用判定の補助には `adoption_decision(report, required_ids=..., protected_ids=...)` を使えます。
戻り値の `accepted` が `True` でも、一般文の発音・アクセント変化を別に確認してください。

`required_ids` は発音または句の変更を求める検証 ID、`protected_ids` は変化を避ける検証 ID です。
`expected_ids` は変更の有無を問わず、正解との一致を要求します。新しいレポートでは `required_ids` も正解を確認します。
原文範囲がトークンと一致しない場合や、注釈付きの句境界・アクセント核が一致しない場合は不採用です。
採点情報がない旧レポートでは `required_ids` は変更のみを確認します。正解を必須にする場合は `expected_ids` を明示してください。
`pymecari readings report my-python-run/report.json` で、検証文に対する改善・悪化・量子化の影響を表示できます。

`--model` または Python の `model` で `readings`、`readings_pitch`、`prons`、`prons_pitch`、`tenji` を選びます。
`tenji` は点字用のかなが対象です。分かち書きモデルは学習しません。
`--train-accent` または `train_accent=True` は `readings_pitch` と `prons_pitch` だけで使えます。
訓練と検証に各1件以上、`accent_type` に平板の 0 または核のモーラ位置を指定してください。
読みと同時に学習します。下記の小規模比較と、従来の `prons_pitch` の固定評価は別の試験です。

```python
from pymecari.training import train

report = train(
    train="train.jsonl", dev="dev.jsonl", model="prons_pitch",
    tools="pymecari-training", output="my-python-run", offline=True,
)
print(report["sha256"], report["changed_ids"])
```

## 固定した評価の再現

通常の比較には上記の開発用コマンドを使用します。第2回の結果を再現する場合に限り、
同じ比較に `--release-check --second-holdout` を追加します。
候補の隣の `report.json`、学習・検証ファイル、設定、標準・量子化前・量子化後モデル、
文脈辞書、回帰集合、評価集合を固定記録と照合します。不一致があると採点前に停止します。
Linux aarch64 では量子化前のバイナリだけが x86_64 と異なるため、
[同一設定で2回再現した記録](https://github.com/ayutaz/pymecari/actions/runs/52891539742)に基づき
CPU ごとに SHA-256 を固定します。8ビット版と評価結果は両環境で同じものを要求します。
モデルの再調整には新しい独立評価集合が必要です。

## 学習モデルの切り替え

```bash
pymecari readings register local-models first my-python-run
pymecari readings list local-models
pymecari readings activate local-models first
pymecari readings scan samples.jsonl draft.context.json check.jsonl --registry local-models
pymecari readings restore local-models
pymecari readings remove local-models first
```

登録時と使用時に候補のハッシュを確認します。信頼できる学習結果だけを登録してください。登録簿には絶対パスを保存するため、共有しないでください。
`remove` は登録だけを削除します。別の候補も登録すれば `pymecari readings compare local-models first second "確認文"` で比較できます。
選択が有効なのは `--registry` を指定した処理と `pymecari.registry.ModelRegistry("local-models").analyzer()` です。
その解析器の `analyze_with(text, dictionary=rules)` で辞書を併用できます。

## 5モデルの小規模比較

[評価用データを固定したコミット](https://github.com/ayutaz/pymecari/commit/8363252)と
[実行結果](https://github.com/ayutaz/pymecari/actions/runs/52886918773/job/163731961209)。
Ubuntu 24.04 x86_64、CPython 3.12.16、CPU で実行しました。`scripts/ci/quality.py` は既存の80文を2エポック学習し、
同形異音語、数字、英字、固有名詞、難読語、連濁、対照文を含む48文について、指定範囲のかなとの完全一致を数えます。
辞書は評価文の表記から数字規則を作ります。正解は全モデル共通のため、長音や表記の違いも不一致に含みます。
規則の作者が評価例を把握しており、未知データの精度推定やモデルの順位付けには使えません。

| モデル | 標準 | 辞書のみ | 学習後 | 8ビット化後 | 8ビットと辞書 |
|---|---:|---:|---:|---:|---:|
| readings / readings_pitch（各） | 42 | 46 | 44 | 44 | 47 |
| prons / prons_pitch（各） | 35 | 42 | 38 | 38 | 43 |
| tenji | 35 | 43 | 37 | 37 | 44 |

対照8文で発音と句の変化はなく、全48文で量子化だけによる変化もありませんでした。
別のアクセント試験は同じ9語の句読点を変えて学習・検証し、単語だけで採点しました。
ピッチ付き2モデルとも、アクセント核（平板を含む）の一致は7語から8語、句境界は前後とも9語でした。
語彙を共有しているため、未知語への効果は未確認です。
<!-- TODO(verify): 新規語彙を含む第三者評価での確認。 -->

## 学習データの分割と設定比較

`training.audit_examples(rows)` で正規化後の表記・矛盾・語の偏りを確認し、`training.split_examples(rows)` で分割できます。表記・対象語を除いた文脈・近似文のいずれかが共通する例は同じ側にまとめます。近似比較は件数の二乗に比例し、独立したグループが三つ未満なら停止します。評価用の未知語を含めると学習器が候補を持たない場合があります。固定済みの評価文を設定選択には使わないでください。

クラウド CPU では Linux の対象アーキテクチャと glibc を確認し、対応する wheel、検証したキット、`cache export` の出力、使用許可のある訓練・開発データを用意します。`PYMECARI_OFFLINE=1` と `PYMECARI_CACHE_DIR` を設定して `cache inspect` の結果を確認します。以下は新しい出力先で実行します。

```python
from pymecari.training import compare_settings

history = compare_settings(
    "train.jsonl", "dev.jsonl", "trials",
    [{"epochs": 2}, {"epochs": 4}],
    tools="pymecari-training", protected_ids=["control-1"],
)
```

`control-1` を開発データ中の対照例の ID に置き換えてください。各試行で発音、注釈のある境界と核、量子化、対照例の変化を確認します。各ディレクトリの `report.json` とモデルのハッシュ、使用条件を一緒に保管してください。自動採用はしません。

`pymecari readings register DIR NAME FOLDER --description "試行条件"` で説明とレポートのハッシュを保存します。`pymecari readings history DIR` はモデルとレポートを照合し、正解数と採点対象数を表示します。同じ開発データで比較してください。旧形式の登録はレポート未追跡として表示します。

### 0.7 開発版の再現確認

[合成データの演習](audit/v070-training-exercise.md)では独立評価を含む基本学習、
継続、アクセントのみの経路を分けて記録しました。
`--release-check --second-holdout` は 0.6 の入力・設定・候補ハッシュを維持し、
学習ツールの上流版を現在の `native/UPSTREAM_COMMIT` と照合します。
対象語以外の変化を含め、[公開判定](audit/v070.md)も確認してください。

類似文の検索では、文字の索引と類似度の上限を使い比較対象を絞ります。
すべての文が似る場合には総当たりと同じ比較回数になり得ます。
[実測と比較条件](benchmarks/v0.7.0-perf.md) を参照してください。
