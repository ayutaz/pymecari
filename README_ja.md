# pymecari

[English](README.md) | [日本語](README_ja.md)

[![CI](https://github.com/ayutaz/pymecari/actions/workflows/ci.yml/badge.svg)](https://github.com/ayutaz/pymecari/actions/workflows/ci.yml)
[![Build wheels](https://github.com/ayutaz/pymecari/actions/workflows/build-wheels.yml/badge.svg)](https://github.com/ayutaz/pymecari/actions/workflows/build-wheels.yml)
[![PyPI](https://img.shields.io/pypi/v/pymecari)](https://pypi.org/project/pymecari/)
[![Downloads](https://img.shields.io/pypi/dm/pymecari)](https://pypi.org/project/pymecari/)
[![Stars](https://img.shields.io/github/stars/ayutaz/pymecari)](https://github.com/ayutaz/pymecari/stargazers)
[![Release](https://img.shields.io/github/v/release/ayutaz/pymecari)](https://github.com/ayutaz/pymecari/releases)

日本語の読み・発音・ピッチアクセント推定器 [Google Mecari](https://github.com/google/mecari) を Python から使うためのバインディングです。

> **非公式です。** pymecari はコミュニティが保守するプロジェクトです。Google の公式プロダクトではなく、
> Google とは提携・承認の関係にありません。Mecari 本体は Copyright Google LLC（Apache License 2.0）です。

> **開発状況:** このブランチは未公開の 0.5 候補版です。以下の配布済み wheel の対応状況は
> 0.4.0 を対象としています。候補版では Linux ネイティブ、Tenji 参照、規模処理、sanitizer、
> Windows 回帰のローカル検証が進んでいますが、6環境の最終wheelマトリクスは未完了です。
> [リリース監査](docs/audit/remaining-scope.md)に記録しています。

## インストール

```bash
pip install pymecari
```

[PyPI](https://pypi.org/project/pymecari/) に、Linux（x86_64、aarch64）、macOS（arm64、x86_64）、
Windows（x64、arm64）向けのビルド済み wheel があるので、コンパイラは要りません。
[GitHub の Release](https://github.com/ayutaz/pymecari/releases) にも、同じファイルと `SHA256SUMS.txt` を添付しています。
ソースからビルドする場合は [docs/BUILDING.md](docs/BUILDING.md)（英語）を参照してください（bazelisk 経由の Bazel と clang が必要です）。

Python: CPython 3.11〜3.15 と free-threaded 版の `3.13t` / `3.14t` / `3.15t` ✅（6 種類すべての wheel のインストールテストで検証済み。GIL は無効のまま）。
詳しくは [docs/PLATFORMS.md](docs/PLATFORMS.md#python-versions)（英語）を参照してください。

## クイックスタート

```python
>>> import pymecari
>>> pymecari.reading("今日はいい天気です。")        # モデル "readings"
'きょうはいいてんきです'
>>> pymecari.pronunciation("今日はいい天気です。")  # モデル "prons"
'きょーわいーてんきです'
>>> for p in pymecari.accent("東京都に行きました。"):  # アクセント句、モデル "prons_pitch"
...     print(p.text, p.pron, p.accent_type)
東京都に とーきょーとに 3
行きました いきました 3
>>> pymecari.g2p("今日はいい天気です。")             # 音素
['ky', 'o', 'o', 'w', 'a', 'i', 'i', 't', 'e', 'N', 'k', 'i', 'd', 'e', 's', 'u']
>>> pymecari.g2p("今日はいい天気です。", kana=True)  # カタカナのモーラ
['キョ', 'ー', 'ワ', 'イ', 'ー', 'テ', 'ン', 'キ', 'デ', 'ス']
>>> pymecari.analyze("2026年12月15日、東京へ。", model="prons_pitch").pron
'にせんにじゅーろくねんじゅーにがつじゅーごにちとーきょーえ'
```

アプリケーションでは、`Analyzer` を 1 つ作って使い回してください。

```python
with pymecari.Analyzer("prons_pitch") as analyzer:
    result = analyzer.analyze("今日は良い天気です。")
    for token in result.tokens:
        print(token.surface, token.pron, token.start, token.end)
    results = analyzer.analyze_batch(["一文目。", "二文目。"], num_threads=4)
```

コマンドラインからも使えます（大きなファイルを順序どおりに処理し、中断しても再開できます）。

```bash
pymecari preprocess corpus.txt -o out.jsonl --fields pron,accent --progress 10
# pymecari preprocess corpus.txt -o out.jsonl --fields pron,accent --resume   # 直前の処理を中断した場合のみ実行
pymecari preprocess corpus.txt -o parallel.jsonl --fields pron,accent --workers 4   # 4 つのワーカープロセス（出力は同じ）
pymecari preprocess data.parquet -o out.parquet --workers auto  # v0.4.0。[parquet] が必要
pymecari analyze "今日はいい天気です。"
pymecari corpus tokens.ltsv --output-format mcorpus -o sentences.mcorpus  # 0.5.0 RC
pymecari tenji japanese-to-tenji "東京の23区"
pymecari tenji kana-to-tenji "とーきょーの 23く"
```

データセット変換では、`preprocess --model tenji --fields tenji_kana,tenji,tenji_kana_edits`
で前向きのTenji列を選択できます。候補版には点字入力用の `tenji_hiragana` と
`tenji_hiragana_edits` もあります。失敗行は[再試行手順](docs/MIGRATING_0_5.md#preprocessing-and-recovery)に沿って再処理できます。

v0.4.0 では Parquet / Arrow IPC ファイルのマルチプロセス処理を追加しました。
[v0.4.0 のリリース・検証記録](docs/release-notes/v0.4.0-draft.md)、
[開発・検証状況](docs/design/v0.4.0-status.md)、[前処理ガイド](docs/DATASET_PREPROCESSING.md)を参照してください。
進行中の v0.5 作業は [残課題の監査](docs/audit/remaining-scope.md) に記録しています。このページは v0.5 のリリースを示すものではありません。
また、ワーカー数・バッチサイズの目標予算 `--memory-limit 2GiB` を追加しています（OS による強制メモリ上限ではありません）。
`--max-text-chars N` で長すぎる解析対象テキストを推論前に拒否できます。入力の読み込みや他の列のメモリ量を制限するものではありません。
データセットと対話的な利用の例は [用途別ガイド](docs/USE_CASES.md)を参照してください。

上の出力例は、`models-20261212` で得て `models-20261217` との一致を確認した過去の記録です。
現在の候補版の既定値は raw 形式の `models-20261223` です。初回の呼び出しで必要なモデルを
キャッシュへダウンロードします。
間違えやすい点: `start`/`end` は Python の `str` の位置（コードポイント単位）、`byte_start`/`byte_end` は UTF-8 のバイト位置です
（どちらも UTF-16 ではありません）。`accent_type` の `0` は平板型、`None` は不明またはアクセント情報なしです。
全フィールドの説明は [docs/API.md](docs/API.md)（英語）にあります。

## 特徴

- **公式の Mecari C++ コア**を、小さな C ABI と `ctypes` を通してプロセス内で実行します（再実装ではありません）。CLI では複数のワーカープロセスも使えます。
- 5つの解析モデル `readings`・`readings_pitch`・`prons`・`prons_pitch`・`tenji` を使えます。
- Google Tenji の変換（日本語→かな、 日本語→Unicode点字、かな→点字、点字→ひらがな）に対応し、
  UTF-8バイト単位の編集情報とPythonコードポイント単位の位置を返します。
- 構造化出力: トークン、発音パート、アクセント句の境界とアクセント核を返します。
  元のテキストと正規化後のテキストのそれぞれについて、文字位置**と** UTF-8 バイト位置が付きます。
- モデルを自動でダウンロードし、SHA256 で検証します。ローカルキャッシュとオフライン動作にも対応します。
- ICU データをネイティブライブラリに埋め込んでいます。OS の ICU の版によって結果が変わりません。
- ネイティブ呼び出し中は GIL を解放します。一括・ストリーミング API はネイティブのスレッドを使い、Free-threaded 版の `analyze_batch` は Python スレッドで結果の組み立ても並列化します（[スレッド処理](docs/ARCHITECTURE.md#7-threading-and-the-gil)）。`pymecari preprocess` で TXT / JSONL / CSV / TSV のファイル（gzip / zstd で圧縮したものも）と、`pip install "pymecari[parquet]"` を入れれば Parquet / Arrow のファイルを、チェックポイントと再開つきで処理できます（[大量データの前処理](docs/DATASET_PREPROCESSING.md)）。
- G2P 補助関数で、[piper-plus](docs/PIPER_PLUS.md) などの TTS フロントエンド向けの音素と韻律記号を作れます。
- テキストの一部に読みとアクセントを指定でき、ユーザー辞書も使えます（`Analyzer.analyze_with`、`UserDictionary`、`--user-dict`）。上流の制約付き解析を使います（[API](docs/API.md#forced-readings-and-user-dictionaries)）。
- 上流の補助モデルを使えます。単語と読みの文字単位の対応付け、読みから発音への変換（`PronAligner`）、
  外来語のかな変換（`Analyzer.foreign_to_kana`）、Tenji分かち書きモデルです（[API](docs/API.md#auxiliary-models)）。

## モデルとオフライン利用

| キー | 出力 | ピッチアクセント |
|---|---|---|
| `readings` | 表記どおりの読み（東京 → とうきょう、は → は） | なし |
| `readings_pitch` | `readings` と同じ | あり |
| `prons` | 発音（東京 → とーきょー、は → わ） | なし |
| `prons_pitch`（既定） | `prons` と同じ | あり |
| `tenji` | 点字変換用の日本語読み。ピッチ情報なし | なし |

- モデルは Mecari の公式リリース
  [`models-20261223`](https://github.com/google/mecari/releases/tag/models-20261223)（Apache License 2.0）から取得します。
  wheel には**同梱しません**。読み・発音モデルはひらがなを返し、`tenji` は点字変換用の読みを返します。
  日本語から点字へ変換するときだけ、Google Tenji の `ja_tenji_whitespace.bin` を別途読み込みます。
- `import pymecari` ではネットワーク通信をしません。ダウンロードは初回の解析時か `pymecari.download_model()` のときです。
- `PYMECARI_CACHE_DIR` でキャッシュの場所を、`PYMECARI_OFFLINE=1` でダウンロードの禁止を指定できます。
  `pymecari.Analyzer(model_path=...)` で手元のファイルも読み込めます。
- 現在の raw `.bin` は検証後に直接メモリマップします。旧 `.bin.xz` も受け付け、必要なら検証済み raw キャッシュへ展開します。
  複数プロセスでモデルのページを共有できます（`PYMECARI_MMAP=0` でmmapを無効化）。仕組みは
  [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#6-model-loading)（英語）を参照してください。
- キャッシュの構造、ハッシュ、ミラー、ネットワークの無い環境での使い方: [docs/MODELS.md](docs/MODELS.md)（英語）。

## 対応プラットフォーム

凡例: ✅ 検証済み / 🚧 検証中 / ❌ 非対応

| プラットフォーム | wheel のプラットフォームタグ | wheel のビルド | インストールテスト（Python 3.11〜3.15、3.13t〜3.15t） | 公式 CLI との一致 |
|---|---|---|---|---|
| Linux x86_64 | `manylinux_2_27_x86_64.manylinux_2_28_x86_64` | ✅ | ✅ | ✅ |
| Linux aarch64 | `manylinux_2_27_aarch64.manylinux_2_28_aarch64` | ✅ | ✅ | ✅ |
| macOS arm64 | `macosx_11_0_arm64` | ✅ | ✅ | 🚧 |
| macOS x86_64 | `macosx_11_0_x86_64` | ✅ | ✅ | 🚧 |
| Windows x86_64 | `win_amd64` | ✅ | ✅ | 🚧 |
| Windows arm64 | `win_arm64` | ✅ | ✅ | 🚧 |

musllinux（Alpine など）と 32 ビット環境: ❌ wheel はありません。Alpine では `python:3.13-slim` などの glibc ベースのイメージを使ってください
（[理由](docs/PLATFORMS.md#alpine-linux--musl-musllinux)）。
Linux aarch64 の検証は GitHub の arm64 runner だけで、Graviton / Ampere / HPC の実機ではまだ確かめていません。
詳細と根拠（CI の実行、テストの方法、未検証の項目）は [docs/PLATFORMS.md](docs/PLATFORMS.md)（英語）にあります。

## ベンチマーク

GitHub-hosted runner（Linux x86_64、macOS arm64、Windows x64。CPython 3.12、モデル `models-20261212`）で 1 回測った値です
（[Benchmark の実行 49734974940](https://github.com/ayutaz/pymecari/actions/runs/49734974940)、2026-12-16、commit `353bfc5`）。

- **速度:** pyopenjtalk のほうが速いです。1 文あたりの p50 は pymecari の 8〜12 分の 1、読み込みは 6〜15 倍速いです。
  Linux x86_64（`ubuntu-24.04`、Intel Xeon 6975P-C、4 vCPU）での pymecari の p50 は、0.315 ms（テキスト → カタカナ発音）と
  0.767 ms（テキスト → アクセント付きの発音）でした。
- **同じマシンでの 0.1.0 → 0.2.0**（WSL2 Ubuntu 24.04、AMD Ryzen 9 5900X（24 論理 CPU）、Python 3.12.3、
  2026-12-19）: 24 スレッドの `reading_batch` は 1,554 → 10,257 文/秒（`prons`）、1,245 → 5,401 文/秒（`prons_pitch`）で、
  同じマシンの公式 CLI とほぼ同じ速さです。2 回目以降のモデルの読み込みは 0.56〜0.88 秒 → 0.05〜0.07 秒です（pyopenjtalk は 0.09 秒）。
  上の値は、これらの変更より前に測ったものです。
- **精度（JSUT basic5000 の文完全一致）:** pymecari `prons_pitch` 90.98 %、pyopenjtalk 71.54 %、
  pyopenjtalk-plus 75.64 %。一方、このプロジェクトで作った難読文 165 文（hard_readings）では、pymecari が 4 つの中で**最も低い**です。
  Mecari の学習データは公開されていないため、JSUT の値は未知の文での精度より高く出ているかもしれません。

すべての表、runner のハードウェア、メモリ、注意点は [docs/BENCHMARKS.md](docs/BENCHMARKS.md) にあります。

## ドキュメント

下の文書と、ドキュメント文字列から作ったリファレンスは、サイトとしても公開しています:
<https://ayutaz.github.io/pymecari/>。

| ドキュメント | 内容 |
|---|---|
| [docs/API.md](docs/API.md) | Python API リファレンス。全フィールド、位置、アクセント、例外、環境変数（英語） |
| [docs/MODELS.md](docs/MODELS.md) | モデル、サイズ、ハッシュ、キャッシュ、オフライン利用（英語） |
| [docs/PLATFORMS.md](docs/PLATFORMS.md) | 対応プラットフォームと、各マークの根拠（英語） |
| [docs/BENCHMARKS.md](docs/BENCHMARKS.md) | 速度・メモリ・精度、モデルの読み込みと大量データ |
| [docs/DATASET_PREPROCESSING.md](docs/DATASET_PREPROCESSING.md) | 数百万件の前処理。CLI、ストリーミング、複数プロセス、HPC |
| [examples/](examples/) | 基本の使い方、一括処理、piper-plus、Hugging Face Datasets（`hf_datasets.py`）、Gradio の Web デモ（`gradio_demo.py`）、Hugging Face Spaces 用のデモ（[`spaces/`](examples/spaces/)。🚧 Space としてはまだ公開していない）、Colab / Jupyter のクイックスタート（[`colab/pymecari_quickstart.ipynb`](examples/colab/pymecari_quickstart.ipynb)、[Open in Colab](https://colab.research.google.com/github/ayutaz/pymecari/blob/main/examples/colab/pymecari_quickstart.ipynb)。🚧 Colab ではまだ動かしていない） |
| [docs/PIPER_PLUS.md](docs/PIPER_PLUS.md) | piper-plus 向けの音素と韻律記号 |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | よくある問題（英語） |
| [docs/BUILDING.md](docs/BUILDING.md) | ソースからのビルド（英語） |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | pymecari の構成（英語） |
| [docs/RELEASING.md](docs/RELEASING.md) | リリースの手順（保守者向け、英語） |
| [docs/audit/remaining-scope.md](docs/audit/remaining-scope.md) | v0.5 の調査中の項目と未検証範囲 |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 貢献の方法（英語） |
| [CHANGELOG.md](CHANGELOG.md) | 変更履歴（英語） |

pymecari の問題は <https://github.com/ayutaz/pymecari/issues> に報告してください。
公式の Mecari CLI でも再現する問題は、上流の扱いです。

## 制限事項

- **品詞と原形は出力しません。** Mecari は発音とピッチアクセントの推定器であり、
  形態素解析器ではありません。品詞が必要な場合は MeCab や Sudachi などを使ってください。
- トークンの区切りは Mecari の短単位で、他の形態素解析器の区切りとは違うことがあります。
- Tenjiモデルによる変換は0.5候補版のAPIとCLIで利用できます。独立参照では変換29件と構造化解析411件が一致しています。
  最終公開wheelでの検証はリリースゲートとして残っています。
- 上流が述べているとおり、すべてのモデルは東京の標準語を対象にしています。

## ライセンスと帰属

- pymecari: [Apache License 2.0](LICENSE)。
- **Mecari** — Copyright Google LLC、Apache License 2.0 — <https://github.com/google/mecari>。
  pymecari は git submodule（`third_party/mecari`）で固定した上流のソースをビルドしています。
- **Mecari のモデル** — Google が Apache License 2.0 で公開しているものです。実行時にダウンロードし、wheel では再配布しません。
- 静的リンクしている第三者のコード（abseil、ICU、protobuf など）: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
- 「Google」「Mecari」の名称は上流プロジェクトを指すためだけに使っています。本プロジェクトは Google の公式プロダクトではありません。
