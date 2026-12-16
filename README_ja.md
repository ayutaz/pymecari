# pymecari

[English README](README.md)

**pymecari は [Google Mecari](https://github.com/google/mecari) を Python から使うための、
コミュニティによる非公式の Python バインディングです。
Google の公式プロダクトではなく、Google とは提携・承認の関係にありません。**

Mecari は Google で開発された、C++20 製の日本語の読み・発音・ピッチアクセント推定器です
（Copyright Google LLC、Apache License 2.0）。pymecari は公式の Mecari C++ コアを
小さな C ABI 経由でプロセス内から呼び出します。モデルを再実装せず、subprocess も使わずに、
上流と同じ解析結果を Python から得られます。

> **状態: 公開前・開発中です。** PyPI にはまだ何も公開していません。
> 以下で 🚧 が付いている項目は検証中であり、対応済みという意味ではありません。
> <!-- TODO(verify): 最初のリリースを公開したらこの注意書きを外す。 -->

## 特徴

- **公式の Mecari C++ コア**をプロセス内で実行します（再実装なし、subprocess なし）。
- プラットフォームごとに 1 つの共有ライブラリを、安定した C ABI
  （`native/include/pymecari/mecari_capi.h`）の裏に置き、Python からは `ctypes` で呼びます。
  同じライブラリを将来 Rust / Go / C#（Unity）からも使えるようにする予定です。
- 公式 4 モデル `readings`・`readings_pitch`・`prons`・`prons_pitch` を切り替えられます。
- 公式リリースからのモデルの自動ダウンロード、SHA256 検証、ローカルキャッシュ、オフライン動作。
- 構造化出力: トークン、発音パート、アクセント句の境界とアクセント核、
  元テキストと正規化後テキストそれぞれに対する文字位置**と** UTF-8 バイト位置。
- ICU データをネイティブライブラリに埋め込みます（上流 web demo と同じ方式）。
  OS に入っている ICU の版によって結果が変わりません。
  [Build wheels の実行 49481571125](https://github.com/ayutaz/pymecari/actions/runs/49481571125) のインストールテスト
  20 件（5 環境 × Python 3.11〜3.14）すべてで、`build_info()["icu_data"]` は `"embedded"` でした。
  Windows arm64 でも `"embedded"` でした（Python 3.11〜3.14、[Build wheels の実行 49697610921](https://github.com/ayutaz/pymecari/actions/runs/49697610921)）。
- `ctypes` はネイティブ呼び出し中に GIL を解放するので、スレッドから並列に解析できます（`Analyzer.analyze_batch`）。
- 解析結果を音素や韻律記号に変換する G2P 補助関数（piper-plus などの TTS フロントエンド向け）。

## インストール

### PyPI から（公開予定）

```bash
pip install pymecari   # まだ公開していません
```

pymecari は**まだ PyPI に公開していません**。最初のリリースを公開すると、上のコマンドで入るようになります。
<!-- TODO(verify): PyPI に初回公開したら「公開済み」に書き換える。 -->

### それまでの入手方法

- **GitHub Actions がビルドした wheel:** [ayutaz/pymecari の Actions](https://github.com/ayutaz/pymecari/actions)
  で *Build wheels* ワークフロー（`.github/workflows/build-wheels.yml`）の成功した実行を開き、*Artifacts* から
  お使いのプラットフォーム向けの成果物（`wheel-linux-x86_64`、`wheel-linux-aarch64`、`wheel-macos-arm64`、
  `wheel-macos-x86_64`、`wheel-windows-x64`、`wheel-windows-arm64`。取得には GitHub へのサインインが必要で、
  14 日で消えます）をダウンロードして展開し、`pip install ./pymecari-*.whl` を実行します。
- **ソースからビルド:** [docs/BUILDING.md](docs/BUILDING.md) を参照してください（bazelisk 経由の Bazel と clang が必要です）。

対応する Python: CPython 3.11、3.12、3.13、3.14 — ✅ [対応プラットフォーム](#対応プラットフォーム) の 5 環境の
インストールテストで検証済み（`actions/setup-python` の通常の GIL あり版）。
free-threaded 版（`3.13t` / `3.14t`） — 🚧 まだテストしていません。
<!-- TODO(verify): free-threaded 版の CPython をインストールテストに加える。 -->

## クイックスタート

```python
>>> import pymecari
>>> pymecari.reading("今日はいい天気です。")        # 読み（モデル "readings"）
'きょうはいいてんきです'
>>> pymecari.pronunciation("今日はいい天気です。")  # 発音（モデル "prons"）
'きょーわいーてんきです'
>>> for p in pymecari.accent("東京都に行きました。"):  # アクセント句（モデル "prons_pitch"）
...     print(p.text, p.pron, p.accent_type)
東京都に とーきょーとに 3
行きました いきました 3
>>> pymecari.g2p("今日はいい天気です。")             # 音素（モデル "prons_pitch"）
['ky', 'o', 'o', 'w', 'a', 'i', 'i', 't', 'e', 'N', 'k', 'i', 'd', 'e', 's', 'u']
>>> pymecari.g2p("今日はいい天気です。", kana=True)  # カタカナのモーラ
['キョ', 'ー', 'ワ', 'イ', 'ー', 'テ', 'ン', 'キ', 'デ', 'ス']
```

```python
# アプリケーションでは Analyzer を明示的に作って使い回すことを勧めます。
with pymecari.Analyzer("prons_pitch") as analyzer:
    result = analyzer.analyze("今日は良い天気です。")
    for token in result.tokens:
        print(token.surface, token.pron, token.start, token.end)

    results = analyzer.analyze_batch(["一文目。", "二文目。"], num_threads=4)
```

上の出力は、`models-20261212` のモデルを使い、手元の macOS arm64 ビルドで得たものです。
モジュール関数は、モデルごとに共有の `Analyzer` を初回に 1 つだけ作って使い回します
（`pymecari.close_shared_analyzers()` で解放できます）。初回の呼び出しでモデル（圧縮時で約 15〜26 MB）をキャッシュへダウンロードします。

API の詳細: [docs/API.md](docs/API.md)（英語）。

## モデル

pymecari は Google が Mecari のリリース
[`models-20261212`](https://github.com/google/mecari/releases/tag/models-20261212)
で公開しているモデル（Apache License 2.0）を使います。モデルは wheel に**同梱しません**。初回利用時にダウンロードします。

| キー | 出力 | ピッチアクセント | 主な用途 |
|---|---|---|---|
| `readings` | 表記どおりの読み（ふりがな相当。例: 東京 → とうきょう、は → は） | なし | ふりがな・読みの付与 |
| `readings_pitch` | `readings` と同じ | あり（アクセント句境界とアクセント核） | アクセント付きの読み |
| `prons` | 発音（例: 東京 → とーきょー、は → わ） | なし | 音声合成のフロントエンド |
| `prons_pitch`（既定） | `prons` と同じ | あり | アクセント付きの音声合成フロントエンド |

表の例は上流 README から引用しています。4 モデルとも出力は**ひらがな**です。
`prons` 系のモデルは、長音を「ー」で書き、助詞は発音どおり（は → わ、を → お）に書きます。
カタカナのモーラが必要なら `g2p(text, kana=True)` を使ってください。

上流の `tenji` モデル（点字向けの読み）は pymecari では**サポート対象外**です（❌。扱うとしても実験的）。
サイズ、ハッシュ、キャッシュの構造は [docs/MODELS.md](docs/MODELS.md)（英語）を参照してください。

## キャッシュとオフライン

- モデルは次の優先順で決まるキャッシュに置きます:
  `PYMECARI_CACHE_DIR` → `$XDG_CACHE_HOME/pymecari` → `~/.cache/pymecari`
  （Windows は `%LOCALAPPDATA%\pymecari\Cache`）。置き場所は `<cache>/models/models-20261212/<file>` です。
- `import pymecari` ではネットワーク通信をしません。ダウンロードは初回の解析時か
  `pymecari.download_model("prons_pitch")` の呼び出し時に行います。
- ダウンロードしたファイルは、固定した SHA256 で必ず検証します（公式の一覧は
  [SHA256SUMS.txt](https://github.com/google/mecari/releases/download/models-20261212/SHA256SUMS.txt)）。
- `PYMECARI_OFFLINE=1` を設定する（または `Analyzer` / `ensure_model` / `download_model` に `offline=True` を渡す）と
  ダウンロードしません。モデルが無ければ `ModelNotFoundError`（`FileNotFoundError` でもある）になります。
- `PYMECARI_MODEL_BASE_URL` を設定すると、ミラーからダウンロードします（`<base>/<file>`。`https`・`http`・`file` が使えます）。
  固定した SHA256 は変わらず検証するので、ミラーには同一のファイルを置く必要があります。
- 手元のファイルを直接読み込むこともできます（ダウンロードも SHA256 検証もしません）:
  `pymecari.Analyzer(model_path="/path/to/mecari_prons_pitch.bin.xz")`。

```bash
# ネットワークにつながる環境で先に取得し、キャッシュのディレクトリごと持ち込む。
PYMECARI_CACHE_DIR=./mecari-cache python -c "import pymecari; pymecari.download_model('prons_pitch')"
PYMECARI_CACHE_DIR=./mecari-cache PYMECARI_OFFLINE=1 python your_app.py
```

## 構造化出力

`Analyzer.analyze()` と `pymecari.analyze()` は `AnalysisResult` を返します
（`to_dict()` を持つ frozen dataclass。`AnalysisResult` は `to_json()` も持ちます）。

```python
result = pymecari.analyze("2026年12月15日、東京へ。", model="prons_pitch")
result.text                # 入力した元のテキスト
result.normalized_text     # Mecari の入力正規化を通した後のテキスト
result.pron                # 'にせんにじゅーろくねんじゅーにがつじゅーごにちとーきょーえ'
result.moras               # 文全体のモーラ
for t in result.tokens:
    t.surface              # 元のテキストの部分文字列（例: '2026'）
    t.start, t.end         # 元のテキストに対する Python str の位置（コードポイント単位）
    t.byte_start, t.byte_end          # 元のテキストに対する UTF-8 のバイト位置
    t.norm_start, t.norm_end          # normalized_text に対するコードポイント位置
    t.norm_byte_start, t.norm_byte_end
    t.is_semiotic, t.semiotic_type    # 数・日付など（'2026' なら True, 'INTEGER'）
    t.pron, t.moras
    for p in t.pron_parts:
        p.pron, p.moras, p.is_special, p.has_accent, p.phrase_start, p.accent_type
for ph in result.accent_phrases:      # ピッチアクセントの無いモデルでは ()
    ph.text, ph.pron, ph.moras, ph.mora_count, ph.accent_type, ph.start, ph.end, ph.token_indices
```

間違えやすい点:

- **文字位置とバイト位置は別物です。** `start`/`end` は Python の `str` の添字
  （`text[t.start:t.end] == t.surface`）、つまり Unicode のコードポイント単位です。
  `byte_start`/`byte_end` は UTF-8 のバイト位置です（`text.encode()[t.byte_start:t.byte_end]`）。
  どちらも UTF-16 の位置ではないので、JavaScript / C# / Java に渡すときは変換してください。
  `norm_*` は元のテキストではなく `normalized_text` に対する位置です。
- **`accent_type` は `0` と `None` で意味が違い、句とパートでも基準が違います。**
  - `AccentPhrase.accent_type`: **句の中での**アクセント核のモーラ位置（1 始まり）。
    `0` は平板型（下がり目なし）、`None` は不明です。`AccentPhrase.moras` はかなのモーラだけで、
    `accent_type` はこれを数えています。
  - `PronPart.accent_type`: **そのパートの中での**核の位置（1 始まり）。
    `0` は「このパートの中では下がらない」、`None` は「アクセント情報なし」
    （`has_accent` が `False`。ピッチアクセントの無いモデルやポーズなど）です。
  - `None` を `0` として扱わないでください。`PronPart.accent_type` を句のアクセント型として使わないでください。
- `∅`・`*`・`sil-*`（句読点はポーズになります）のような特殊な発音は `is_special` で示され、
  `pron`・`moras`・アクセント句には含まれません。
- 全フィールド、モデル API（`resolve_model`、`ensure_model(offline=...)`）、例外（`PymecariError.status`）、
  環境変数（`PYMECARI_MODEL_BASE_URL` を含む）は [docs/API.md](docs/API.md)（英語）を参照してください。

## 対応プラットフォーム

凡例: ✅ 検証済み / 🚧 検証中 / ❌ 非対応

| プラットフォーム | wheel のプラットフォームタグ | wheel のビルド | インストールテスト（Python 3.11〜3.14） | 公式 CLI との一致 |
|---|---|---|---|---|
| Linux x86_64 | `manylinux_2_27_x86_64.manylinux_2_28_x86_64` | ✅ | ✅ | ✅ |
| Linux aarch64 | `manylinux_2_27_aarch64.manylinux_2_28_aarch64` | ✅ | ✅ | 🚧 |
| macOS arm64 | `macosx_11_0_arm64` | ✅ | ✅ | 🚧 |
| macOS x86_64 | `macosx_11_0_x86_64` | ✅ | ✅ | 🚧 |
| Windows x86_64 | `win_amd64` | ✅ | ✅ | 🚧 |
| Windows arm64 | `win_arm64` | ✅ | ✅ | 🚧 |

musllinux（Alpine など）と 32 ビット環境: ❌ wheel はありません。

根拠（commit `879bfaf`。PR #1 で `main` にマージ済み。2026-12-15）:

- **wheel のビルド** — [Build wheels の実行 49481571125](https://github.com/ayutaz/pymecari/actions/runs/49481571125):
  6 本の wheel すべてを GitHub-hosted runner でビルドしました（Linux は固定した manylinux_2_28 コンテナ、
  macOS は `MACOSX_DEPLOYMENT_TARGET=11.0`、Windows arm64 は `windows-11-arm`）。Linux / macOS は auditwheel / delocate で
  修復し、どれも想定どおりのプラットフォームタグとネイティブライブラリの依存を確認しています。
- **インストールテスト** — 同じ実行の 20 件 = 5 環境 × CPython 3.11 / 3.12 / 3.13 / 3.14
  （runner のイメージ: `ubuntu-latest` の Ubuntu 26.04 x86_64、Ubuntu 24.04 arm64、macOS 15 arm64、macOS 15 x86_64、
  Windows Server 2025）。ジョブは `tests/`・`scripts/ci/`・`pyproject.toml` だけを取り出し（`src/` は無い）、
  `scripts/ci/install_test.py` が新しい venv を作り、
  wheel と pytest だけを入れ、`PATH` を venv のスクリプトのディレクトリだけにして C/C++ コンパイラ
  （`cc`、`c++`、`gcc`、`g++`、`clang`、`clang++`、`cl`、`clang-cl`）が見つからない状態にします。その環境で
  (1) 公式モデルを取得（SHA256 を検証）し、パッケージとネイティブライブラリが site-packages から読み込まれることを
  確かめる smoke test を実行し、(2) `tests/integration` を実行し（全ジョブで 495 passed。skip が 1 件でもあれば失敗）、
  (3) `PYMECARI_OFFLINE=1` でキャッシュから smoke test をもう一度実行し、(4) 空のキャッシュで `PYMECARI_OFFLINE=1` にすると
  `ModelNotFoundError` になることを確かめます。
- **Windows arm64** — PR #6（commit `23163a7`）から、macOS と Windows の wheel ジョブの最後でインストールテストを流しています。
  [Build wheels の実行 49697610921](https://github.com/ayutaz/pymecari/actions/runs/49697610921) で、Python 3.11 / 3.12 / 3.13 / 3.14（arm64 版の CPython、runner のイメージは
  `windows-11-vs2026-arm64`）のどれも同じ `install_test.py` の手順で通り、各版 504 passed でした（ゴールデンテストを含む）。
  ワークフロー上は、このジョブはまだ試験扱いです（失敗しても実行全体は失敗になりません）。
- **ソースツリーの CI** — [CI の実行 49481571287](https://github.com/ayutaz/pymecari/actions/runs/49481571287) も成功しています:
  ruff と mypy、Python 3.11〜3.14 の unit テスト、Linux x86_64 のネイティブビルドと gtest、モデルを使う integration テスト、
  モデルの無いオフライン動作。
- **公式 CLI との一致** — [Compatibility の実行 49510446754](https://github.com/ayutaz/pymecari/actions/runs/49510446754)（PR #2、commit `9c15783`、manylinux_2_28 コンテナの
  Linux x86_64）: 4 モデルすべてで、同じ上流コミットからビルドした公式 `mecari_analyze_main` と pymecari の出力を
  `tests/data/test_sentences.tsv` の 379 件で比べ、`mcorpus` と `ltsv` がバイト単位で一致し、トークン分割・発音・アクセント核・
  句境界・正規化後のテキストも全件一致しました（唯一の差 `info:tokenization_exact=2` は、JSON API で `㈱` などのトークンを
  まとめる仕様どおりの差です）。公式 CLI は Linux でしかビルドできない（gloop の fiber を使う）ため、ほかの行は 🚧 のままです。
- **全プラットフォームで同じ出力になること** — ベンチマークの実行では、JSUT の 1 文で Windows x64 だけ Linux / macOS と
  違う結果になりました。原因は、上流の依存ライブラリ subako_nlp の Windows でだけ起きる不具合でした（関数引数の評価順は
  仕様で決まっておらず、clang-cl は右から左に評価するため、辞書のエントリをずれた位置から読んでいた）。
  `patches/0005-subako-nlp-entry-decoder-eval-order.patch` で直し、修正後は Windows x64・Linux x86_64・macOS arm64 で
  5,359 文 × 3 モデルの出力が一致しました（[probe の実行 49516968925](https://github.com/ayutaz/pymecari/actions/runs/49516968925)）。下のベンチマークの値は修正前に測ったものです
  （精度の値はどちらでも 3 環境で同じです）。インストールテストでは、全プラットフォームの出力を期待値と照合する
  ゴールデンテスト（`tests/integration/test_golden_outputs.py`、4 モデル × 391 文）も実行し、修正後は Linux x86_64 / aarch64・
  macOS arm64 / x86_64・Windows x64 × Python 3.11〜3.14 で通りました（[Build wheels の実行 49519496060](https://github.com/ayutaz/pymecari/actions/runs/49519496060)、PR #2、commit `668b6c2`）。

<!-- TODO(verify): Linux aarch64 での公式 CLI との比較。macOS / Windows は CLI がビルドできないので間接的にしか比べられない。 -->
<!-- TODO(verify): Linux の wheel には manylinux_2_27 / 2_28 のタグが付くが、インストールテストは Ubuntu 26.04（x86_64）と 24.04（aarch64）の runner でしかしていない。古い glibc のディストリビューションで試す。 -->
<!-- TODO(verify): macOS の wheel は macOS 11.0 向けだが、インストールテストは macOS 15 の runner でしかしていない。 -->

## ベンチマーク

GitHub-hosted runner の [Benchmark の実行 49481571197](https://github.com/ayutaz/pymecari/actions/runs/49481571197)
で 1 回測った値です（2026-12-15、commit `879bfaf`、同じ実行でビルドした wheel、CPython 3.12、モデル `models-20261212`）。
共有の runner なので値はぶれます。速度はおおよその倍率として見て、保証値とは考えないでください。
runner のハードウェア、すべての表、別に測ったローカルの値は [docs/BENCHMARKS.md](docs/BENCHMARKS.md) にあります。

1 文あたりの時間（p50）と初期化の時間。(a) = テキスト → カタカナ発音
（`pyopenjtalk.g2p(kana=True)` / pymecari `prons`）、(b) = テキスト → アクセント付きの発音
（`pyopenjtalk.extract_fullcontext` / pymecari `prons_pitch` の `analyze`）。

| | Linux x86_64（`ubuntu-24.04`、AMD EPYC 7763、4 vCPU） | macOS arm64（`macos-15`、Apple M1 の VM、3 vCPU） | Windows x64（`windows-2025`、4 vCPU） |
|---|---|---|---|
| pymecari の p50、(a) / (b) | 0.421 / 0.837 ms | 0.564 / 1.389 ms | 0.272 / 0.516 ms |
| pyopenjtalk 0.4.1 の p50、(a) / (b) | 0.049 / 0.129 ms | 0.034 / 0.141 ms | 0.026 / 0.100 ms |
| pyopenjtalk-plus 0.4.1.post10 の p50、(a) / (b) | 0.495 / 0.622 ms | 0.262 / 0.375 ms | 0.240 / 0.306 ms |
| pymecari の初期化、(a) / (b) | 656 / 1020 ms | 698 / 1004 ms | 517 / 817 ms |
| pyopenjtalk の初期化、(a) / (b) | 88 / 88 ms | 62 / 98 ms | 61 / 61 ms |
| pyopenjtalk-plus の初期化、(a) / (b) | 250 / 250 ms | 154 / 181 ms | 205 / 195 ms |

- **pyopenjtalk のほうが速い**: どの runner でも、1 文あたりの p50 は pymecari の 5〜17 分の 1、読み込みは 7〜13 倍速い。
  pyopenjtalk-plus は、pymecari より 1.2 倍遅い場合（Linux、(a)）から 3.7 倍速い場合（macOS、(b)）まである。
- 読み込み後のメモリ: pymecari は OS によって 51〜133 MiB（`prons`）/ 63〜176 MiB（`prons_pitch`）、
  pyopenjtalk は 35〜45 MiB、pyopenjtalk-plus は 80〜115 MiB。

精度（strict 正規化。3 つの runner で値はすべて同じでした）:

| システム | JSUT basic5000: 文完全一致 | JSUT: モーラ誤り率 | hard_readings: 文完全一致 | JSUT: アクセント句境界 F1 | JSUT: アクセント核 F1（句末核を平板と同一視） |
|---|---|---|---|---|---|
| pymecari `prons` | 91.72 % | 0.41 % | 86.06 % | – | – |
| pymecari `prons_pitch` | 90.98 % | 0.45 % | 87.27 % | 98.74 % | 96.58 % |
| pyopenjtalk | 71.54 % | 1.83 % | 89.09 % | 86.55 % | 72.42 % |
| pyopenjtalk-plus | 75.64 % | 1.42 % | 92.12 % | 91.29 % | 79.56 % |

- **JSUT basic5000**: 5,000 文。ラベルは [sarulab-speech/jsut-label](https://github.com/sarulab-speech/jsut-label)
  （CC-BY-SA 4.0 ほか。ベンチマークの実行時にダウンロードし、このリポジトリには含めない）。Mecari の学習データは
  公開されていないので、これらの文（Wikipedia と田中コーパス由来）と重なっている可能性を否定できません。
  JSUT の値は、未知の文での pymecari の精度より高く出ているかもしれません。
- **hard_readings**: このプロジェクトで作った難読文 165 文（Apache-2.0）。こちらでは pymecari が 4 つの中で**最も低い**。

## piper-plus との連携

pymecari は音素と、piper-plus 形式の韻律記号（`pymecari.phonemes.to_prosody_symbols`）を出力できます。
[docs/PIPER_PLUS.md](docs/PIPER_PLUS.md) を参照してください。

## 制限事項

- **品詞と原形（基本形）は出力しません。** Mecari は読み・発音・ピッチアクセントの推定器であり、
  形態素解析器（品詞推定器）ではありません。品詞などの形態素情報は推定しません。
  品詞が必要な場合は MeCab や Sudachi などを使ってください。
- トークンの区切りは、Mecari が読みの推定のために予測する短単位です。他の形態素解析器の区切りと一致するとは限りません。
- ユーザー辞書や読みの強制指定はまだありません（現時点では範囲外。[docs/ROADMAP.md](docs/ROADMAP.md) 参照）。
- `tenji` モデルと補助モデル（`mecari_pron_aligner.bin`、`mecari_foreign_to_kana.bin`）はサポートしません。
- 上流が述べているとおり、すべてのモデルは東京の標準語を対象にしています。
- よくある問題は [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)（英語）を参照してください。

## ライセンスと帰属

- pymecari は [Apache License 2.0](LICENSE) で提供します。
- **Mecari** — Copyright Google LLC、Apache License 2.0 — <https://github.com/google/mecari>。
  pymecari は git submodule（`third_party/mecari`）で固定した上流のソースをビルドしています。
- **Mecari のモデル** — Google が Apache License 2.0 で
  <https://github.com/google/mecari/releases/tag/models-20261212> に公開しているものです。
  実行時にダウンロードし、wheel では再配布しません。
- ネイティブライブラリには第三者のコード（abseil、ICU、protobuf、FlatBuffers、RE2、xxHash、
  marisa-trie、liblzma、libunibreak など）が静的リンクされます。[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) を参照してください。
- 「Google」「Mecari」の名称は上流プロジェクトを指すためだけに使っています。本プロジェクトは Google の公式プロダクトではありません。

## 関連プロジェクト

Mecari をさまざまな環境で使えるようにしてきた方々に感謝します。それぞれ異なる設計を選んでいます。

- [prj-beatrice/pymecari-readings](https://github.com/prj-beatrice/pymecari-readings) — Bazel でビルドする
  CPython 拡張で、`readings` モデルを埋め込んでいます。文全体の読みと未知語の取得に絞っています。
  pymecari は 4 モデルすべて、位置とアクセントを含む構造化出力、複数 OS への対応を目指している点が異なります。
- [nmori/mecari-csharp](https://github.com/nmori/mecari-csharp) — Mecari を C# に全面移植した .NET 向けの実装です。
  pymecari は元の C++ コアを呼び出し、ICU データも自前で埋め込みます。
- [kofuk/mecari-go](https://github.com/kofuk/mecari-go) — 上流の Mecari を WebAssembly にビルドし、Go から wazero で実行します。
  pymecari はネイティブコードをプロセス内で実行し、将来 Go からも使える C ABI を公開します。

## 貢献

[CONTRIBUTING.md](CONTRIBUTING.md)（英語）を参照してください。pymecari の問題は
<https://github.com/ayutaz/pymecari/issues> に報告してください。公式の Mecari CLI でも再現する問題は上流の扱いです。
