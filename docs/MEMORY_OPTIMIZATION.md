# モデルの読み込みとメモリの最適化

pymecari（Google Mecari の**非公式**コミュニティ Python バインディング）で、モデルの読み込み時間と、
複数プロセスで使うときのメモリを減らす仕組みと、その実測値です。
計画とタスクの状態は [PERFORMANCE_PLAN.md](PERFORMANCE_PLAN.md)（S05 / S06 / S07）、
使い方は [API.md](API.md#model-loading) と [MODELS.md](MODELS.md#cache) にあります。

## 1. 仕組み

以前の読み込み（いまも `PYMECARI_MMAP=0` や古いネイティブライブラリでは、こちらで読み込む）:

1. `.bin.xz`（15〜26 MB）をファイルからすべて読む。
2. ネイティブ側で XZ を展開する（17〜29 MB）。この展開が初期化時間の大半を占める。
3. 展開結果を 8 バイト境界のバッファにコピーし、FlatBuffers Verifier で検査してから使う。

プロセスごとに展開とコピーを行うため、モデルの中身がプロセスの数だけメモリに載ります。
読み込み中には、展開用のバッファとコピー先が同時に存在するため、一時的にメモリの使用量が増えます。

新しい読み込み（ABI v1 マイナー 2 以降のライブラリで、既定で有効）:

1. 初回だけ、検証済みの `.bin.xz` を Python の `lzma` で展開し、`mecari_<name>.bin` としてキャッシュに置く。
   - 展開結果の大きさと SHA256 を、コードに固定した値（`ModelSpec.bin_size` / `bin_sha256`）と比べる。
   - 一時ファイルに書いてから rename するので、壊れたファイルは残らない。
2. `.bin` を `mmap`（`ACCESS_COPY`、書き込まない）で開き、**読み込むたびに**中身の SHA256 を固定値と比べる。
   一致しない `.bin` は削除し、その回は `.bin.xz` から読む（次回に作り直す）。
3. `mecari_engine_create_ex(..., MECARI_CREATE_NO_COPY)` で、ネイティブ側がマップされたバイト列を
   **コピーせずに**そのまま使う。FlatBuffers Verifier の検査は以前と同じく行う。
4. エンジンを破棄した後で、マップを閉じる。

XZ の展開とコピーがなくなり、モデルの中身はページキャッシュの 1 つのコピーを全プロセスで共有します。
解析結果は変わりません（`tests/integration/test_model_mmap.py` と gtest の `CreateNoCopyMatchesXz` で、
4 モデルの出力が XZ から読んだ場合と一致することを確かめています）。

## 2. 安全性

- **検証は省きません。**
  - `.bin.xz` はダウンロード時と同じく SHA256 を確かめます。
  - `.bin` は読み込むたびに SHA256 を確かめます。29 MB で約 60 ms かかり、mmap での初期化時間の大半はこの検証です。
  - ネイティブ側の FlatBuffers Verifier も、以前と同じく通します。
- **8 バイト境界。**
  - モデルの FlatBuffer は 8 バイト境界を要求します（`force_align: 8`）。
  - `mmap` の先頭はページ境界なので、この条件を満たします。
  - 境界が合わないアドレスを渡された場合、ネイティブ側はコピーに切り替えます（エラーにはしません）。
- **実行時の書き込み。**
  - 上流の推論コードは、モデルのバッファに書き込みません（調査結果は PERFORMANCE_PLAN.md §3「モデルの読み込み」）。
  - マップは `ACCESS_COPY`（Linux では `MAP_PRIVATE`）なので、万一書き込まれてもファイルは変わりません。
- **ファイルを置き換えるときの注意。**
  - 使用中の `.bin` をその場で書き換えたり切り詰めたりすると、マップしているプロセスが壊れる（Linux では SIGBUS）おそれがあります。
  - キャッシュは rename で置き換えるため、この問題は起きません。
  - `model_path=` で渡した生の `.bin` も mmap で読みます。そのファイルを書き換える場合は、新しいファイルを作ってから rename してください。
- **読み込みを以前の方式に戻す。**
  - 次の場合は、自動で `.bin.xz` からの読み込みに戻ります。
    - `lzma` モジュールがない。
    - キャッシュに書き込めない。
    - 固定値がない（`tenji`）。
    - ライブラリが古い。
  - `PYMECARI_MMAP=0` で、明示的に以前の方式にできます。

## 3. 実測

環境（すべて同じ）:

- OS: WSL2（Linux 6.18.58.1-microsoft-standard-WSL2、Ubuntu 24.04、glibc 2.39）、x86_64。
- CPU: AMD Ryzen 9 5900X（12 コア / 24 スレッド）。
- Python: 3.12.3（CPython）。
- ライブラリ: perf/mmap-init ブランチを `scripts/build_native.py`（clang、opt）でビルドしたもの。
- ページキャッシュ: 温まった状態（2 回目以降の実行）。

計測には `benchmarks/bench_init_memory.py` を使います。

- 初期化: 新しいプロセスで `Analyzer(model)` を 7 回実行し、2 回目以降の中央値を取ります。
  xz と mmap を xz → mmap → xz → mmap の順に交互に 2 巡し、各巡の値を「/」で区切って示します。
- メモリ: K 個のプロセスがそれぞれ `Analyzer` を作って 3 文を解析し、全員がそろった時点の値を読みます。
  - RSS と、`/proc/self/smaps_rollup` の PSS を取ります。PSS は、共有ページをマップしているプロセスの数で割った値です。
  - **PSS の合計が、K 個のプロセスが実際に使っている物理メモリです。**

### 3.1 初期化時間（`Analyzer(model)`、ms、中央値）

| モデル | xz | mmap | 変化 |
|---|---:|---:|---:|
| `readings` | 542 / 552 | 52 / 54 | 約 −90% |
| `readings_pitch` | 837 / 919 | 70 / 77 | 約 −91% |
| `prons` | 526 / 526 | 47 / 54 | 約 −90% |
| `prons_pitch` | 813 / 835 | 66 / 71 | 約 −92% |

- mmap の初期化時間の大半は `.bin` の SHA256 の確認です（§2）。
- 初回（`.bin` を作る回）は、展開・書き込み・確認を含めて次の時間がかかります。どちらも 3 回計測し、ページキャッシュを捨ててから測りました。
  - `prons_pitch`: 1079 / 1101 / 1094 ms。
  - `prons`: 745 / 782 / 780 ms。
- 最初の `analyze()` の時間（1〜2 ms）は、xz と mmap で差がありませんでした。

### 3.2 メモリ（`prons_pitch`、MiB）

| プロセス数 | xz: PSS 合計 | mmap: PSS 合計 | 変化 | xz: RSS / プロセス | mmap: RSS / プロセス |
|---:|---:|---:|---:|---:|---:|
| 1 | 69.5 | 56.7 | −18% | 74.9 | 62.1 |
| 2 | 129.6 | 75.9 | −41% | 74.6 | 61.7 |
| 4 | 248.7 | 113.0 | −55% | 74.8 | 61.7 |
| 8 | 485.6 | 185.8 | −62% | 74.8 | 62.0 |
| 16 | 956.6 | 329.8 | −66% | 74.8 | 62.0 |

- 単一プロセスのピーク RSS（`ru_maxrss` の中央値）:
  - xz: 125.5 MiB。読み込み中に、展開用のバッファとコピー先が同時に存在するためです。
  - mmap: 61.9 MiB（**−51%**）。
- プロセスあたりの PSS は、mmap では次のように減ります（モデル部分を共有するため）。
  - 2 プロセス: 38.0 MiB。
  - 16 プロセス: 20.6 MiB。
  - 減らない部分は、Python インタプリタとプロセスごとのヒープです。
- RSS は共有ページも数えるため、プロセスを増やしても減りません。複数プロセスでの比較には PSS を使います。

その他のモデル（PSS 合計、MiB）:

| モデル | 1 プロセス xz | 1 プロセス mmap | 8 プロセス xz | 8 プロセス mmap |
|---|---:|---:|---:|---:|
| `readings` | 58.0 | 45.0 | 392.4 | 173.1 |
| `readings_pitch` | 69.5 | 56.8 | 485.3 | 186.4 |
| `prons` | 57.3 | 44.4 | 392.3 | 172.6 |

### 3.3 目標との比較

| 目標（PERFORMANCE_PLAN.md §1） | 結果（`prons_pitch`、上記の環境） |
|---|---|
| 初期化時間 −70% | 約 −92%（813 / 835 ms → 66 / 71 ms）。ただし初回の `.bin` 作成は 1.1 s かかる |
| ピークメモリ −50% | 単一プロセスのピーク RSS が −51%（125.5 → 61.9 MiB） |
| 複数プロセスでのモデル共有 | 8 プロセスで PSS 合計 −62%、16 プロセスで −66% |

### 3.4 Windows

環境:

- Windows 11 Education（10.0.22631）。§3 と同じ PC（AMD Ryzen 9 5900X）。
- Python 3.12.13。
- PR #20 の CI で作った `win_amd64` の wheel（`0.0.1.dev80`、[Build wheels run 49866929268](https://github.com/ayutaz/pymecari/actions/runs/49866929268)）の DLL。
- `prons_pitch`。

Windows には PSS がないため、プロセスごとの専有メモリ（USS、psutil の `memory_full_info().uss`）の合計で比べます。
working set（RSS）は、共有しているページも数えるので比較に使えません。

| 項目 | xz | mmap |
|---|---:|---:|
| 初期化（中央値、2 巡） | 910 / 1,410 ms | 224 / 192 ms |
| 単一プロセスのピーク working set | 109.5 MiB | 61.3 MiB（−44%） |
| USS 合計: 1 プロセス | 47.7 MiB | 19.6 MiB |
| USS 合計: 4 プロセス | 190.8 MiB | 79.0 MiB（−59%） |
| USS 合計: 8 プロセス | 381.5 MiB | 157.2 MiB（−59%） |

- 初回の `.bin` の作成（`ensure_model_bin`）には 1.03 s かかりました。
- xz の初期化時間は、2 巡の間で大きく揺れました（910 / 1,410 ms）。同じ PC で別の作業が動いていた可能性があります。
- Windows の x64 / arm64 の CI では、`tests/integration/test_model_mmap.py`（4 件）が skip されずに通っています。
  これには、マップを閉じた後にファイルを削除できることの確認も含まれます。

<!-- TODO(verify): macOS での初期化時間とメモリ。 -->

## 4. 使い方の注意

- **ディスク使用量。** `.bin` の分（17〜29 MB / モデル）だけキャッシュが大きくなります。
  サイズは [MODELS.md](MODELS.md#sizes) にあります。
- **オフライン環境へのコピー。**
  - `.bin.xz` だけをコピーすれば、初回の読み込み時に `.bin` が作られます（キャッシュに書き込める場合）。
  - `.bin` も一緒にコピーしておけば、初回の展開もありません。
  - 読み取り専用の共有ストレージ（HPC など）では、先に別の場所で `.bin` まで作ってからコピーしてください。
    `python -c "import pymecari.models as m; m.ensure_model_bin('prons_pitch')"` で作れます。
- **複数プロセス。**
  - 各プロセスが同じ `.bin` をマップするだけで、モデルの物理メモリが共有されます。
  - `fork` / `spawn` / `forkserver` のどれでも同じです。fork 前に作ったエンジンを子プロセスで使う必要はありません。
  - 並列化の方法は [DATASET_PREPROCESSING.md](DATASET_PREPROCESSING.md) を見てください。

## 5. C ABI（他言語・uMecari 向け）

- 追加したのは `mecari_engine_create_ex(data, len, max_decompressed_bytes, flags, &engine, &err)` だけです。
  ABI v1 のマイナー 2 で追加しました（`mecari_capi_abi_minor_version() >= 2`）。
- `flags = MECARI_CREATE_NO_COPY` を渡すと、生の FlatBuffer で 8 バイト境界の場合に限り、渡したバイト列をそのまま使います。
  - 呼び出し側は、`mecari_engine_destroy` が返るまで、そのバイト列を生かしたまま変更しないでください。
  - XZ のデータの場合は、従来どおり展開してエンジンが所有します。
- `flags = 0` は、`mecari_engine_create` とまったく同じです。
- Unity（uMecari）で使う場合の覚え書きは [PERFORMANCE_PLAN.md](PERFORMANCE_PLAN.md) §6 にあります。
