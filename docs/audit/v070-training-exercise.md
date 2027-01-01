# v0.7.0 合成学習演習の実測

この記録は、評価文やチャレンジラベルをコピーしない合成データで、追加学習の
機械的な再現性を確認したものです。精度の採用判定、公開モデルの選定、または
人手による音声品質評価ではありません。

## 100件演習（WSL2 x86_64）

実行日: 2027-01-01
環境: Ubuntu 24.04 相当の WSL2、Linux 6.18.58.1、CPython 3.12.16、x86_64
上流固定: `4c44452e73ad097f327999efd3e6e4d7a26811dd`
データ: `pymecari-synthetic-training-v1`, seed `707`
学習キット: 4c44452e 固定 CI キット、CPU 実行（GPU なし）
実行: `benchmarks/bench_training_exercise.py --size 100 --epochs 1 --probe-continuation --probe-pitch-only --run`

| 経路 | 件数 | 終了 | 経過時間 | 記録された結果 |
|---|---:|---:|---:|---|
| base | train 80 / dev 10 / holdout 10 | 0 | 47.199 秒 | holdout 10件、dev変更0件 |
| 継続 | train 10 / dev 5 | 0 | 44.936 秒 | base候補を親として再読込 |
| pitch-only | train 10 / dev 5 | 0 | 46.777 秒 | `accent_only=true`, `path_training=false` |

候補の再読込は3件で成功し、独立ユーザー辞書 TSV のロードと `analyze_with` も成功しました。
base の 8ビット量子化前後は発音変更0件、句変更0件でした。pitch-only は発音変更0件、
句変更1件を記録しました。これは synthetic surface に対する機械的な結果であり、
アクセントの正しさを保証するものではありません。

base の子プロセス peak RSS は約 1,224,200 KiB と記録されました。継続と pitch-only の
差分値は子プロセスの resource high-water mark の性質上、別段階の既存値に依存するため、
絶対値ではなく同一実行内の参考値です。演習出力のディスク使用量は 215,349,000 bytes でした。
候補、非量子化候補、各入力の SHA-256 と全ステージの JSON は実行時の
`exercise_report.json` に保存されます。

## B14/B15 の境界

- B14: 学習データとは別の `independent_dictionary.tsv` を生成し、候補再読込後に
  `UserDictionary.load(..., duplicate="error")` と辞書付き解析を実測しました。通常の
  学習入力については既存の `pymecari train --check` が ID・文・範囲・発音・アクセントを
  検証します。辞書の競合や優先順位の採用判断は、この演習だけでは完了扱いにしません。
- B15: 入力分割、件数、ハッシュ、peak RSS、ディスク使用量を記録します。ただし上流の
  学習器は `.mcorpus` 全体を作成してから処理するため、ストリーミング学習や外部索引を
  実装したとは主張しません。10,000件実行は別途容量と時間を確認してから行います。

## 再現コマンド

```sh
python benchmarks/bench_training_exercise.py --size 100 \
  --run --epochs 1 --kit "$KIT" \
  --probe-continuation --probe-pitch-only \
  --output .cache/training-exercise
```

`--size 1000` と `--size 10000` は同じ生成器で入力だけを拡張できます。学習時間と
メモリの実測がない段階では、これらの性能・品質を推測して記載しません。

<!-- TODO(verify): 1,000/10,000件の Linux kit 実行と長時間資源計測 -->
