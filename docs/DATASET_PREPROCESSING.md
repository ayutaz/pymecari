# 大量テキストの前処理（数百万〜数億文）

pymecari（Google Mecari の**非公式**コミュニティ Python バインディング）で、TTS や ASR のデータセットを
前処理するときの使い方です。速度とメモリの実測値は [BENCHMARKS.md](BENCHMARKS.md#大規模処理と-020-の最適化実測) にあります。

この文書の API（`analyze_iter`、`*_batch`、`pymecari` コマンド）は pymecari 0.2.0 以降で使えます。
実測値はどれも、下に書いた 1 台のマシン（WSL2）で測ったものです。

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
| `--checkpoint-every N` | N 件ごとに出力を fsync し、`<出力>.ckpt.json` に処理済みの件数・出力のバイト数・実行の設定を書く（既定 10,000） |
| `--resume` | チェックポイントから再開する。出力に影響するものが 1 つでも違えば、違う項目を表示して拒否する（下記）。チェックポイントより後に書かれた出力は切り捨てる |
| `--no-meta` | 完了時に `<出力>.meta.json`（件数・エラー数・チェックポイントと同じ設定）を書かない |
| `--on-error fail\|skip\|record` | 解析できない文で止める（既定）／その行を落とす／`error` 欄つきで出力する |
| `--on-input-error fail\|skip` | 壊れた入力レコード（不正な JSON、テキストの欄が無い・null、列数の違う CSV 行）で止める（既定、終了コード 2）／落として数える（最初の 10 件は標準エラーに出す） |
| `--replace-fields` | 出力する項目と同じ名前（`pron`・`moras` など）の入力の欄・列を、生成した値で置き換えてよい。指定しなければ拒否する（元の値を黙って上書きしない） |
| `--threads`, `--batch-size` | `analyze_iter` と同じ |
| `--progress SEC` | SEC 秒ごとに進み具合を標準エラーに出す |
| `--workers N\|auto` | 入力をシャード（連続したレコードの範囲）に分け、N 個のワーカープロセスで処理してから 1 つの出力にまとめる（§4.1）。出力は 1 プロセスの場合とバイト単位で同じ。`auto` は使える CPU の数から決める。`--threads` はワーカー 1 つあたりのスレッド数（既定は CPU の数 ÷ N、最大 32） |
| `--shards N` | `--workers` のときのシャードの数（既定はワーカーの数） |
| `--cache FILE` | 処理済みの文のキャッシュ（SQLite）。前に処理した文（同じモデル・`--fields`・オプション・ユーザー辞書・pymecari とネイティブの版）は解析せずに結果を使う。ファイルが無ければ作る |

- 出力の順序は入力と同じ。テキストの空行も 1 件として扱うので、行の対応はずれない。
- 入力に UTF-8 として不正なバイトがあると、その行は解析エラーになる（`--on-error` に従う）。JSONL の文字列の中の不正なバイトも同じで、出力には元のバイト列をそのまま書く。
- 壊れた入力レコードは `--on-input-error` に従う。CSV の引用符の崩れや、`csv.field_size_limit()`（131,072 文字）を超える欄は、その後の行を信用できないので、指定によらず止める。
  JSONL と複数列の CSV/TSV では空行はレコードにならない。テキストと 1 列の CSV/TSV では、空行は空の文として扱う。
- 入力・`--user-dict`・`--model-path` と、出力・チェックポイント・メタデータ・`--cache` のどれかが同じファイル（シンボリックリンク・ハードリンクを含む）なら、何も書かずに拒否する（終了コード 2）。`--overwrite` でも入力は上書きしない。
- Ctrl+C（SIGINT）や SIGTERM（Slurm の時間切れなど）で止めた場合は、書いている途中のレコードを書き終えてからチェックポイントを書いて終わる（終了コード 130 / 143）。2 回目のシグナルではすぐに止める（それでもチェックポイントは整合している）。
  SIGKILL などで強制終了した場合も、最後のチェックポイントが残る（その後に書かれた出力は再開時に切り捨てる）。どちらも `--resume` で続きから処理できる。
- 書き込みのエラー（ディスクの空き不足、マウントの切断、権限）は、メッセージを出して終了コード 1 で止まる。最後のチェックポイントは有効なので、原因を直して `--resume` で続けられる。どの終わり方でも、ファイル・スレッド・モデル・キャッシュの DB は解放する。
- チェックポイントのたびに、入力ファイルのサイズと更新時刻を開始時と比べる。処理中に入力が変わったら、終了コード 1 で止める（新旧の内容が混ざるため、最初からやり直す）。
- 完了したらチェックポイントを消す（残すには `--keep-checkpoint`）。
- 再開の条件（チェックポイント形式 2、pymecari 0.3.0 以降）: チェックポイントには、入力ファイル（パス・サイズ・更新時刻・形式・`--text-field`）、
  出力の設定（形式・`--fields`・`--prosody-style`・`--on-error`）、モデル（名前・リリース・SHA-256。`--model-path` ならファイルの SHA-256）、
  ユーザー辞書の SHA-256、pymecari の版、ネイティブライブラリの版と上流コミット（`build_info()`）を記録する。
  `--resume` はこれを今の実行と比べ、1 つでも違えば拒否する。モデルの新しいリリースや、同じパスに置き換えたモデルファイル、
  pymecari の更新の前後で出力が混ざることはない。`--threads`・`--batch-size`・`--checkpoint-every`・`--progress`・`--cache` は出力を変えないので、変えて再開してよい。
- 0.2.x のチェックポイント（形式 1）は拒否する。モデルの SHA-256 やライブラリの版を記録していないため、版の違う出力が混ざるおそれがある。
  その版の pymecari で最後まで処理するか、チェックポイントと出力を消して最初からやり直す。壊れたチェックポイントも拒否する。
- `--limit N` は、出力の先頭からの入力件数（再開前の分を含む）。上限で止まった実行は、チェックポイントを残していれば（`--keep-checkpoint`）、
  より大きい `--limit`（または指定なし）と `--resume` で続きを処理できる。処理済みの件数より小さい `--limit` は拒否する。
- `--resume` なしで実行すると、同じ出力の古いチェックポイントとメタデータを先に消す。
- `--cache` のキーは、文の UTF-8 の SHA-256 と、結果に影響する設定（モデルの SHA256、`--fields`、`--prosody-style`、ユーザー辞書、pymecari とネイティブライブラリの版）。設定が違う実行は別の名前空間に入るので、1 つのファイルを共有できる。解析エラーは保存しない。出力は、キャッシュを使わない場合とバイト単位で同じ。入力を数千件ずつの塊で読み、塊の中でキャッシュに無い文だけを解析するので、メモリ使用量は塊の大きさで決まる。SQLite の WAL モードを使うので、複数のプロセスから同じファイルを使える（書き込みは順番待ちになる）。重複の多いデータや、設定を変えずに何度も作り直すデータで効く。

  実測（2026-12-17、WSL2 Ubuntu 24.04、Ryzen 9 5900X、Python 3.12.3、`prons_pitch`、`-t 8`、
  `--fields` は 2 通り）: 入力は合成コーパスの 30 万行（前半 20 万行の後に、その先頭 10 万行をもう一度並べたもの）で、
  異なる文は 120,819 件（初回の実行で 179,181 件がヒットした）。各回の前にキャッシュファイルを消してから、
  キャッシュなし→初回→2 回目の順に 3 回繰り返した。時間は 3 回の中央値（括弧内は範囲）。

  | 実行 | `--fields pron`（出力は小さい） | `--fields pron,accent,tokens,prosody`（出力 3.76 GB） |
  |---|---:|---:|
  | キャッシュなし | 118 秒（114〜129） | 289 秒（264〜295） |
  | `--cache`、初回（ファイルが空） | 72 秒（71〜79） | 364 秒（294〜591） |
  | `--cache`、2 回目（30 万件すべてヒット） | 5.0 秒（4.3〜5.5） | 185 秒（185〜222） |
  | キャッシュファイル | 59 MB | 2.55 GB |

  どの回も、3 つの出力はバイト単位で一致した。
  初回でも、同じ実行の中で前に出てきた文の結果を使うので、重複の多い入力では解析する文が減る（この入力では 4 割）。
  `pron` だけなら、2 回目は解析をほぼ省けて約 24 倍速い。
  一方、トークンや韻律まで出す場合は、結果の JSON の組み立て・保存・書き出しに時間がかかる。そのため 2 回目でもキャッシュなしの約 0.64 倍の時間にしかならず、初回は保存のぶんキャッシュなしより遅かった。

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
- 速度は Python 側の出力処理（JSON の組み立てと書き込み）で頭打ちになる。これより速くするには、入力を分けて複数プロセスで処理する（§4、`--workers`）。

`pymecari analyze "今日はいい天気です。"` は 1 文ずつ JSON を出す。`pymecari info` は、版・ネイティブライブラリ・キャッシュの場所と、
使える CPU の内訳（`cpu`: affinity、cgroup の CPU 上限、`PYMECARI_NUM_THREADS`、`--workers auto` の割り当て）を表示する。

## 4. 複数プロセス

**まず 1 プロセスで `analyze_iter`（または `pymecari preprocess`）を試す。** この節の計測では、1 プロセス × 24 スレッドでも、
ネイティブの解析が CPU の上限に近かった。プロセスを分けて伸びるのは、残りの 1〜3 割程度。

実測（WSL2 / Ubuntu 24.04、AMD Ryzen 9 5900X 12 コア 24 スレッド、Python 3.12.3、`prons_pitch`、合成コーパス 10 万文）。
各プロセスは、10 万文を連続した K 個の区間に分けた 1 区間を担当する。`analyze_iter(num_threads=T)` で解析し、
`pymecari preprocess` と同じように 1 件ずつ JSON にして書く。測定は `benchmarks/bench_multiprocess.py` を使い、
時間にはモデルの読み込みも含む。PSS は、実行中に測った全プロセスの合計の最大値。

| プロセス × スレッド | 全結果（`output="result"`）件数/秒 | PSS 合計 | 読みだけ（`output="pron"`）件数/秒 | PSS 合計 |
|---|---:|---:|---:|---:|
| 1 × 24 | 2,324 | 169 MiB | 3,104 | 158 MiB |
| 2 × 12 | 2,967 | 233 MiB | 3,337 | 212 MiB |
| 4 × 6 | **3,161** | 359 MiB | 3,237 | 322 MiB |
| 6 × 4 | 3,144 | 483 MiB | — | — |
| 8 × 3 | 3,015 | 606 MiB | **3,532** | 530 MiB |
| 12 × 2 | 2,903 | 860 MiB | 3,254 | 745 MiB |
| 24 × 1 | 2,737 | 1,600 MiB | 3,085 | 1,371 MiB |

- 読みだけ（Python 側の処理がほとんどない）でも 3,100〜3,500 件/秒で頭打ちになる。この CPU では、ネイティブの解析
  （`prons_pitch` は 1 スレッドで 1 文あたり約 3 ms。物理コアは 12）が上限を決めている。全結果を作る場合は、1 プロセスだと
  Python 側（GIL を持つ処理）の分だけ遅れ、2〜6 プロセスに分けるとその差がほぼ埋まる。
- プロセスを増やすと、メモリはプロセスの数にほぼ比例して増える（1 プロセスあたり 50〜60 MiB。Python 本体、
  各プロセスが持つ入力の文のリスト、ネイティブのスレッドごとの作業領域）。モデル本体（`prons_pitch` で 28 MiB）は、
  mmap で全プロセスが共有する（[仕組み](ARCHITECTURE.md#6-model-loading)、[実測](BENCHMARKS.md#モデルの読み込みとメモリ)）。
- mmap を無効にした場合（`PYMECARI_MMAP=0`、各プロセスが XZ を展開する）との比較:

  | プロセス × スレッド | mmap: 件数/秒 | mmap: PSS 合計 | XZ: 件数/秒 | XZ: PSS 合計 |
  |---|---:|---:|---:|---:|
  | 8 × 3 | 3,015 | 606 MiB | 2,541 | 1,060 MiB |
  | 24 × 1 | 2,737 | 1,600 MiB | 1,268 | 3,012 MiB |

  XZ の展開（1 プロセスあたり 0.8 s 前後の CPU）が同時に起きるため、プロセスが多いほど差が大きい。
- **目安:** 全結果が要るなら「物理コア数 ÷ 3〜6」程度のプロセスに分け、スレッドの合計を論理 CPU 数に合わせる。
  読みだけなら 1 プロセス（`reading_batch` / `--fields pron`）で十分なことが多い。
  <!-- TODO(verify): 他の CPU（コア数の多いサーバー、Apple Silicon）では未計測。 -->

### 4.0 1,000 万文の実測

環境は上と同じです。合成コーパス（`benchmarks/gen_corpus.py --n 10000000`、1,053,572,978 バイト、SHA256 `5981d244…`）を
`split -n l/4` で 4 つに分け、`pymecari preprocess --fields pron,accent -t 6` を 4 つ同時に動かしました（§4.1 の「手で分ける」手順。`--workers` より前の計測）。

| 項目 | 値 |
|---|---|
| 件数 | 10,000,000（出力も 10,000,000 行、`error` の記録 0 件） |
| 時間 | 3,866 s（約 64 分、2,587 件/秒） |
| 各プロセスの最大 RSS | 98〜100 MiB（`/usr/bin/time`） |
| 4 プロセスの RSS 合計（60 秒ごと） | 377 MiB（開始 66 s）→ 398 MiB（終了前 3,788 s） |

- メモリは入力の件数に比例せず、1 時間のあいだほぼ一定でした。
- 途中で 1 回、RSS 合計が 643 MiB と記録されました。この時間に同じ WSL で別の Python（HF Datasets の例の確認）を動かしており、
  その分も数えたものです。同じ理由で、件数/秒もこの別の作業の影響を受けています。
- 24 時間の連続稼働は試していません（対象外。`Analyzer` の約 2 時間の連続稼働は [BENCHMARKS.md](BENCHMARKS.md#品質の確認)）。

### 4.1 コマンドラインで分ける（`--workers`）

```bash
pymecari preprocess corpus.txt -o out.jsonl --fields pron,accent --workers 4 -t 6 --progress 30
pymecari preprocess corpus.txt -o out.jsonl --fields pron,accent --workers auto   # CPU の数から決める
pymecari preprocess corpus.txt -o out.jsonl --fields pron,accent --workers 4 --resume   # 続きから
```

1 つの入力を N 個のシャードに分け、それぞれをワーカープロセスで処理し、最後に順番どおりにつなげて `out.jsonl` を作る。
出力（と `out.jsonl.meta.json` の件数・設定）は、`--workers` なしで処理した場合とバイト単位で同じになる。

- **分け方**: テキストと JSONL は、バイト位置 `k × サイズ ÷ N` まで seek し、次の改行の直後を境目にする（ファイル全体は読まない）。
  CSV/TSV は引用符の中に改行を含められるので、`preprocess` と同じ `csv` の設定でファイルを先頭から 1 回読み、レコードの境目を探す
  （最後の境目まで）。各ワーカーは、ヘッダー行と自分の範囲だけを読む。小さいファイルや極端に長い行があると、シャードは N より少なくなる
  （空のシャードは作らない）。ワーカーのメッセージの行番号は、そのシャードの先頭から数える。
- **途中の状態**: `out.jsonl.parts/` に、`manifest.json`（シャードの範囲・状態・件数・エラー。親プロセスだけが原子的に書く）と、
  シャードごとの出力 `part-00000.jsonl` とそのチェックポイント（形式 2。設定にシャードのバイト範囲を含むので、別の範囲のまま再開することはない）を置く。
  全部のシャードが終わったら、一時ファイルにつなげてから `out.jsonl` に名前を変え、`out.jsonl.parts/` を消す（`--keep-checkpoint` なら残す）。
  最後に一時的に「シャードの出力 + 最終出力」の分のディスクが要る。
- **再開**: `--resume` は manifest の設定（入力ファイル・モデルの SHA-256・版・オプション）を今の実行と比べ、違えば拒否する。
  終わっていないシャードだけを、それぞれのチェックポイントから続ける。`--workers` と `--threads` は変えてよい（シャードの分け方は変わらない）。
  壊れた manifest やシャードのチェックポイントは拒否する（終了コード 2、`--overwrite` で最初からやり直す）。
  `--workers` なしで始めた実行は `--workers` なしで、`--workers` で始めた実行は `--workers` で再開する（混ぜると拒否する）。
- **二重処理の防止**: 親プロセスは `out.jsonl.parts/lock` を、各ワーカーは自分のシャードのロックを、OS のファイルロック（`flock` / `msvcrt.locking`）で持つ。
  同じ出力への 2 つ目の実行は拒否する。ロックはプロセスが死ぬと外れるので、強制終了しても古いロックは残らない。
- **シグナルと失敗**: 親への SIGINT / SIGTERM は全ワーカーに伝わり、各ワーカーはレコードの切れ目でチェックポイントを書いて止まる（終了コード 130 / 143）。
  2 回目のシグナルではすぐに止める（チェックポイントは整合している）。親が強制終了された場合も、ワーカーはそれに気づいて同じように止まる。
  あるワーカーが失敗する（`--on-error fail` の解析エラー、壊れた入力、クラッシュ、OOM killer など）と、他のワーカーもチェックポイントで止め、
  manifest にエラーを記録して、そのワーカーの終了コード（入力エラーは 2、それ以外は 1）で終わる。原因を直して `--resume` すれば続きから処理できる。
- **進み具合**: `--progress SEC` では、全ワーカーの合計の件数・件数/秒・入力を読んだ割合・残り時間の見込み（この実行で読んだバイト数/秒から計算）・終わったシャードの数を出す。
- ワーカーは `spawn` で起動する（Linux・macOS・Windows で同じ）。親がモデルと展開済みの `.bin` を 1 回だけ用意し、各ワーカーはそれを mmap するので、
  モデルのメモリは共有される（`PYMECARI_MMAP=0` では各ワーカーが XZ を展開する）。
- 標準入力・標準出力・`--limit` とは組み合わせられない。`--cache` は全ワーカーで共有できる（SQLite の WAL）。

確認したこと（2026-12-19、WSL2 Ubuntu 24.04、AMD Ryzen 9 5900X、Python 3.12.3、`prons_pitch`、`--fields pron,accent`）:
`benchmarks/gen_corpus.py --n 50000` の 5 万行（SHA256 `54c8e106…`）と、それを JSONL・CSV（一部の欄が複数行）にしたものを
`--workers 4 -t 1` で処理し、`--workers` なし（`-t 4`）の出力と 3 形式ともバイト単位で一致した。
結合テスト（`tests/integration/test_preprocess_workers.py`）では、SIGTERM で止めて `--resume` した出力の一致も確かめている。
<!-- TODO(verify): --workers の速度とメモリは未計測（下の手順で測る）。macOS と Windows の実ライブラリでの動作は未確認（Windows ではユニットテストの範囲）。 -->

**CPU の割り当て**: 使える CPU の数（`PYMECARI_NUM_THREADS`、なければ CPU affinity を cgroup の CPU 上限で抑えた数。cgroup v2 の `cpu.max` と
v1 の `cpu.cfs_quota_us` に対応し、親の cgroup の上限も見る）を予算として、`--workers auto` は `max(1, CPU 数 ÷ 6)` 個のワーカーにし、
スレッドを均等に配る（1 ワーカー最大 32）。6 スレッドは、上の表（24 論理 CPU で全結果なら 4 × 6 が最速）による。
ワーカー × スレッドが CPU の数を超えると、警告を出して（そのまま）実行する。
<!-- TODO(verify): auto の割り当ては 24 論理 CPU の 1 台でしか測っていない。 -->

**メモリの目安**（上の実測から）: 1 プロセスあたり 50〜60 MiB ずつ増え、モデル本体は mmap で共有される。
1,000 万文の実測（§4.0）では、`--fields pron,accent -t 6` の各プロセスの最大 RSS は 98〜100 MiB だった。
`--workers N` では、これに親プロセス（解析はしない）が加わる。メモリの少ない環境では、この値（`-t 6` のとき 1 プロセス約 100 MiB）から
ワーカーの数を決める。スレッドを増やすと、スレッドごとの作業領域の分だけ増える。
<!-- TODO(verify): --workers の親プロセスと各ワーカーの RSS は未計測（benchmarks/bench_preprocess_workers.py で測る）。 -->

**速度の測り方**（`--workers` の結果は未計測。測るときは、他の計測と同時に動かさない）:

```bash
python benchmarks/gen_corpus.py --n 100000 --out benchmarks/data/generated/synth-100000.txt
PYTHONPATH=src python benchmarks/bench_preprocess_workers.py \
    --corpus benchmarks/data/generated/synth-100000.txt \
    --layouts 0x24,1x24,2x12,4x6,6x4,8x3,auto --fields pron,accent --repeat 3 --out workers.json
```

`0x24` は `--workers` なし（基準）。各レイアウトの出力が基準とバイト単位で同じことも確かめ、時間・件数/秒・プロセス全体の PSS 合計・1 プロセスの最大 RSS を出す。

#### 手で分ける（複数のマシンで分ける場合）

`--workers` は 1 台の中で分ける。複数のマシン（Slurm のアレイジョブなど）で分けるなら、ファイルを分けてから別々に処理する。

```bash
split -n l/4 -d corpus.txt shard_      # 行の途中で切らずに 4 つに分ける（GNU coreutils）
for i in 0 1 2 3; do
  pymecari preprocess shard_0$i -o out_0$i.jsonl --fields pron,accent -t 6 &
done
wait
cat out_00.jsonl out_01.jsonl out_02.jsonl out_03.jsonl > out.jsonl   # 入力の順序に戻る
```

それぞれのプロセスが自分のチェックポイントを持つので、止まったものだけ `--resume` で再開できる。
上の手順で 4,000 文を 4 つに分けた出力は、分けずに処理した出力とバイト単位で一致した（WSL、上と同じ環境）。
CSV/TSV は `split` だと引用符の中の改行で切れるおそれがあり、ヘッダー行も最初のファイルにしか入らないので、`--workers` を使う。

### 4.2 Python で分ける

```python
import itertools
import json
from concurrent.futures import ProcessPoolExecutor

import pymecari

def work(args):
    shard_path, out_path, threads = args
    with pymecari.Analyzer("prons_pitch") as a, open(shard_path, encoding="utf-8") as f, \
            open(out_path, "w", encoding="utf-8") as out:
        texts = (line.rstrip("\n") for line in f)
        texts, again = itertools.tee(texts)
        for text, r in zip(again, a.analyze_iter(texts, num_threads=threads)):
            out.write(json.dumps({"text": text, "pron": r.pron}, ensure_ascii=False) + "\n")
    return out_path

if __name__ == "__main__":
    jobs = [(f"shard_0{i}", f"out_0{i}.jsonl", 6) for i in range(4)]
    with ProcessPoolExecutor(max_workers=4) as ex:
        print(list(ex.map(work, jobs)))   # 入力の順に結果のファイル名が返る
```

- `Analyzer` はプロセスごとに作る（fork の前に作ったものを子で使わない）。mmap のおかげで、作るのは速く（`prons_pitch` で約 70 ms）、
  モデルのメモリは共有される。
- 結果のオブジェクトを親プロセスへ送ると、pickle の分だけ親が遅くなる。結果は各プロセスでファイルに書き、親はファイル名だけを受け取る。
- この例を 4,000 文で動かし、`pron` が分けずに処理した場合と全件一致することを確かめた。

## 5. HPC / オフライン

- モデルを先に取得し、展開済みの `.bin` まで作っておく（共有ストレージが計算ノードから読み取り専用でも、mmap で読める）:
  `python -c "import pymecari.models as m; m.ensure_model_bin('prons_pitch')"`。
- 計算ノードでは `PYMECARI_OFFLINE=1` と `PYMECARI_CACHE_DIR=<共有ストレージ>` を設定する。
  読み取り専用のキャッシュからオフラインで推論できることは、Docker で確かめた（[PLATFORMS.md](PLATFORMS.md)）。
- 同じノードの複数プロセスは、同じ `.bin` をマップするだけでモデルのメモリを共有する（§4、[実測](BENCHMARKS.md#モデルの読み込みとメモリ)）。
- Slurm では `--cpus-per-task` が CPU affinity に反映されるので、`num_threads=None` や `--workers auto` は割り当て分だけを使う。
  時間切れのときに Slurm が送る SIGTERM を受けると、`pymecari preprocess` はチェックポイントを書いて終わる（終了コード 143）ので、
  次のジョブで `--resume` すれば続きから処理できる。`--workers` のときも同じ（Slurm はワーカーにも直接 SIGTERM を送る。親からの停止の依頼と重なると、2 回目のシグナルとしてすぐに止まることがあるが、チェックポイントは整合している）。
  <!-- TODO(verify): 実際の Slurm 環境と、マシンをまたぐ共有ファイルシステムでは未検証。 -->

## 6. Hugging Face Datasets

[`examples/hf_datasets.py`](../examples/hf_datasets.py) は、`Dataset.map(batched=True)` で
`pron`・アクセント句・音素の列を足す例です（`pip install datasets` が別に必要）。

```bash
python examples/hf_datasets.py corpus.txt --num-proc 4 --out out.parquet
```

- 1 つのバッチは、1 回の `analyze_batch`（ネイティブのスレッドで並列）で処理します。
- `--num-proc` のときは、親プロセスで `ensure_model_bin` だけを済ませ、`Analyzer` は各ワーカーで初めて使うときに作ります。
  fork した子に、親でスレッドを動かしたエンジンを引き継がせないためです。
- 確認した環境: Ubuntu 24.04（WSL2）、AMD Ryzen 9 5900X、Python 3.12.3、datasets 5.2.0。
  合成コーパスの 9,974 行を `--num-proc 4` で処理し、`pron` が `reading_batch` と全件一致しました。
  アクセント型も、先頭の 500 行で `analyze_batch` と一致しました。
