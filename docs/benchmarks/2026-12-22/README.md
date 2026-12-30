# v0.4.0 候補の列指向処理・メモリ・復旧の実測

pymecari は Google Mecari の**非公式**コミュニティ製バインディングです。
This report separates measured processing mechanics from release readiness and
linguistic quality. JSON/CSV files here contain the measurements, not target values.

## 条件と再現性

- 2026-12-22 JST、Windows 11 ホスト上の WSL2 Linux x86_64、Ryzen 9 5900X
  12C/24T。WSL 内で 24 CPU、CPU affinity 24、cgroup CPU 上限なし、割当メモリ
  33,607,852,032 bytes。ホスト全体のメモリ量と混同しない。
- CPython 3.12.16（GIL あり）、PyArrow 27.0.0、psutil 7.2.2。
- PyPI 0.3.0 を別環境へ入れ、開発コピーも**同じ 0.3.0 のネイティブライブラリ**で比較。
  clang 22.1.8、ABI 1/minor 4、upstream `00416d6`、モデル `models-20261217`。
  今回は C++ 本体・モデル・コンパイラフラグを変更していない。
- 読み/発音の軽量経路 `--model prons --fields pron`。アクセント推定や全トークン出力の速度ではない。
  CPU 予算を均等配分し、0/1/2/4/8/16 ワーカーでそれぞれ 24/24/12/6/3/1 スレッド。
  `0` は `--workers` を使わない単一プロセス。16 ワーカーでは合計 16 スレッドになる。
- ITA 424 文（public domain、revision と原本 SHA256 は各 JSON）を反復し、空文と
  8 回連結した長文を混ぜた。ID、nullable list/struct 列を付け、**独立した 100 万/1,000 万文ではない**。
  原文は再配布せず実行時に取得する。[利用条件の原本](https://github.com/mmorise/ita-corpus/blob/994844bcac6925c900fd4ab45beab11b0b9ea7bd/README.md)。
- 初期化・チェックポイント・組み立て込みのコマンド全体を計測。生成・モデル取得・少量の
  ウォームアップ・全件検証は計測外。入力は OS ページキャッシュ上にあるため、冷たいディスクの性能ではない。
  1 万/10 万/100 万は 3 回、1,000 万は 1 回。基準をラウンドの先頭/末尾へ交互に置いた。
- 自分の CLI プロセスツリーだけを約 0.5 秒ごとにサンプル。RSS は 1 プロセスの最大、
  PSS/USS はツリー合計の最大で、共有 mmap を RSS の単純合計で数えていない。
  CPU 秒・I/O はサンプル値で、短命なプロセスやサンプル間のピークは取り逃がしうる。
  ホストでは通常の編集・検証作業も行っており、専用の静穏環境での性能保証ではない。

`columnar-*` は実装途中の計測コピー。生成済みバージョン文字列は最初の editable install の値を
引き継ぐため、**各 JSON のモジュール SHA256 が実行コードの識別子**。
`0790cba` を別の作業コピーにチェックアウトし、`snapshot-from-0790cba.patch` を適用すると
このコピーを再現できる（行末の CRLF/LF を除く。適用チェック済み）。これは計測保存用であり、
最新実装に適用するパッチではない。その後のエラー処理・一時出力の衝突保護・メモリ予算は
`final-100k` / `memory-1m-cache` で再確認し、それらのコアのハッシュは `4d6a9de` と照合済み。
さらに後のリンク保護と OS 型チェック修正は別の回帰テストで確認した。測定値を別コミットの
実測と読み替えない。

## 100 万件、キャッシュなし

入力 29,937,922 bytes、28,669,341 文字、1,000 Row Groups。3 回の中央値。
時間の最小/最大、characters/s、CPU 秒、I/O、各回のメモリと時系列は JSON に保存。

| 実行 | 秒（最小〜最大） | 件/秒 | 最大 RSS/1 process MiB | 最大 PSS/合計 MiB | 最大 USS/合計 MiB |
|---|---:|---:|---:|---:|---:|
| 0.3.0、0 workers | 38.692（35.218〜39.458） | 25,845 | 264.6 | 240.6 | 219.3 |
| 開発コピー、0 workers | 36.672（34.399〜37.485） | 27,269 | 274.9 | 249.9 | 227.5 |
| 1 worker | 37.248（35.009〜38.784） | 26,847 | 184.9 | 203.4 | 173.1 |
| 2 workers | 36.922（34.611〜50.200） | 27,084 | 162.6 | 274.6 | 222.1 |
| 4 workers | 36.786（35.068〜39.340） | 27,184 | 144.3 | 381.7 | 324.0 |
| 8 workers | 37.730（36.267〜38.463） | 26,504 | 132.6 | 590.4 | 529.3 |
| 16 workers | 43.404（41.313〜46.562） | 23,039 | 130.3 | 1,024.2 | 960.5 |

**キャッシュなしのこの条件では、有意な並列高速化を示せていない。** 3 回の範囲は重なり、
16 ワーカーは遅い。1 万/10 万件ではプロセスとモデルの起動費が目立つ。
メモリ予算追加後の 10 万件再比較も、0.3.0 3.656 s、開発単一 3.564 s、4 ワーカー
4.784 s（中央値）だった。通常の単一処理が退行したとはこの範囲から判断できない。

## 100 万件、重複キャッシュあり

同じ入力、各回は空の SQLite キャッシュから開始。3 回の中央値。
基準のヒット率は約 98.36 %。複数ワーカーは同時に同じ未登録文を解析することがあり、
ヒット数は単一プロセスと同じではない。各シャードの hit/miss を JSON に保存した。

| 実行 | 秒（最小〜最大） | 件/秒 | 最大 PSS/合計 MiB |
|---|---:|---:|---:|
| 0.3.0、0 workers | 5.106（5.098〜5.203） | 195,865 | 267.4 |
| 開発コピー、0 workers | 5.457（5.152〜5.865） | 183,245 | 256.3 |
| 1 worker | 5.712（5.611〜6.319） | 175,055 | 202.2 |
| 2 workers | 3.975（3.906〜4.024） | 251,556 | 281.8 |
| 4 workers | 3.552（3.488〜3.643） | 281,564 | 401.6 |
| 8 workers | 4.052（3.945〜4.373） | 246,802 | 659.5 |
| 16 workers | 6.524（6.501〜7.132） | 153,286 | 1,155.3 |

この重複中心の条件では 4 ワーカーが基準より速かった。一方、開発単一プロセスは基準より
約 7 % 遅い中央値だった。キャッシュ・起動・I/O の短い計測であり、一律の高速化や精度改善を意味しない。

`--workers auto --memory-limit 512MiB`（追加後のコード、1 回）は 2 ワーカー × 12 スレッド、
batch 1024 を選択。目標 536,870,912 bytes、推定 474,131,904 bytes に対し、実測 PSS
282.4 MiB、USS 227.9 MiB、最大 RSS/1 process 163.7 MiB、4.272 s。
これは 1 条件の予算動作確認であり、OS 上限の保証・全入力の OOM 予防の証明ではない。

### 実際の cgroup v2 上限下の確認

別の追加試験では、既に memory controller が委譲されていた WSL2 の専用子 cgroup に
OS 上限 **1,073,741,824 bytes（1 GiB）**を設定し、キャッシュなしの 100 万件を処理した。
親の制御値は変更していない。`workers auto` は 4 ワーカー × 6 スレッド、batch 1024、
目標 821,519,974 bytes、推定 725,790,144 bytes を選択した。

- 完了 27.114 s（1 回）、全 ID・元列・順序を照合し、出力 SHA256 は上の他の 100 万件と同じ。
- Kernel の `memory.peak` は 769,294,336 bytes（733.7 MiB）。`memory.events` の
  `max` / `oom` / `oom_kill` は前後とも 0。サンプルした合計 PSS の最大は 537.9 MiB。
- 実行コードのハッシュ・制御値・イベントは `cgroup-1m.json` に保存。
  この後の環境には NumPy 2.5.5 / datasets 5.2.0 も入り、初期の比較環境とは異なる。
  この時間やメモリ量を、制限による高速化・退行の A/B 結果としては扱わない。

モデルと OS ページキャッシュは事前に温め、生成・監視は cgroup 外に置いた。
既に他グループへ課金された共有ページもあるため、cgroup の値と RSS/PSS は同じ指標ではない。
**温かいキャッシュでの、この CLI 条件の成功**であり、cold start・巨大レコード・全処理全体・
cgroup v1・長期運転の OOM 不在を保証しない。ライブラリ自身の `--memory-limit` は引き続き助言的な予算。
`bench_memory_cgroup.py` は専用子グループだけを作成・削除し、親 controller の有効化は行わない。

## 1,000 万件とメモリの経過

キャッシュなし、4 ワーカー × 6 スレッド、16 シャード、入力 299,441,087 bytes、
286,678,659 文字。**361.165 s、27,688 件/秒**（1 回）。
最大 RSS/1 process 193.4 MiB、合計 PSS 617.6 MiB、合計 USS 559.8 MiB。
出力 182,502,655 bytes。全 ID・元の全列・null・順序・スキーマメタデータをバッチで照合し、
欠落・重複・順序違い・解析エラーは 0 件。

処理時間の 10–25 / 25–50 / 50–75 / 75–90 % の区間での PSS 中央値は
602.5 / 600.5 / 598.7 / 603.6 MiB。この実行の途中では増加し続ける傾向は見られなかった。
ただし 100 万件よりピークが大きく、Row Group のフッターメタデータや部品一覧は入力規模とともに
増える。**総メモリが完全に一定という主張や、長期のリーク不存在の証明はしない**。
長時間・巨大列・巨大レコード・OS 強制上限の下での実測は残る。

## 強制終了と復旧

追加後のコード、同じ 100 万件、キャッシュなし。4 ワーカー × 6 スレッド、batch 256、
1,000 件ごとにチェックポイント。親をハード kill し、親の後始末を通さずに再開した。

| 計測 | 値 |
|---|---:|
| 開始から kill まで | 0.917 s |
| 親の終了後、全ワーカーがロックを解放するまで | 0.102 s |
| 再開時に再利用したチェックポイント済みレコード | 4,537 |
| 再開コマンドから完了まで | 32.920 s |
| 同設定の中断なしの参照実行 | 34.456 s |

全 100 万行を照合し、中断なしの Parquet と **バイト一致**。
SHA256 `6ae542cb373c1d7b7c54bfdb517689850df6271181b14b7e792fca5979ea68ad`。
処理のほとんどが未完了の時点で止めたため、再開時間の短縮率を主張する試験ではない。
Ctrl+C、worker crash、部品破損、ディスク不足の模擬エラーは別の回帰テストで扱う。

## 変換段階のプロファイル

`profile_python.py` は従来 verbose JSON を測っていたため、現在の公開 API が使う compact JSON を
既定にした。verbose も `--format verbose` で残す。ITA 424 文、`prons_pitch`、ウォームアップ
1 巡、計測 3 巡（中央値、1 文あたり µs）。この表は g2p の追加処理も含む段階計測。

| 段階 | compact | verbose |
|---|---:|---:|
| UTF-8 encode | 0.43 | 0.30 |
| native call + JSON serialization + buffer copy/ctypes | 962.47 | 953.19 |
| JSON decode | 27.55 | 46.06 |
| result construction | 66.98 | 107.27 |
| phonemes | 42.09 | 39.04 |

compact では上記 native/boundary 区間が段階合計の約 87.5 %。
この測定は C++ 内部の関数別プロファイルではなく、アロケータやスレッドプールの有効性を示さない。
既存 compact 経路の確認であり、新しい高速化として数えない。C++ の変更、PGO/LTO の再試行、
永続スレッドプールの採用は行わなかった。過去の PGO/LTO 記録は書き換えていない。

## 再実行

### 追加検証: Free-threaded のスレッド数比較

WSL2 Linux x86_64 / Ryzen 9 5900X（24 logical CPUs）、CPython 3.13.18 / 3.13.18t /
3.14.11 / 3.14.11t、既存 v0.3.0 native / `prons_pitch` / `models-20261217`。
ITA 424 文（9,416 文字）、`batch` と `iter`、1 / 2 / 4 / 8 / 12 / 16 / 24 / 32
スレッド。2 ラウンドで通常版・FT 版の順を交互にし、各構成は新規プロセスで実行。
モデル初期化・ウォームアップを除外し、各ラウンド 3 回以上・最大 8 回の反復で計測した。
FT では解析後も GIL 無効。クラッシュはなかったが、これだけで競合が存在しないとは言えない。

下表は各 API・Python の**今回の測定で最速だった構成**。速度はラウンド内中央値の
2 ラウンド中央値、RSS はその構成の最大値。短い固定コーパスでの探索結果であり、
他の入力に対する推奨値や新しい最適化の効果ではない。

| Python | API | threads | texts/s | peak RSS MiB |
|---|---|---:|---:|---:|
| 3.13.18 | batch | 12 | 8,239 | 80.1 |
| 3.13.18 | iter | 24 | 8,097 | 81.6 |
| 3.13.18t | batch | 16 | 7,161 | 115.8 |
| 3.13.18t | iter | 24 | 5,955 | 106.6 |
| 3.14.11 | batch | 16 | 8,465 | 81.0 |
| 3.14.11 | iter | 24 | 7,928 | 82.9 |
| 3.14.11t | batch | 24 | 12,964 | 120.2 |
| 3.14.11t | iter | 24 | 8,077 | 113.3 |

3.13t と 3.14t で傾向が異なり、FT の無条件な優先は行わない。
新しい永続プール・C++ 最適化は採用していない。
[3.13 生データ](ft-3.13.json) / [3.14 生データ](ft-3.14.json) /
[全構成・ラウンド間の範囲の CSV](ft-sweep.csv)。インタープリタの私有パスだけを省略し、
元の数値を保持。実行ソースのハッシュは JSON 内に記録した。

```bash
PYTHONPATH=src python benchmarks/bench_freethreaded.py run \
  --python PYTHON_REGULAR,PYTHON_FREETHREADED --corpus ITA_TEXT_FILE \
  --limit 424 --apis batch,iter --threads 1,2,4,8,12,16,24,32 \
  --rounds 2 --min-time 1 --reps 3 --max-reps 8 \
  --out-json .cache/ft.json --out-md .cache/ft.md
```

### 追加検証: 実ネイティブワーカーの強制終了

別途、実ネイティブのワーカーを強制終了する 100,000 行試験も実施した。
WSL2 / Ryzen 9 5900X / CPython 3.12.16、2 ワーカー × 2 スレッド。
親が異常終了を検出して他のワーカーを停止し、1,537 行のチェックポイントを再利用した。
全行照合・正常実行とのバイト一致を確認。
[生データ](worker-kill-100k.json)。この試験では Wikipedia ベンチマークと実行時間が重なったため、
記録された所要時間を速度比較には使わない。再実行には
`benchmarks/bench_columnar_recovery.py --fault worker --rows 100000 --workers 2 --threads 2 --out RESULT.json`
を使用できる。既存の親強制終了試験は既定の `--fault parent`。

### 追加検証: 実際のディスク容量不足からの復旧

2026-12-22、WSL2 Linux x86_64 / Ryzen 9 5900X / CPython 3.12.16、同じ
v0.3.0 ネイティブライブラリ・モデルで実施。新規の専用 tmpfs（128 MiB）に
124 MiB の予約ファイルを作り、通常のホストファイルシステムを満杯にせず ENOSPC を発生させた。
ITA 反復 100,000 行、2 ワーカー × 2 スレッド、バッチ 128、チェックポイント間隔 500。

- 実際の ENOSPC を検出し、終了コード 1。未完成の最終出力は存在しなかった。
- 予約ファイルを削除して空きを確保し、18,500 行のコミット済み処理から再開した。
- 再開から完了まで 8.853 秒。全入力列・行順を照合し、正常実行と出力バイトが一致した。
- マウントは試験後に解除した。これは単発の容量不足試験であり、ネットワーク切断・
  権限変更・あらゆるタイミングの障害を検証したものではない。

実行スクリプト: `benchmarks/bench_disk_full.py`。
[生データとソースのハッシュ](disk-full-100k.json)。モデルの準備と入力生成は計測対象外。

```bash
# Linux: 専用 tmpfs の mount 権限が必要
PYTHONPATH=src python benchmarks/bench_disk_full.py --out .cache/disk-full.json
```

### 規模別・メモリ試験の再実行

追加の [fresh model cache 試験](cgroup-fresh-1m.json) は、専用キャッシュに圧縮モデルだけを
コピーし、検証マーカー・展開済みモデルなしで開始した。専用コピーだけにページ退避を要求し、
ホスト全体のキャッシュは操作していない。モデル検証・展開は制限内の CLI が行った。
同じ WSL2 / Ryzen 9 5900X / CPython 3.12.16 環境で 100 万行、OS の上限 1 GiB、
4 ワーカー × 6 スレッド。カーネルのピークは 780,075,008 bytes（約 744 MiB）、
OOM / OOM kill は 0、全行一致。これは OS 全体のコールドスタートではなく、コード・入力の
ページが温まっている可能性がある単発試験。実行は次のコマンドに `--fresh-model-cache` を加える。

任意依存 `pyarrow==27.0.0` と `psutil==7.2.2` を入れ、同じネイティブライブラリ・モデルを準備する。
基準は別環境の `pymecari[parquet]==0.3.0`、同じ PyArrow 版。入力生成・検証は有界バッチで行う。

```bash
PYTHONPATH=src python benchmarks/bench_columnar.py --rows 1000000 --repeat 3 \
  --workers 0,1,2,4,8,16 --baseline-python PATH_TO_BASELINE_PYTHON --out .cache/columnar-1m.json
PYTHONPATH=src python benchmarks/bench_columnar.py --rows 1000000 --repeat 3 --cache \
  --workers 0,1,2,4,8,16 --baseline-python PATH_TO_BASELINE_PYTHON --out .cache/columnar-cache.json
PYTHONPATH=src python benchmarks/bench_columnar.py --rows 10000000 --repeat 1 --workers 4 \
  --out .cache/columnar-10m.json
PYTHONPATH=src python benchmarks/bench_columnar_recovery.py --rows 1000000 --workers 4 \
  --threads 6 --out .cache/recovery-1m.json
# Linux cgroup v2 の memory controller が委譲済みの場合だけ
PYTHONPATH=src python benchmarks/bench_memory_cgroup.py --rows 1000000 --limit 1GiB \
  --out .cache/cgroup-1m.json
```

1 万件の計測は `--input-row-group-size 100`、それ以外は 1,000。出力 Row Group は 10,000。
Windows / macOS / ARM64 の規模別計測、過去全版・公式 CLI・OpenJTalk の
同条件の再比較、専用性能ランナーは未実施。FT の指定スレッド掃引は上記の追加検証を参照。
[開発台帳](../../design/v0.4.0-status.md)にリリース前の残項目をまとめた。

### Wikipedia 由来の重複しない 100 万件

2026-12-22、WSL2 Linux x86_64 / Ryzen 9 5900X（24 logical CPUs、WSL memory
33,607,856,128 bytes）/ CPython 3.12.16 / PyArrow 27.0.0 / psutil 7.2.2。
両版を同じ Python 環境で実行し、numpy / pandas はどちらも未導入。
モデルは `models-20261217` の `prons`、ネイティブバイナリは両版で同一。
入力生成と照合は時間から除外し、CLI 初期化・処理・出力を含む時間を各 3 回計測した。
CPU 予算は 24、4 ワーカー時は各 6 スレッド。バッチ等の詳細は生データに記録。

| 版 / workers | 中央値 (s) | 最小–最大 (s) | 最大合計 PSS (MiB) |
|---|---:|---:|---:|
| 0.3.0 / 0 | 72.594 | 56.580–73.168 | 385.8 |
| candidate / 0 | 70.470 | 67.227–72.766 | 378.0 |
| candidate / 4 | 74.430 | 69.626–75.103 | 430.9 |

全 9 回で 100 万行の列・順序と出力バイトの一致を確認した。欠落・重複はない。
この条件では 4 ワーカーによる高速化は確認できず、ホストの変動も大きいため、
単一プロセスの中央値差を安定した性能改善とは主張しない。
[同条件の JSON](wiki-1m-matched.json) / [CSV](wiki-1m-matched.csv)。
runtime source は `4ebc537`、測定スクリプトは `f2f9387`。コピー先の生成済み開発版番号は
古いため、JSON のソースハッシュを正とする。

コーパスは [Wikimedia Wikipedia の固定 revision](https://huggingface.co/datasets/wikimedia/wikipedia/tree/b04c8d1ceb2f5cd4588862100d08de323dccfbaa)
の `20231101.ja`。`benchmarks/prepare_wikipedia.py` で順序どおり読み、句点等で区切り、
10–500 文字・日本語を含むものを SQLite で完全一致重複除去した。
100 万件 / 43,673,884 文字 / 6,394 記事を読み取り。無作為標本や精度評価用データではない。
利用条件はデータセットカードの CC-BY-SA 3.0 / GFDL（一部 CC-BY-SA のみ）に従う。
記事 ID・URL・タイトルをローカル入力に保持し、本文は本リポジトリに再配布しない。
入力ハッシュと抽出条件は JSON の provenance に保存している。

```bash
python benchmarks/prepare_wikipedia.py --rows 1000000 --out .cache/wiki-ja-1m.parquet
PYTHONPATH=src python benchmarks/bench_columnar.py --rows 1000000 --repeat 3 \
  --workers 0,4 --input-parquet .cache/wiki-ja-1m.parquet \
  --input-provenance .cache/wiki-ja-1m.provenance.json \
  --baseline-python PATH_TO_BASELINE_PYTHON --out .cache/wiki-1m.json
```

予備測定の [JSON](wiki-1m.json) / [CSV](wiki-1m.csv) も保存したが、任意依存の有無が
両環境で異なり、第 1 ラウンドは障害試験とも重なったため、速度・メモリの版間比較には使わない。
再現時は本測定と同様、両版の依存関係を揃える。

## 規模別の測定一覧

上記の環境で `prons` モデルの `pron` 列を出力した結果です。
各試験名から元の JSON を参照できます。`candidate` は当時の開発版です。
キャッシュの記載がない試験ではキャッシュを使用していません。

| 試験 | 版 | ワーカー数 | 中央値（秒）と範囲 | 件/秒 |
|---|---|---:|---:|---:|
| [1万件](columnar-10k.json) | 0.3.0 | 0 | 0.570 (0.567–0.876) | 17537 |
|  | candidate | 0 | 0.568 (0.536–0.620) | 17597 |
|  | candidate | 1 | 1.633 (1.474–1.639) | 6124 |
|  | candidate | 2 | 1.749 (1.657–1.900) | 5719 |
|  | candidate | 4 | 1.768 (1.754–1.808) | 5655 |
|  | candidate | 8 | 1.863 (1.816–1.923) | 5369 |
|  | candidate | 16 | 2.347 (2.322–2.478) | 4260 |
| [10万件](columnar-100k.json) | 0.3.0 | 0 | 3.966 (3.205–4.120) | 25217 |
|  | candidate | 0 | 3.500 (3.350–3.823) | 28571 |
|  | candidate | 1 | 4.786 (4.334–5.391) | 20892 |
|  | candidate | 2 | 4.731 (4.505–4.787) | 21139 |
|  | candidate | 4 | 4.512 (4.323–4.602) | 22165 |
|  | candidate | 8 | 4.953 (4.597–5.126) | 20189 |
|  | candidate | 16 | 6.782 (6.025–6.833) | 14745 |
| [100万件](columnar-1m.json) | 0.3.0 | 0 | 38.692 (35.218–39.458) | 25845 |
|  | candidate | 0 | 36.672 (34.399–37.485) | 27269 |
|  | candidate | 1 | 37.248 (35.009–38.784) | 26847 |
|  | candidate | 2 | 36.922 (34.611–50.200) | 27084 |
|  | candidate | 4 | 36.786 (35.068–39.340) | 27184 |
|  | candidate | 8 | 37.730 (36.267–38.463) | 26504 |
|  | candidate | 16 | 43.404 (41.313–46.562) | 23039 |
| [100万件・キャッシュあり](columnar-1m-cache.json) | 0.3.0 | 0 | 5.106 (5.098–5.203) | 195865 |
|  | candidate | 0 | 5.457 (5.152–5.865) | 183245 |
|  | candidate | 1 | 5.712 (5.611–6.319) | 175055 |
|  | candidate | 2 | 3.975 (3.906–4.024) | 251556 |
|  | candidate | 4 | 3.552 (3.488–3.643) | 281564 |
|  | candidate | 8 | 4.052 (3.945–4.373) | 246802 |
|  | candidate | 16 | 6.524 (6.501–7.132) | 153286 |
| [1,000万件](columnar-10m.json) | candidate | 4 | 361.165 (361.165–361.165) | 27688 |
| [10万件・再試験](final-100k.json) | 0.3.0 | 0 | 3.656 (3.501–3.657) | 27349 |
|  | candidate | 0 | 3.564 (3.452–3.704) | 28061 |
|  | candidate | 4 | 4.784 (4.695–4.917) | 20904 |
| [100万件・キャッシュあり・メモリ試験](memory-1m-cache.json) | candidate | auto | 4.272 (4.272–4.272) | 234067 |
