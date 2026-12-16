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

## 3. 複数プロセス

<!-- TODO(verify): S11（マルチプロセス）と S07（モデルのメモリ共有）の実装後に書く。 -->

## 4. HPC / オフライン

- モデルを先に取得しておく: `python -c "import pymecari; pymecari.download_model('prons_pitch')"`。
- 計算ノードでは `PYMECARI_OFFLINE=1` と `PYMECARI_CACHE_DIR=<共有ストレージ>` を設定する。
- Slurm では `--cpus-per-task` が CPU affinity に反映されるので、`num_threads=None` で割り当て分だけを使う。
  <!-- TODO(verify): 実際の Slurm 環境では未検証。 -->
