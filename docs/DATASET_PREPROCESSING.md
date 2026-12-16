# 大量テキストの前処理（数百万〜数億文）

pymecari（Google Mecari の**非公式**コミュニティ Python バインディング）で、TTS や ASR のデータセットを
前処理するときの使い方です。速度とメモリの実測値は [PERFORMANCE_PROFILE.md](PERFORMANCE_PROFILE.md) にあります。

<!-- TODO(verify): この文書の API は perf/phase0-1-baseline ブランチで実装中。リリース前に版と実測値を入れる。 -->

## 1. どの API を使うか

| 目的 | API | メモリ |
|---|---|---|
| 読み（ひらがな）だけ | `Analyzer.reading_batch(texts)` / `analyze_iter(texts, output="pron")` | 入力と出力の文字列だけ |
| トークン・アクセント句まで | `Analyzer.analyze_iter(texts)` | 同時に保持するのは `batch_size` の 2 倍の文まで |
| 小さなリスト | `Analyzer.analyze_batch(texts)` | 入力全体と結果全体を保持する |

- ネイティブの一括 API（C ABI v1 マイナー 1 以降のライブラリ）がある場合、`analyze_batch` と `analyze_iter` は
  C++ のスレッドでまとめて解析し、その間は GIL を持たない。古いライブラリでは従来の方式（Python スレッド）で動く。
  出力はどちらでも同じ。
- 読みだけが要るなら `output="pron"` を使う。JSON を作らず、Python のオブジェクトも作らないので、ずっと速い。

## 2. ストリーミング（`analyze_iter`）

```python
import itertools
import pymecari

analyzer = pymecari.Analyzer("prons_pitch")

def lines(path):
    with open(path, encoding="utf-8") as f:
        for line in f:
            yield line.rstrip("\n")

# tee が保持するのは、先読みされた分（batch_size の 2 倍程度）だけ
texts, to_analyze = itertools.tee(lines("in.txt"))
with open("out.tsv", "w", encoding="utf-8") as out:
    for text, pron in zip(texts, analyzer.analyze_iter(to_analyze, output="pron")):
        out.write(f"{text}\t{pron}\n")
```

- 結果は入力の順に返る。入力はジェネレータでよく、全体を読み込まない。
- `batch_size`（既定 1024）: ネイティブを 1 回呼ぶ文の数。大きいほど呼び出しの回数は減るが、メモリは増える。
- `num_threads`（既定 `None`）: 使える CPU の数（最大 32）。`PYMECARI_NUM_THREADS`、CPU affinity（Slurm、taskset）、
  cgroup v2 の CPU 上限（`docker --cpus`）を見る。
- `on_error="return"`: 解析できない文（たとえば孤立したサロゲートを含む文字列）で止めず、
  その位置に `AnalysisError` を返す。既定の `"raise"` では、その前までの結果を返してから例外を出す。
- `break` でジェネレータを閉じたときや `KeyboardInterrupt` のときは、まだ始まっていない文の解析を取り消す。

## 3. コマンドライン（`pymecari preprocess`）

Python を書かずに、ファイルをまとめて処理できる。中身は `analyze_iter` と同じ処理。

```bash
pymecari download prons_pitch                 # 先にモデルを取得（オフライン環境向け）
pymecari preprocess corpus.txt -o out.jsonl --fields pron,accent,phonemes --progress 10
pymecari preprocess data.jsonl -o out.jsonl --text-field sentence      # 他のキーはそのまま残る
pymecari preprocess data.csv -o out.csv --fields pron,moras            # CSV/TSV は列を足して出力
pymecari preprocess corpus.txt -o out.jsonl --resume                   # 中断したところから再開
```

| オプション | 意味 |
|---|---|
| `--format auto\|txt\|jsonl\|csv\|tsv` | 入力形式。`auto` は拡張子で決める（`.jsonl`・`.ndjson`・`.csv`・`.tsv`、それ以外は 1 行 1 文のテキスト） |
| `--output-format jsonl\|csv\|tsv` | 出力形式。既定は、CSV/TSV の入力ならその形式、それ以外は JSONL |
| `--text-field` | JSONL のキー、または CSV/TSV の列名（既定 `text`） |
| `--fields` | 出力する項目: `pron`・`moras`・`accent`（アクセント句）・`phonemes`・`prosody`（`*_pitch` モデルのみ）・`normalized`・`tokens`。`pron` だけなら、軽い経路（結果オブジェクトを作らない）で処理する |
| `--checkpoint-every N` | N 件ごとに出力を fsync し、`<出力>.ckpt.json` に処理済みの件数と出力のバイト数を書く（既定 10,000） |
| `--resume` | チェックポイントから再開する。入力ファイル（パス・サイズ・更新時刻）や設定が違えば拒否する。チェックポイントより後に書かれた出力は切り捨てる |
| `--on-error fail\|skip\|record` | 解析できない文で止める（既定）／その行を落とす／`error` 欄つきで出力する |
| `--threads`, `--batch-size` | `analyze_iter` と同じ |
| `--progress SEC` | SEC 秒ごとに進み具合を標準エラーに出す |

- 出力の順序は入力と同じ。テキストの空行も 1 件として扱うので、行の対応はずれない。
- 入力に UTF-8 として不正なバイトがあると、その行は解析エラーになる（`--on-error` に従う）。
- Ctrl+C（SIGINT）や SIGTERM（Slurm の時間切れなど）で止めた場合は、そこまでの結果でチェックポイントを書いて終わる（終了コード 130 / 143）。
  SIGKILL などで強制終了した場合も、最後のチェックポイントが残る。どちらも `--resume` で続きから処理できる。
- 完了したらチェックポイントを消す（残すには `--keep-checkpoint`）。

実測（WSL2 / Ubuntu 24.04、AMD Ryzen 9 5900X 12 コア 24 スレッド、Python 3.12.3、`prons_pitch`、`-t 24`、合成コーパス `benchmarks/data/generated/synth-*.txt`）:

| 入力 | `--fields` | 時間 | 件数/秒 | 最大 RSS |
|---|---|---:|---:|---:|
| 10 万文 | `pron,accent` | 43.1 s | 2,318 | 147 MiB |
| 100 万文 | `pron` | 366.5 s | 2,728 | 144 MiB |

- 最大 RSS は件数によらずほぼ一定（ストリーミング処理のため）。
- 10 万文の出力の `pron` は、Python API の `reading_batch` の結果と全件一致した。
- 再開した場合の出力は、中断しなかった場合の出力とバイト単位で一致した（10 万文）。中断は 3 通りで確かめた。
  - SIGTERM（終了コード 143）。
  - SIGKILL（チェックポイントは 5,000 件ごと）。
  - ユニットテストで、Ctrl+C に相当する `KeyboardInterrupt`。
- 速度は Python 側の出力処理（JSON の組み立てと書き込み）で頭打ちになる。これより速くするには、入力を分けて複数プロセスで処理する（§4）。

`pymecari analyze "今日はいい天気です。"` は 1 文ずつ JSON を出す。`pymecari info` は、版・ネイティブライブラリ・キャッシュの場所を表示する。

## 4. 複数プロセス

<!-- TODO(verify): S11（マルチプロセス）と S07（モデルのメモリ共有）の実装後に書く。 -->

## 5. HPC / オフライン

- モデルを先に取得しておく: `python -c "import pymecari; pymecari.download_model('prons_pitch')"`。
- 計算ノードでは `PYMECARI_OFFLINE=1` と `PYMECARI_CACHE_DIR=<共有ストレージ>` を設定する。
- Slurm では `--cpus-per-task` が CPU affinity に反映されるので、`num_threads=None` で割り当て分だけを使う。
  <!-- TODO(verify): 実際の Slurm 環境では未検証。 -->
