# 大量テキストの前処理（数百万〜数億文）


## 0.6 に移行するとき

[移行手順](MIGRATING_0_6.md)に沿って、0.5.1 の処理は同じ版で完了してください。
辞書だけを変えたときは、下記の手順で影響を受けた行を確認できます。
[追加学習](TRAINING.md)でモデルを変えたときは対象語を含まない文も変わり得るため、全件を再処理してください。

## 0.5 の追加機能

0.4 から更新する場合は[移行手順](MIGRATING_0_5.md)を参照。

```bash
pymecari preprocess a.jsonl.xz --input-file b.jsonl.xz -o first.jsonl --workers 2 --fields pron --on-error record
pymecari preprocess first.jsonl -o retry.jsonl --fields pron --retry-errors --replace-fields --on-error record
pymecari preprocess sentences.jsonl -o braille.parquet --model tenji --fields tenji_kana,tenji,tenji_edits
pymecari preprocess braille.parquet --text-field tenji -o back.parquet --fields tenji_hiragana,tenji_hiragana_edits --offline
```

- 失敗行だけの再処理では、成功行を出力しない。入力の安定した ID を保持し、再処理結果は ID で元の失敗行と置き換える。全体への単純な追記は重複の原因になる。
  JSONL → CSV/TSV では本文（`text`）と生成列だけが出力される。ID などの任意キーを残して再試行する場合は JSONL で出力する。
  JSONL の欠落した `error`、null、空文字列は成功扱い。前回と同じ生成列を指定する。
  `--on-input-error skip` で捨てた行や `--on-error skip` の行は元の入力を修正して処理する。
- 複数入力の解析エラーは、ファイル名や本文を追加せず、メタデータ内の入力順（1始まり）で識別する。
  列指向では元ファイル内の行番号（1始まり）、テキストでは各入力の展開後のレコード終了位置（バイト）を示す。
  連結時に補う末尾改行も数える。圧縮ファイル内の位置ではない。
- XZ は 64 MiB のデコーダメモリ制限を使用する。これは展開後の総サイズやプロセスのメモリ使用量の上限ではない。
- 点字用かな・点字は原文から生成する。逆変換は点字を入力としてモデルなしでひらがなを返す。元の漢字は復元できない。
  `*_edits` は UTF-8 バイトと Python 文字位置を別々に保持する。通常解析と点字の列は別の実行で生成する。

pymecari（Google Mecari の**非公式**コミュニティ Python バインディング）で、TTS や ASR のデータセットを
前処理するときの使い方です。速度とメモリの実測値は [BENCHMARKS.md](BENCHMARKS.md#大規模処理と-020-の最適化実測) にあります。

この文書の API（`analyze_iter`、`*_batch`、`pymecari` コマンド）は pymecari 0.2.0 以降で使えます。ただし、Parquet / Arrow（§3.2）、
`--workers` / `--shards`（§4）、`--on-input-error`、`--replace-fields`、`--no-meta`、チェックポイントの形式 2 は 0.3.0 以降です。
実測値はどれも、下に書いた 1 台のマシン（WSL2）で測ったものです。

## 1. どの API を使うか

| 目的 | API | メモリ |
|---|---|---|
| 読み（ひらがな）だけ | `Analyzer.reading_batch(texts)` / `analyze_iter(texts, output="pron")` | 入力と出力の文字列だけ |
| トークン・アクセント句まで | `Analyzer.analyze_iter(texts)` | 同時に保持するのは `batch_size` の 2 倍の文まで |
| 小さなリスト | `Analyzer.analyze_batch(texts)` | 入力全体と結果全体を保持する |

- ネイティブの一括 API（C ABI v1 マイナー 1 以降のライブラリ）がある場合、`analyze_batch` と `analyze_iter` は
  C++ のスレッドでまとめて解析し、その間は GIL を持たない。古いライブラリでは従来の方式（Python スレッド）で動く。
  Free-threaded CPython で GIL が無効かつ複数スレッドの場合、`analyze_batch` は Python スレッドで
  解析と結果の組み立てを並列化する。`analyze_iter` / `reading_batch` はネイティブ一括経路を使う。出力は同じ。
- 読みだけが要るなら `output="pron"` を使う。JSON やトークンの dataclass を作らず、発音の Python 文字列を返すため、結果構築の負担が少ない。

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
  cgroup v1/v2 の CPU 上限（`docker --cpus`）を見る。
- `on_error="return"`: 解析できない文（たとえば孤立したサロゲートを含む文字列）で止めず、
  その位置に `AnalysisError` を返す。既定の `"raise"` では、その前までの結果を返してから例外を出す。
- `break` でジェネレータを閉じたときや `KeyboardInterrupt` のときは、まだ始まっていない文の解析を取り消す。
- 文字列以外の入力や入力元の読み取り例外は、直前までの正常な結果を返してから送出する。
  `on_error="return"` で継続できるのは文ごとの解析エラーに限る。

## 3. コマンドライン（`pymecari preprocess`）

キャッシュ内の JSON が壊れている場合は、エラーに表示されたファイルを保管して
`--cache` を外すか、新しいキャッシュを指定してください。チェックポイントがある場合は
同じ入力と解析設定で `--resume` を使えます。既存のキャッシュは自動削除しません。

Python を書かずに、ファイルをまとめて処理できる。中身は `analyze_iter` と同じ処理。

```bash
pymecari download prons_pitch                 # 先にモデルを取得（オフライン環境向け）
pymecari preprocess corpus.txt -o out.jsonl --fields pron,accent,phonemes --progress 10
pymecari preprocess data.jsonl -o records.jsonl --text-field sentence      # 他のキーはそのまま残る
pymecari preprocess data.csv -o out.csv --fields pron,moras            # CSV/TSV は列を足して出力
pymecari preprocess corpus.txt -o out.jsonl --fields pron,accent,phonemes --resume   # 中断したところから再開
pymecari preprocess data.parquet -o out.parquet --fields pron,accent   # Parquet（pyarrow が必要、§3.2）
pymecari preprocess data.jsonl.gz -o decompressed.jsonl                         # gzip / zstd / XZ で圧縮した入力
```

| オプション | 意味 |
|---|---|
| `--format auto\|txt\|jsonl\|csv\|tsv\|parquet\|arrow` | 入力形式。`auto` は拡張子で決める（`.jsonl`・`.ndjson`・`.csv`・`.tsv`・`.parquet`・`.pq`・`.arrow`・`.feather`・`.ipc`・`.arrows`、それ以外は 1 行 1 文のテキスト。`in.jsonl.gz` は JSONL） |
| `--output-format jsonl\|csv\|tsv\|parquet\|arrow` | 出力形式。既定は出力ファイルの拡張子（`.jsonl`・`.csv`・`.tsv`・`.parquet`・`.arrow`・`.feather` など）で決め、分からなければ CSV/TSV/Parquet/Arrow の入力ならその形式、それ以外は JSONL |
| `--compression auto\|none\|gzip\|zstd\|xz` | テキスト入力（TXT・JSONL・CSV・TSV）の圧縮。既定 `auto` は先頭のバイトで判定する。zstd は Python 3.14 以降の標準ライブラリか `zstandard`（`pip install "pymecari[zstd]"`）を使う |
| `--row-group-size N` | Parquet の行グループ（Arrow IPC ならレコードバッチ）の行数（既定 10,000）。Parquet / Arrow の出力だけに効く |
| `--text-field` | JSONL のキー、または CSV/TSV/Parquet/Arrow の列名（既定 `text`） |
| `--fields` | 出力する項目: `pron`・`moras`・`accent`（アクセント句）・`phonemes`・`prosody`（`*_pitch` モデルのみ）・`normalized`・`tokens`。`pron` だけなら、軽い経路（結果オブジェクトを作らない）で処理する |
| `--checkpoint-every N` | N 件ごとに出力を fsync し、`<出力>.ckpt.json` に処理済みの件数・出力のバイト数・実行の設定を書く（既定 10,000） |
| `--resume` | チェックポイントから再開する。出力に影響するものが 1 つでも違えば、違う項目を表示して拒否する（下記）。チェックポイントより後に書かれた出力は切り捨てる |
| `--no-meta` | 完了時に `<出力>.meta.json`（件数・エラー数・チェックポイントと同じ設定）を書かない |
| `--on-error fail\|skip\|record` | 解析できない文で止める（既定）／その行を落とす／`error` 欄つきで出力する |
| `--retry-errors` | 前回の `error` が空でない行だけを再処理。`--replace-fields --on-error record` が必要 |
| `--on-input-error fail\|skip` | 壊れた入力レコード（不正な JSON、テキストの欄が無い・null、列数の違う CSV 行）で止める（既定、終了コード 2）／落として数える（最初の 10 件は標準エラーに出す） |
| `--replace-fields` | 出力する項目と同じ名前（`pron`・`moras` など）の入力の欄・列を、生成した値で置き換えてよい。指定しなければ拒否する（元の値を黙って上書きしない） |
| `--threads`, `--batch-size` | `analyze_iter` と同じ |
| `--progress SEC` | SEC 秒ごとに進み具合を標準エラーに出す |
| `--workers N\|auto` | 入力をシャード（連続したレコードの範囲）に分け、N 個のワーカープロセスで処理してから 1 つの出力にまとめる（§4.1）。テキスト出力は逐次処理とバイト単位で照合し、列指向出力は型・メタデータ・順序・全行の値で照合する。`auto` は CPU 予算を基に、利用可能メモリも考慮する。`--threads` はワーカー 1 つあたりのスレッド数（既定は CPU の数 ÷ N、最大 32）。TXT・JSONL・CSV・TSV（gzip / zstd / XZ は一時展開）、Parquet / Arrow IPC ファイルと IPC ストリーム入力も対象 |
| `--shards N` | `--workers` のときに要求するシャードの数。既定はテキストでワーカー数、Parquet / Arrow で最大ワーカー数 × 4。入力の境界が少なければ減る |
| `--input-file PATH\|GLOB` | 主入力の後ろに追加する入力。引数の順序を保持し、glob は辞書順に展開する。TXT / JSONL / CSV / TSV の同形式・同圧縮だけを許可し、CSV/TSV はヘッダーが完全一致している必要がある。`--workers` が必要 |
| `--cache FILE` | 処理済みの文のキャッシュ（SQLite）。前に処理した文（同じモデル・`--fields`・オプション・ユーザー辞書・pymecari とネイティブの版）は解析せずに結果を使う。ファイルが無ければ作る |
| `--memory-limit 2GiB` | 全処理の目標メモリ予算。OS の強制上限ではない。利用可能メモリと推定値で自動ワーカー数・バッチサイズを抑える。明示したワーカー数の推定最低量が収まらなければ、出力を作る前に拒否する |
| `--max-text-chars N` | 正の整数。デコード済み解析対象を Python の `len`（Unicode コードポイント数）で数え、超過時はキャッシュ参照・推論の前に必ず入力エラーで停止する。skip/record 指定でも行を落として続行しない。既定は無制限。読み込み・Arrow バッファ・他の列の上限ではない。再開には同じ値が必要で、変更する場合は新規実行する |

- 出力の順序は入力と同じ。テキストの空行も 1 件として扱うので、行の対応はずれない。
- 入力に UTF-8 として不正なバイトがあると、その行は解析エラーになる（`--on-error` に従う）。JSONL の文字列の中の不正なバイトも同じで、出力には元のバイト列をそのまま書く。
- 壊れた入力レコードは `--on-input-error` に従う。CSV の引用符の崩れや、`csv.field_size_limit()`（131,072 文字）を超える欄は、その後の行を信用できないので、指定によらず止める。
  JSONL と複数列の CSV/TSV では空行はレコードにならない。テキストと 1 列の CSV/TSV では、空行は空の文として扱う。
- 入力・`--user-dict`・`--model-path` と、出力・チェックポイント・メタデータ・`--cache` のどれかが同じファイル（シンボリックリンク・ハードリンクを含む）なら、何も書かずに拒否する（終了コード 2）。`--overwrite` でも入力は上書きしない。
- Ctrl+C（SIGINT）や SIGTERM（Slurm の時間切れなど）で止めた場合は、書いている途中のレコードを書き終えてからチェックポイントを書いて終わる（終了コード 130 / 143）。2 回目のシグナルではすぐに止める（それでもチェックポイントは整合している）。
  SIGKILL などで強制終了した場合も、最後のチェックポイントが残る（その後に書かれた出力は再開時に切り捨てる）。どちらも `--resume` で続きから処理できる。
- 書き込みのエラー（ディスクの空き不足、マウントの切断、権限）は、メッセージを出して終了コード 1 で止まる。最後のチェックポイントは有効なので、原因を直して `--resume` で続けられる。どの終わり方でも、ファイル・スレッド・モデル・キャッシュの DB は解放する。
- ファイル入力は開始時（再開時を含む）とファイル出力の完了前に全体の SHA-256 を照合する。処理中の入力は変更しないこと。
  ハッシュのない旧チェックポイントからは再開できない。並列時の一時展開には出力先の `.parts` 内に空き容量が必要。
  強制終了で残った一時展開ファイルは、同じ出力で次に並列処理するときにロック取得後に回収する。
- チェックポイントのたびに、入力ファイルのサイズと更新時刻を開始時と比べる。処理中に入力が変わったら、終了コード 1 で止める（新旧の内容が混ざるため、最初からやり直す）。
- 完了したらチェックポイントを消す（残すには `--keep-checkpoint`）。
- 再開の条件（チェックポイント形式 2、pymecari 0.3.0 以降）: チェックポイントには、入力ファイル（パス・サイズ・更新時刻・SHA-256・形式・圧縮・`--text-field`）、
  出力の設定（形式・`--fields`・`--prosody-style`・`--on-error`、Parquet / Arrow なら `--row-group-size`）、モデル（名前・リリース・SHA-256。`--model-path` ならファイルの SHA-256）、
  ユーザー辞書の SHA-256、pymecari の版、ネイティブライブラリの版と上流コミット（`build_info()`）、Parquet / Arrow を使うなら pyarrow の版を記録する。
  `--resume` はこれを今の実行と比べ、1 つでも違えば拒否する。モデルの新しいリリースや、同じパスに置き換えたモデルファイル、
  pymecari の更新の前後で出力が混ざることはない。`--threads`・`--batch-size`・`--checkpoint-every`・`--progress`・`--cache` は出力を変えないので、変えて再開してよい。
- 0.2.x のチェックポイント（形式 1）は拒否する。モデルの SHA-256 やライブラリの版を記録していないため、版の違う出力が混ざるおそれがある。
  その版の pymecari で最後まで処理するか、チェックポイントと出力を消して最初からやり直す。壊れたチェックポイントも拒否する。
- `--limit N` は、出力の先頭からの入力件数（再開前の分を含む）。上限で止まった実行は、チェックポイントを残していれば（`--keep-checkpoint`）、
  より大きい `--limit`（または指定なし）と `--resume` で続きを処理できる。処理済みの件数より小さい `--limit` は拒否する。
- `--resume` なしで実行すると、同じ出力の古いチェックポイントとメタデータを先に消す。
- 圧縮していない TXT・JSONL・CSV・TSV のファイルでは、チェックポイントに最後のレコードが終わる入力のバイト位置と行番号
  （`input_offset`・`input_lines`）も書く。`--resume` はそこまで seek して読み始め、処理済みのレコードを再解析しない
  （CSV/TSV はヘッダー行だけを先頭から読む。`--workers` のシャードも同じ）。入力の壊れたレコードのメッセージの行番号は、再開後もファイルの先頭から数える。
  圧縮した入力と、この 2 つが無いチェックポイントは、これまでどおり先頭から読み直して処理済みの件数を飛ばす（Parquet / Arrow は §3.2）。
  実際のライブラリでの確認（2026-12-19、WSL2 Ubuntu 24.04、Ryzen 9 5900X、Python 3.12.3、`prons_pitch`、`--fields pron -t 24 --checkpoint-every 1000`）:
  40 万行の JSONL を 65 秒で SIGTERM して止め（24〜27 万件で停止）、`--resume` した出力は、中断しなかった出力とバイト単位で一致した（seek する版、しない版とも）。
  <!-- TODO(verify): 再開までの時間の差は未計測（40 万行では読み直しも 1 秒未満。差が出るのは数千万行以上の入力）。 -->
- `--cache` のキーは、文の UTF-8 の SHA-256 と、結果に影響する設定（モデルと点字用補助モデルの SHA256、`--fields`、`--prosody-style`、ユーザー辞書、pymecari とネイティブライブラリの版）。設定が違う実行は別の名前空間に入るので、1 つのファイルを共有できる。解析エラーは保存しない。出力は、キャッシュを使わない場合とバイト単位で同じ。入力を数千件ずつの塊で読み、塊の中でキャッシュに無い文だけを解析するので、メモリ使用量は塊の大きさで決まる。SQLite の WAL モードを使うので、複数のプロセスから同じファイルを使える（書き込みは順番待ちになる）。重複の多いデータや、設定を変えずに何度も作り直すデータで効く。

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

  **重複率ごとの初回（キャッシュファイルが空）の時間**（2026-12-19、同じ環境、`--fields pron,accent -t 24`、2 万行。
  合成コーパスから異なる文を選び、重複率 d % なら 2 万 ×（100 − d）% 種類の文を並べ、残りをその中から無作為に選んで混ぜた。100 % は 1 種類だけ）。
  変更前（develop `9a27cc7`）は、同じ塊（`--batch-size` × 8 件）の中で重複した文も、キャッシュに無ければ毎回解析していた。
  変更後は、塊の中で重複した文を 1 回だけ解析する。変更前・後を、毎巡で順序を入れ替えて 4 巡測った中央値（範囲）:

  | 重複率 | キャッシュなし | `--cache` 変更前 | `--cache` 変更後 |
  |---:|---:|---:|---:|
  | 0 % | 11.3 秒（11.1〜11.7） | 14.7 秒（12.7〜41.7） | 16.1 秒（12.5〜21.9） |
  | 25 % | 11.3 秒（11.2〜14.5） | 13.4 秒（11.5〜14.8） | 15.6 秒（11.3〜18.6） |
  | 90 % | 10.6 秒（10.3〜13.5） | 9.8 秒（8.5〜14.2） | 5.7 秒（4.0〜8.0） |
  | 100 % | 9.7 秒（9.2〜13.1） | 8.8 秒（7.8〜11.8） | 1.3 秒（1.2〜1.5） |

  - 出力は、重複率ごとに 3 通りともバイト単位で一致した。
  - 「キャッシュなし」は最初の 3 巡（別の実行）の値。この日は同じ PC の別の処理で値が大きく揺れた（41.7 秒など）。
  - 0〜25 % では、変更前・後の差は範囲が重なっていて、はっきりしない。重複の少ないデータでは、`--cache` の初回は保存のぶん
    キャッシュなしより遅い。90 % 以上では変更後が速く、100 % では変更前の約 7 倍速い。

実測（WSL2 / Ubuntu 24.04、AMD Ryzen 9 5900X 12 コア 24 スレッド、Python 3.12.3、`prons_pitch`、`-t 24`、合成コーパス `benchmarks/data/generated/synth-*.txt`）:

| 入力 | `--fields` | 時間 | 件数/秒 | 最大 RSS |
|---|---|---:|---:|---:|
| 10 万文 | `pron,accent` | 43.1 s | 2,318 | 147 MiB |
| 100 万文 | `pron` | 366.5 s | 2,728 | 144 MiB |

- 実在の文（JSUT basic5000 の 5,000 文、平均 29 文字。2026-12-19、develop、`models-20261217`、3 回の中央値（範囲）。起動とモデルの読み込みを含む）:
  `--fields pron` 1.08 秒（0.97〜1.19）、`--fields pron,accent` 2.06 秒（1.79〜5.51）。5,000 文では起動の時間が大きく、
  件数/秒は上の大きな入力と比べられない。独立した Wikipedia 100 万区間の追加実測は [新しいレポート](benchmarks/2026-12-22/README.md)を参照。
- 最大 RSS は件数によらずほぼ一定（ストリーミング処理のため）。
- 10 万文の出力の `pron` は、Python API の `reading_batch` の結果と全件一致した。
- 再開した場合の出力は、中断しなかった場合の出力とバイト単位で一致した（10 万文）。中断は 3 通りで確かめた。
  - SIGTERM（終了コード 143）。
  - SIGKILL（チェックポイントは 5,000 件ごと）。
  - ユニットテストで、Ctrl+C に相当する `KeyboardInterrupt`。
- 速度は Python 側の出力処理（JSON の組み立てと書き込み）で頭打ちになる。これより速くするには、入力を分けて複数プロセスで処理する（§4、`--workers`）。

`pymecari analyze "今日はいい天気です。"` は 1 文ずつ JSON を出す。`pymecari info` は、版・ネイティブライブラリ・キャッシュの場所と、
使える CPU の内訳（`cpu`: affinity、cgroup の CPU 上限、`PYMECARI_NUM_THREADS`、`--workers auto` の割り当て）を表示する。

### 3.1 目標メモリ予算

```bash
pymecari preprocess data.parquet -o out.parquet --workers auto --memory-limit 2GiB
pymecari info  # memory: 物理メモリと cgroup の利用可能量（バイト）
```

`--memory-limit` は **OS レベルの厳密な上限ではなく、起動時の目標予算**。モデルの共有、出力項目、
キャッシュの検索バッファ、出力行グループを考慮した推定値で、自動ワーカー数とバッチサイズを抑える。
選んだ設定と推定量を表示し、完了時のメタデータにも残す。明示したワーカー数は黙って減らさず、最低推定量が
収まらなければ出力を作る前に終了コード 2 で止める。`--workers auto` は指定なしでも利用可能メモリを見る。
CPU 数を再分配するため、ワーカー数が減れば、既定のスレッド数は増える場合がある。

Linux は `MemAvailable` と cgroup v1 / v2 の各親グループの「上限 − 現在使用量」を照合し、
Windows は `GlobalMemoryStatusEx`、macOS は `vm_stat` を使う。取れなければ CPU の予算だけで決める。
mmap を使うモデルは 1 回分として推定する。`PYMECARI_MMAP=0` ならワーカーごとに数える。
推定値は実測ピークではなく、mmap のフォールバック、長文、大きい入れ子列、ネイティブの一時領域、
他プロセスの増加で超えることがある。RSS の動的制御、Arrow 行グループの自動縮小、巨大レコードの拒否、
SQLite のディスク容量制限は未実装。厳密な隔離は OS・コンテナ側で余裕を持って設定し、チェックポイントを残す。
予算は出力の意味を変えないため、`--resume` で変更できる。

### 3.2 Parquet / Arrow と圧縮された入力

Parquet と Arrow IPC（`.arrow`・`.feather` のファイル形式。入力はストリーム形式 `.arrows` も可）を直接読み書きできる。
pyarrow が必要（`pip install "pymecari[parquet]"`、`[arrow]` も同じ）。pyarrow は、これらの形式を使うときに初めて読み込む。
`pip install pymecari` だけなら追加の依存はなく、pyarrow が無いままこれらの形式を指定すると、インストール方法を示して終了コード 2 で止まる。

```bash
pip install "pymecari[parquet]"
pymecari preprocess data.parquet -o out.parquet --fields pron,moras,accent
pymecari preprocess data.parquet -o out.jsonl          # Parquet → JSONL
pymecari preprocess corpus.jsonl.gz -o out.parquet     # 圧縮 JSONL → Parquet
pymecari preprocess data.parquet -o out.parquet --resume
pymecari preprocess data.parquet -o out.parquet --workers auto
```

- **並列処理**: Parquet の Row Group、Arrow IPC ファイルの RecordBatch の境界で連続した行範囲に分ける。
  `--workers auto` と組み合わせられる。既定はワーカー数の最大 4 倍のシャード（`--shards N` で変更できる）で、
  空いたワーカーへ順番に割り当てる。入力の境界が少なければシャードも少なく、単一の巨大な Row Group は分割しない。
  ワーカーは入力の行番号と処理済み Arrow 部品を記録し、再開時には完了シャードと途中のチェックポイントを再利用する。
  最終出力は部品を順番に読み、単一プロセスと同じ処理で組み立てる。同じ入力・設定・pyarrow 版ならバイト一致する。
  Parquet のバイト連結はしない。ワーカーごとの最終ファイルを作らないため、組み立ての重複も避けられる。
- 並列時も列・型・null・入れ子・メタデータは既存の Arrow 経路で保持する。行グループの境界は Parquet のフッターで求める。
  Arrow IPC は境界の探索と各ワーカーの開始行までのスキップで、バッチを 1 つずつ読む。IPC ストリーム（`.arrows`）は
  親プロセスが RecordBatch 単位で一時 IPC ファイルへ変換してから並列処理する（展開後ファイル分の空き容量が必要）。
  テキスト入力から Parquet / Arrow 出力への並列変換は、
  親プロセスが単一プロセスと同じ規則でスキーマを推定してから worker に共有する。gzip / zstd / XZ 入力は親プロセスが一時ファイルへ
  順に展開してからシャードに分ける（展開後の入力を置く空き容量が必要）。`--input-file` で複数の同形式テキストを明示順に連結できる。
  Parquet / Arrow の複数入力も、PyArrow で RecordBatch を一時ファイルへ順に書き出してから処理する。
  schema・列 metadata が一致しない入力は拒否する。Arrow staging では dictionary 列の値を保持したまま通常の値型へ正規化する。
  詳細な状態・残る検証は [入出力の対応表](audit/dataset-matrix.md)。

- **入力**: レコードバッチ（Parquet は行グループ）ごとに読み、全行を読み込まない。行バッファは入力の行グループや
  `--row-group-size` の影響を受けるが、フッターと部品一覧のメタデータはグループ数・チェックポイント数とともに増える。
  総メモリが完全に一定とは限らない。Parquet は標準入力から読めない（フッターを読むため）。Arrow IPC のストリームは標準入力から読める。
- **列と型**: 入力の列はすべて、順序・型・null・入れ子（list、struct など）・列とスキーマのメタデータを保ったまま出力する。
  テキストの列は文字列型（`string`・`large_string`・`string_view`、その辞書型）であること。テキストが null の行は壊れた入力レコードとして
  `--on-input-error` に従う（`row N: field 'text' is null`）。出力する項目と同じ名前の列は、CSV と同じく `--replace-fields` が無ければ拒否し、あれば元の列を除いて生成した列を末尾に置く。
- **生成する列の型**:

  | 項目 | Arrow の型 |
  |---|---|
  | `pron`・`normalized_text`・`error` | `string`（`error` は解析できた行では null） |
  | `moras`・`phonemes`・`prosody` | `list<string>` |
  | `accent_phrases` | `list<struct<pron: string, accent_type: int32, mora_count: int32>>`（`accent_type` は null になりうる。0 は平板） |
  | `tokens` | `list<struct<…>>`。欄は `Token.to_dict()` と同じ順（オフセットは `int32`、`semiotic_type` は null になりうる）。`pron_parts` は `list<struct<pron, moras: list<string>, is_special, is_foreign_script, has_accent, phrase_start, accent_type: int32>>` |

  `--on-error record` で解析できなかった行は、生成する列が null で、`error` に理由が入る。
- **Arrow IPC の出力**: IPC ファイル形式は 1 つの列に辞書を 1 つしか持てないので、辞書型（dictionary）の列は値の型に戻して書く。Parquet の出力は辞書型のまま。
- **JSONL / CSV / TXT → Parquet / Arrow**: TXT は `text`、CSV/TSV はヘッダーの列（すべて文字列。列が足りない行は null）。
  JSONL は**先頭 1,000 件**から列と型を決める（キーの初出順。整数と小数が混ざれば double、先頭 1,000 件で常に null のキーは string）。
  それより後のレコードに、決めた列に無いキーや、型の違う値（例: 整数の列に文字列）があると、壊れた入力レコードとして `--on-input-error` に従う。
  リストやオブジェクトの中身の型の違いは、出力を書くときに分かり、その行を示して止まる（終了コード 2）。
  先頭 1,000 件の中で型が混ざっているキーは、1 つの列にできないので最初に止まる。そうしたデータは JSONL のまま出力するか、型を決めてから Parquet に変換する。
  テキスト入力の不正な UTF-8（孤立したサロゲート）は Arrow の文字列にできないので、U+FFFD に置き換える。
- **Parquet / Arrow → JSONL / CSV**: JSON に無い型は文字列にする（日付・時刻は ISO 8601、Decimal は 10 進の文字列、バイナリは base64）。
  CSV では文字列のリストを空白区切り、それ以外の入れ子の値を JSON で書く（生成する列と同じ）。
- **圧縮された入力**: TXT・JSONL・CSV・TSV は gzip・XZ（標準ライブラリ）と zstd で圧縮されていてもよい。既定では先頭のバイトで判定する（拡張子は見ない）。
  `--workers` を指定すると、圧縮バイトを直接分割せず親プロセスが一時的な非圧縮ファイルへストリーム展開してから処理する。
  展開後の入力とシャード出力を置く空き容量が必要で、容量不足時はワーカー開始前に停止し一時ファイルを削除する。
  中断後の `--resume` では元の圧縮入力から再展開し、元ファイルのサイズ・更新時刻・SHA-256 のいずれかが変わっていれば拒否する。出力の圧縮には対応しない
  （`-o out.jsonl.gz` は拒否する）。圧縮して保存するなら Parquet を使うか、`-o -` の出力を `gzip` などに渡す（標準出力では再開できない）。

#### Parquet / Arrow の出力と再開の仕組み

Parquet はファイルの末尾にフッター（行グループの一覧）を書く形式で、テキストのように途中まで切り詰めて追記することができない。そこで次のようにしている。

1. 出力は、まず `<出力>.parts/` に Arrow IPC ストリームの部分ファイル（`part-000000.arrows`、…）として書く。
   部分ファイルは `*.tmp` に書き、チェックポイントのたびに閉じて fsync し、名前を変えて確定する。
2. チェックポイント（`<出力>.ckpt.json`）には、確定した部分ファイルの名前・行数・バイト数と、出力の行数（`output_rows`）、
   Parquet / Arrow の入力なら入力の行数（`input_rows`、null で落とした行を含む）を書く。
3. 完了したら、部分ファイルを順に読んで `<出力>.tmp` に書き、名前を変えて `<出力>` にする。このとき行グループ（Arrow はレコードバッチ）を、
   ちょうど `--row-group-size` 行ずつに組み直す。各列は 1 つの連続した配列にコピーしてから書く。
   そのため、出力ファイルの中身は、どこで中断したか（部分ファイルの切れ目）によらず、行の内容だけで決まる。
4. 完了後は、部分ファイルとチェックポイントを消す。`--keep-checkpoint` なら両方を残す（`--limit` を増やして続けるため。ディスクは出力のほぼ倍を使う）。

再開（`--resume`）するときは次のようにする。

- チェックポイントに載った部分ファイルの有無とバイト数を確かめ、それより後に書かれたもの（確定前に落ちた `*.tmp` や、名前を変えた直後にチェックポイントを書く前に落ちたもの）を消して、続きの番号から書く。
  出力を読み直すことはない。
- 入力は、チェックポイントの `input_rows` 行目から読む。Parquet は、それより前の行グループをフッターの行数だけで飛ばし、中身を読まない
  （行グループの途中からなら、その行グループだけ読んで先頭を捨てる）。Arrow IPC はレコードバッチ単位で飛ばす（圧縮されたバッチは展開される）。
  圧縮されたテキスト入力は、ワーカー実行では毎回一時ファイルへ展開して同じシャード境界を再構成する。
  単一プロセスでは従来どおり先頭から展開して件数を数え直す（解析はしない）。
- 完了したチェックポイントがあり、組み立ての途中で止まっていた（`"assembled": false`）場合は、組み立てだけをやり直す。
- 出力の行グループの大きさ（`--row-group-size`）と pyarrow の版もチェックポイントの設定に入る（出力のバイト列が変わるため）。違えば再開を拒否する。

確かめたこと:

- ユニットテスト（偽のエンジン）で、行グループの途中・境界を含む 4 か所で中断（`KeyboardInterrupt`、SIGINT、SIGTERM）して再開した出力が、
  中断しなかった出力とバイト単位で一致した（Parquet・Arrow・JSONL の出力）。書き込みエラー・組み立て中の中断・残った部分ファイルも確かめた。
- 実際のライブラリと `prons_pitch` で、2 万行の Parquet（行グループ 3,000 行）を `--fields pron,moras,accent,prosody` で処理し、
  SIGINT で止めて再開した出力と、SIGKILL で強制終了して再開した出力が、中断しなかった出力とバイト単位で一致した。
  同じ内容の gzip 圧縮 JSONL から作った Parquet、Parquet から作った JSONL とも、生成した列の値が一致した
  （2026-12-19、WSL2 Ubuntu 24.04、Ryzen 9 5900X、Python 3.12.3、pyarrow 26.0.1）。
- 速度とメモリ（2026-12-19、同じ環境、`prons_pitch`、`--fields pron,accent --threads 24`、10 万行（`synth-100000.txt`）。
  入力は同じテキストを `{"id", "text"}` の JSONL と、行グループ 1 万行の Parquet にしたもの。3 回の中央値（最小〜最大）。RSS は `/usr/bin/time` の最大値）:

  | 入力 → 出力 | 秒 | 最大 RSS MiB | 出力サイズ |
  |---|---:|---:|---:|
  | JSONL → JSONL | 53.2 (52.5–54.8) | 140 | 106.4 MB |
  | Parquet → Parquet | 49.4 (48.8–52.0) | 295 | 15.2 MB |
  | JSONL → Parquet | 52.6 (49.1–53.3) | 243 | 15.2 MB |
  | Parquet → JSONL | 50.3 (49.3–53.3) | 218 | 106.4 MB |

  速度は形式によらずほぼ同じ（解析が大半を占める）。Parquet を使うと pyarrow の分だけ RSS が 78〜155 MiB 増え、
  出力は JSONL の約 1/7 になる（Parquet の既定の snappy 圧縮）。

### 3.3 文脈付き辞書の差分を確認する（0.6）

辞書を更新するときは、前の版を残して[文脈付き辞書](API.md#context-dependent-dictionaries-06)の新しい版を保存します。例えば「目下の人」の「目下」だけを「めした」にするには、次のように指定します。

```python
from pymecari import ContextDictionary, ContextRule

before = ContextDictionary([ContextRule("目下", "もっか")])
after = ContextDictionary([*before, ContextRule("目下", "めした", right="の人")])
before.save("before.context.json")
after.save("after.context.json")
```

`pymecari.review`（利用例は `examples/review_readings.py`）はモデルを読み込まず、辞書を変更したときの適用規則を比較します。入力は一意の空でない文字列 `id` と文字列 `text` を含む JSONL または Parquet です。出力先は新しいファイルを指定します。`review()` は、規則の根拠を `before` / `after` に保存し、解決済みの差分だけを `reprocess=true` として選びます。競合は `conflict=true` で残り、自動再処理には含めません。

```sh
python examples/review_readings.py input.jsonl before.context.json after.context.json \
  --report review.jsonl --changed changed.jsonl
pymecari preprocess changed.jsonl -o updated.jsonl --user-dict after.context.json
```

- `review.jsonl` には規則が変わった行と競合が残る行が入ります。`before` と `after` は、原文上の位置（Python の文字位置）、選ばれた規則と読み指定を収めた JSON 文字列です。`conflict` が真の場合は規則の優先度が同じで読みかアクセントが異なり、その範囲を辞書で強制しません。行内に競合が1つでもあれば、以前の読み指定が外れた場合も含めて自動再処理から除外します。競合を解消してから、最初の辞書と再比較してください。
- `changed.jsonl` は有効な読み指定またはアクセント指定が変わった行（`reprocess` が真）の `id` と `text` だけを含みます。行 ID で元データに対応付け、再計算結果を確認してください。入力や元の解析結果は上書きしません。
- 出力はそれぞれ拡張子を `.parquet` にすると Parquet にできます。Parquet では PyArrow が必要です。出力先はハードリンクを作成できるファイルシステムに限ります。照合用のメモリは一意の ID 数に応じて増えます。
- この方法は、同一の入力、モデル、設定で、変更点が辞書だけの場合に使えます。本文やモデルを変更した場合は全件を再計算します。辞書の内容を変更した後は古いチェックポイントから再開できません。

### 3.4 確認済みの訂正を辞書に追加する（0.6）

「目下の人」を「めしたのひと」と読ませる例です。前節の `before.context.json` を使い、次の 2 行を `input.jsonl` に保存します。

```jsonl
{"id":"a","text":"目下の人"}
{"id":"b","text":"目下の課題"}
```

人が確認した訂正だけを `approved.jsonl` に記録します。元の行 ID と全文を残し、訂正の根拠を `reason` に書きます。ライブラリの `pymecari.review.apply()`（利用例は `examples/apply_corrections.py`）は、履歴を検証してから新しい辞書を原子的に作ります。必要な場合だけ整数の `priority` と真偽値の `boundary` も指定できます。訂正履歴そのものは上書きせず、同じ履歴を再実行して検査できます。

```jsonl
{"id":"a","text":"目下の人","start":0,"end":2,"surface":"目下","pron":"めした","right":"の人","approved":true,"reason":"上下関係を表す名詞"}
```

- `start` と `end` は正規化前の Python 文字位置です。`text[start:end]` が `surface` と一致することを確認します。
- `left` と `right` は直前・直後の文字列です。少なくとも片方を指定します。使わない側は空文字にするか列ごと省略します。
- `pron` はひらがなと長音符で指定します。`accent_type` は省略または `null` で指定なし、`0` で平板です。
  核の位置は 1 からモーラ数までです。「きょー」は 2 モーラなので 3 は取り込み時に拒否します。
  訂正行と ID を確認して履歴を修正してください。エラー時は新しい辞書を保存しません。
- 入力と訂正履歴はそれぞれ Parquet でも渡せます。行 ID は元データで一意にします。同じ行の複数箇所を訂正するときは範囲ごとに履歴を作ります。

```sh
python examples/apply_corrections.py input.jsonl approved.jsonl before.context.json reviewed.context.json
python examples/review_readings.py input.jsonl before.context.json reviewed.context.json \
  --report decisions.jsonl --changed selected.jsonl
```

未承認の訂正、本文の変更、該当 ID の欠落、競合などで訂正が適用できない場合は、新しい辞書を作らずに終了します。元の辞書と履歴は残ります。新しい辞書に保存するのは規則だけです。訂正した行以外にも同じ文脈の規則が適用されるため、`decisions.jsonl` で影響範囲を確認してください。この例では `selected.jsonl` に行 `a` だけが入ります。

### 3.5 大規模な要確認行のSQLiteサイドカー

`pymecari review-dataset` は、JSONLまたはParquetを全件メモリへ読み込まず、
SQLiteへ逐次登録します。入力の `id` は空でない一意な文字列である必要があります。
既定では各行を `Analyzer.analyze_nbest` と `Analyzer.analyze_ambiguity` で評価し、
候補、候補の生スコア、曖昧な範囲（元の Python 文字オフセットを含む）を sidecar に
保存します。生スコアは確率や校正済み信頼度ではないため、信頼度の閾値による自動選択は
行いません。候補の読みが一致しない範囲、エラー行を `pending` として記録します。
これは要確認の抽出であり、モデルの候補を正解と判定する機能ではありません。

```bash
pymecari review-dataset out.jsonl --database review.sqlite \
  --model prons_pitch --candidates 5
pymecari review-dataset --database review.sqlite --status pending --limit 100
pymecari review-dataset --database review.sqlite --set-status row-42=approved
pymecari review-dataset --database review.sqlite --status pending --export pending.jsonl
```

既に候補を含む推論結果を再評価せず登録する場合は `--no-analyze` を指定します。
`--offline` はモデルの新規ダウンロードを禁止し、`--model-path` はローカルモデルを
使用します。再開時には入力SHA-256だけでなく、モデル情報と候補数を含む設定 fingerprint
も照合します。変更する場合は `--replace` を明示してください。sidecar の更新は1行ずつ
行い、途中で停止しても既に保存した人手判断を保持します。

同じ入力を再度指定すると、入力SHA-256とモデル・設定 fingerprint が一致する場合だけ更新されます。既存の
`approved`、`rejected`、`deferred` の判断は維持されます。別の入力に切り替える
場合だけ `--replace` を指定してください。エクスポートは新しいファイルへ原子的
に書き込み、既存ファイルを上書きしません。SQLiteのインデックスは `status` と
入力順でページングできるため、レビュー画面やバッチ処理は必要な範囲だけ取得
できます。

#### 候補から訂正を確定して辞書へ取り込む

sidecar の候補はそのまま訂正として取り込まず、人が `start`、`end`、`surface`、
`pron` を選び、`approved: true` を付けた訂正 JSONL を作ります。`start`/`end` は
sidecar の曖昧範囲にある元文の Python 文字オフセットをそのまま使います。

```json
{"id":"row-42","text":"生物を読む","start":0,"end":2,"surface":"生物","pron":"せいぶつ","reason":"human-reviewed","approved":true}
```

このファイルは通常の訂正取り込みで検証されます。

```bash
python examples/apply_corrections.py input.jsonl approved.jsonl before.context.json reviewed.context.json
```

`pron` を選ばずに `approved` にするだけでは訂正になりません。`apply_corrections.py`
は本文、範囲、表記、読み、承認状態を検証し、無効な選択では辞書を書き換えません。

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
pymecari preprocess corpus.txt -o out.jsonl --fields pron,accent --workers auto   # CPU 予算から決める（メモリも考慮）
pymecari preprocess corpus.txt -o out.jsonl --fields pron,accent --workers 4 --resume   # 続きから
```

1 つの入力を N 個のシャードに分け、それぞれをワーカープロセスで処理し、最後に順番どおりにつなげて `out.jsonl` を作る。
出力本体は、同じ入力・出力設定・PyArrow 版なら `--workers` なしの場合とバイト単位で同じになる。
`out.jsonl.meta.json` は並列設定・メモリ計画・キャッシュヒット数など実行ごとの値を含むため、バイト一致の対象ではない。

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
  `manifest.json` にエラーとワーカーの終了状態（`exit_status`）を記録する。親プロセスの終了コードは入力エラーなら 2、それ以外の失敗なら 1。
  最後のチェックポイントを書いた直後にワーカーがクラッシュした場合も、その実行では出力を結合しない。
  原因を直して `--resume` すると、チェックポイントと出力のサイズ（列形式では行数も）を照合し、完了済みのシャードを再利用する。
- **進み具合**: `--progress SEC` では、全ワーカーの合計の件数・件数/秒・入力を読んだ割合・残り時間の見込み（この実行で読んだバイト数/秒から計算）・終わったシャードの数を出す。
- ワーカーは `spawn` で起動する（Linux・macOS・Windows で同じ）。親がモデルと展開済みの `.bin` を 1 回だけ用意し、各ワーカーはそれを mmap するので、
  読み取り専用ページを共有できる。`PYMECARI_MMAP=0` の場合はプロセスごとに読み込む。点字の逆変換にはモデルが不要。
- 次の場合は、理由を表示して拒否する（終了コード 2）。
  - 標準入力・標準出力・`--limit`。
- gzip / zstd / XZ と Arrow IPC ストリームは、並列処理では親が一時ファイルへ変換してから読み込む。
  入力の展開先と出力先の両方に空き容量が必要。圧縮ストリームの任意のバイト位置から復号はしない。
- `--cache` は全ワーカーで共有できる（SQLite の WAL）。

確認したこと（2026-12-19、WSL2 Ubuntu 24.04、AMD Ryzen 9 5900X、Python 3.12.3、`prons_pitch`、`--fields pron,accent`）:
`benchmarks/gen_corpus.py --n 50000` の 5 万行（SHA256 `54c8e106…`）と、それを JSONL・CSV（一部の欄が複数行）にしたものを
`--workers 4 -t 1` で処理し、`--workers` なし（`-t 4`）の出力と 3 形式ともバイト単位で一致した。
結合テスト（`tests/integration/test_preprocess_workers.py`）では、SIGTERM で止めて `--resume` した出力の一致も確かめている。
この段落は 2026-12-19 の測定記録。候補版の Windows/Linux 実モデル・列指向処理と、
6 種類の wheel の追加検証は [対応環境](PLATFORMS.md)と[配布物の検証記録](audit/platform-compatibility.md)に記録する。

**速度とメモリの実測**（2026-12-19、WSL2 Ubuntu 24.04、AMD Ryzen 9 5900X 24 論理 CPU、Python 3.12.3、`prons_pitch`（models-20261217）、
`benchmarks/data/generated/synth-100000.txt` の 10 万行、`benchmarks/bench_preprocess_workers.py --repeat 3`。中央値（最小〜最大）。
PSS は全プロセスの合計の最大、RSS は 1 プロセスの最大。`W × T` は `--workers W -t T`、`0 × 24` は `--workers` なしの `-t 24`）:

| `--fields` | W × T | 秒 | 件/秒 | PSS 合計 MiB | 最大 RSS MiB |
|---|---|---:|---:|---:|---:|
| `pron,accent` | 0 × 24（基準） | 44.1 (38.1–46.8) | 2,266 | 136 | 142 |
| `pron,accent` | 2 × 12 | 31.3 (28.9–36.3) | 3,195 | 202 | 114 |
| `pron,accent` | **4 × 6** | **27.3 (25.0–32.4)** | **3,656** | 282 | 99 |
| `pron,accent` | 6 × 4 | 28.7 (26.2–33.1) | 3,482 | 361 | 94 |
| `pron,accent` | 8 × 3 | 29.8 (27.7–33.3) | 3,358 | 440 | 92 |
| `pron,accent` | 12 × 2 | 30.2 (28.4–32.5) | 3,311 | 603 | 90 |
| `pron,accent` | auto（4 × 6） | 30.9 (28.8–32.4) | 3,237 | 281 | 99 |
| `pron` | 0 × 24（基準） | 26.2 (25.8–26.2) | 3,820 | 125 | 131 |
| `pron` | 4 × 6 | 25.1 (24.8–27.4) | 3,977 | 237 | 88 |
| `pron` | 12 × 2 | 25.6 (25.5–26.8) | 3,906 | 466 | 78 |
| `pron` | auto（4 × 6） | 25.5 (25.4–26.0) | 3,917 | 238 | 88 |

- すべてのレイアウト・すべての回で、出力は基準とバイト単位で一致した。
- 全結果が要る `--fields`（ここでは `pron,accent`）では、1 プロセスの結果の組み立て（Python）が上限になる。`--workers` はそれを分け、
  4 × 6 で 1.6 倍になった。`1 × 24` は基準と同じ（43.1 秒）。
- `--fields pron` は、1 プロセスですでに CPU を使い切っているので、`--workers` でも変わらない（3,700〜4,000 件/秒）。
- メモリは、ワーカー 1 つあたり PSS で約 40〜50 MiB 増える（モデルは mmap で共有）。

**CPU の割り当て**: 使える CPU の数（`PYMECARI_NUM_THREADS`、なければ CPU affinity を cgroup の CPU 上限で抑えた数。cgroup v2 の `cpu.max` と
v1 の `cpu.cfs_quota_us` に対応し、親の cgroup の上限も見る）を予算として、`--workers auto` は `max(1, CPU 数 ÷ 6)` 個のワーカーにし、
スレッドを均等に配る（1 ワーカー最大 32）。ここからメモリ予算に応じてワーカー数・バッチサイズを減らし、
スレッドを再配分する。`info` の CPU 欄の提案と実行時の最終設定は異なる場合がある。6 スレッドは、上の表（24 論理 CPU で全結果なら 4 × 6 が最速）による。
ワーカー × スレッドが CPU の数を超えると、警告を出して（そのまま）実行する。
<!-- TODO(verify): auto の割り当ては 24 論理 CPU の 1 台でしか測っていない。 -->

**メモリの目安**（上の実測から）: 1 プロセスあたり 50〜60 MiB ずつ増え、モデル本体は mmap で共有される。
1,000 万文の実測（§4.0）では、`--fields pron,accent -t 6` の各プロセスの最大 RSS は 98〜100 MiB だった。
`--workers N` では、これに親プロセス（解析はしない）が加わる。メモリの少ない環境では、この値（`-t 6` のとき 1 プロセス約 100 MiB）から
ワーカーの数を決める。スレッドを増やすと、スレッドごとの作業領域の分だけ増える。

**速度の測り方**（他の計測と同時に動かさない）:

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

モデルの移送は[キャッシュの書き出しと取り込み](API.md#model-cache-management)を参照してください。
モデルのキャッシュ、`preprocess --cache` の処理結果、再開用のチェックポイントは別々に管理します。
大規模処理の例は[開発版の 1,000 万行試験](benchmarks/v0.6.0.md)に入力と出力の照合条件を記載しています。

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
python examples/hf_datasets.py corpus.txt --num-proc 4 --pron-only   # 読みだけ（reading_batch）
```

要点（自分のコードに移すときも同じ）:

```python
import os
from typing import Any

_analyzers: dict[int, Any] = {}

def analyzer() -> Any:                        # プロセスごとに、最初のバッチで作る
    import pymecari

    pid = os.getpid()
    if pid not in _analyzers:
        _analyzers[pid] = pymecari.Analyzer("prons_pitch")
    return _analyzers[pid]

def add_pron(batch, num_threads=None, tag=""):
    return {"pron": analyzer().reading_batch(batch["text"], num_threads=num_threads)}

def prepare_and_map(ds):
    # ここも map の関数のトップレベルには置かず、親でだけ実行する。
    import pymecari
    from pymecari.models import ensure_model_bin, resolve_model

    pymecari.download_model("prons_pitch")
    ensure_model_bin("prons_pitch")
    return ds.map(add_pron, batched=True, batch_size=1000, num_proc=4,
                  fn_kwargs={"num_threads": max(1, (os.cpu_count() or 1) // 4),
                             "tag": (f"pymecari {pymecari.__version__} prons_pitch "
                                     f"{resolve_model('prons_pitch').sha256}")})
```

- 1 つのバッチは、1 回の `analyze_batch` か `reading_batch`（ネイティブのスレッドで並列）で処理します。
  読みだけなら `reading_batch` を使う（結果オブジェクトを作らないので速い）。
- `Analyzer` は pickle できません。`map` の関数から参照する変数に入れて親から渡すのではなく、各プロセスで初めて使うときに作ります
  （プロセス ID ごとに持つので、fork した子は親の `Analyzer` を使いません）。親プロセスでは `download_model` と `ensure_model_bin` だけを済ませ、
  ワーカーが同時にダウンロード・展開しないようにします。展開したモデルは mmap で全プロセスが共有します。
- スレッド数は `fn_kwargs` で渡します。親で設定したグローバル変数は、spawn / forkserver で起動したワーカーには届きません
  （macOS と Windows の既定は spawn）。通常のスクリプトでは、親での準備と `ds.map` を
  `if __name__ == "__main__":` で保護してください。上の短い例は論理 CPU 数を使うため、
  affinity/cgroup の制限がある環境では `pymecari info` の CPU 予算に合わせてプロセスとスレッドを減らしてください。
- `datasets` は `map` の結果をキャッシュし、関数と引数（`fn_kwargs` を含む）から鍵を作ります。関数のコードが同じだと、
  pymecari やモデルを更新しても古い結果が使われうるので、例では pymecari の版とモデルの SHA-256 を `fn_kwargs` の `tag` に入れています
  （関数の中では使わない）。キャッシュを使わないなら `load_from_cache_file=False`。
  `examples/hf_datasets.py` は変換関数のトップレベルにネイティブ Analyzer や pymecari モジュールを保持しません。`datasets` の fingerprint 生成で ctypes の状態を pickle しないよう、pymecari の import と Analyzer の生成をワーカー内に限定しています。`num_proc=2` の実行ではランダム fingerprint の警告は出ませんでした。
- 確認した環境（v0.7 の例）: Windows 11 x64、CPython 3.12.13、datasets 5.2.0、PyArrow 27.0.0。`num_proc=2`、4 行の小規模入力で `--pron-only` を実行し、4 行の `pron` 列を Parquet に書き出しました。pymecari 0.6.0 の公式 DLL とオフラインの検証済みモデルを使ったスモークで、プロセスごとの Analyzer 作成が完了しました。
  合成コーパスの 9,974 行を `--num-proc 4` で処理し、`pron` が `reading_batch` と全件一致しました。
  アクセント型も、先頭の 500 行で `analyze_batch` と一致しました。

大きなデータセット（数百万行以上）や、途中で止まる可能性のある長い処理では、データセットを Parquet に書き出し、
`pymecari preprocess` で処理してから結果を読み込み直すほうが確実です。チェックポイントと `--resume`、`--workers`、ストリーミング（メモリが件数に比例しない）
を使えます（pymecari は `datasets` に依存しません）。

```python
from datasets import Dataset, load_dataset

ds = load_dataset("some/dataset", split="train")
ds.to_parquet("train.parquet")
# $ pymecari preprocess train.parquet -o train.mecari.parquet --fields pron,accent --resume
out = Dataset.from_parquet("train.mecari.parquet")   # 元の列 + pron・accent_phrases
```

- 入力の列はそのまま残り、入力のスキーマのメタデータ（`datasets` の `huggingface` キー）も残す。
  列が増えても、`Dataset.from_parquet` は足した列を含めて読める（`accent_phrases` は `List({'pron', 'accent_type': int32, 'mora_count': int32})`）。
- 確認した環境: WSL2 Ubuntu 24.04、Python 3.12.3、datasets 5.2.0、pyarrow 26.0.1。`Dataset.from_dict` で作った 50 行を
  `to_parquet` → `pymecari preprocess --fields pron,accent` → `Dataset.from_parquet` の順に処理し、元の列と生成した列が読めることを確かめた（2026-12-19）。

## オフラインのコンテナと分散処理

🚧 [Dockerfile](../examples/Dockerfile) は推論と学習で共用します。対象 Linux の wheel を一つだけ空のビルド用フォルダへ置き、使用する Python ベースイメージを digest で指定します。学習時はキットと互換の glibc が必要です。モデルや学習データはイメージに追加しません。
<!-- TODO(verify): Docker / Apptainer / Slurm の実行環境ごとに検証する -->

```bash
docker build -f examples/Dockerfile --build-arg PYTHON_IMAGE="$PYTHON_IMAGE" \
  --build-arg WHEEL_SHA256="$WHEEL_SHA256" -t pymecari-local ./wheel-only
docker run --rm --network none -v "$CACHE:/cache" pymecari-local analyze '今日の天気'
docker run --rm --network none -v "$CACHE:/cache" -v "$DATA:/work" -v "$KIT:/kit:ro" \
  pymecari-local train --train train.jsonl --dev dev.jsonl --tools /kit --output trial
```

`CACHE` は `pymecari cache export` の出力先、`KIT` は検証済みの展開先、`DATA` は作業先です。すべて絶対パスで指定します。実行ユーザーに書き込み権限が必要です。分散処理には同じイメージから SIF を作り、[Slurm の例](../examples/slurm.sh)の `IMAGE`、`CACHE`、`DATA` を設定してください。配列タスクごとに異なる `part-N.jsonl` を割り当て、出力とチェックポイントを共有しないでください。キャッシュは各ノードの一時領域へ複製します。処理後の一時領域の扱いはクラスタの運用に従ってください。

### データフレームの相互変換

Windows 11 x64、AMD Family 25 Model 33、CPython 3.12.13、pandas 3.1.2、Polars 1.35.2、PyArrow 27.0.0 で `examples/arrow_frames.py` の `add_pronunciation` を使い、1,000 行ずつ 100 回、計 10 万行の全列を Arrow、pandas、Polars、Datasets で照合しました。ID、同じ文、空文字、欠損を含む合成データです。各バッチを比較する試験で、全行を一括で載せる場合のピークメモリは未計測です。

### Arrow RecordBatch の直接変換（v0.7）

大きな表を Python のリストへ変換せず、1つの RecordBatch の境界で解析列を追加できます。`pyarrow` はこの関数を呼ぶときだけ必要です。`None` の入力は推論せず `None` のまま残り、入力順序と他の列は保持されます。

```python
import pyarrow as pa
from pymecari import Analyzer
from pymecari.arrow import add_analysis_columns

batch = pa.record_batch({"id": [1, 2], "text": ["東京", None]})
with Analyzer("prons_pitch") as analyzer:
    output = add_analysis_columns(
        batch,
        analyzer,
        fields=("pron", "accent_phrases", "phonemes"),
        num_threads=2,
    )
```

対応する列は `pron`、`normalized_text`、`accent_phrases`、`phonemes`、`prosody`、`tokens` です。既存の同名列は上書きせずエラーにします。これは Arrow C Data Interface のゼロコピーを保証するAPIではなく、選択した解析列だけをArrow配列として構築する境界です。入力全体を `to_pylist()` で保持する必要がないため、RecordBatchを読み出すストリームや `Dataset.map(batched=True)` と組み合わせて使えます。
