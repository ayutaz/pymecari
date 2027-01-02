# AGENTS.md — pymecari で作業する AI / 開発者向けの要点

コーディングエージェント共通の指示ファイル（[AGENTS.md](https://agents.md/)）。Claude Code も v2.1.277 以降は
`CLAUDE.md` が無ければこのファイルを読む（`CLAUDE.md` を置くと、既定ではこちらは読まれなくなるので置かない）。

pymecari は Google の [Mecari](https://github.com/google/mecari)（日本語の読み・発音・ピッチアクセント推定器）を
Python から使うための、**コミュニティによる非公式**バインディングです。Google 公式ではありません。
リポジトリ: https://github.com/ayutaz/pymecari（Apache-2.0）。

設計の全体像は [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) を最初に読むこと。変更履歴は [CHANGELOG.md](CHANGELOG.md)。

## 構成

```
native/                 C ABI とネイティブ実装（上流ツリーに overlay して Bazel でビルド）
  include/pymecari/mecari_capi.h   ← 契約（C ABI と JSON スキーマ）
  src/engine.{h,cc}                推論専用エンジン
src/pymecari/           Python パッケージ（_native.py = ctypes、analyzer.py、models.py、types.py、phonemes.py、errors.py、
                        cli.py、aligner.py、_markup.py = 強制読み・ユーザー辞書、_result_cache.py、_convert.py、
                        _arrow_io.py = preprocess の Parquet / Arrow 入出力。pyarrow は任意依存、
                        _parallel.py = preprocess --workers、_cpu.py = CPU の予算と cgroup、_memory.py = 目標メモリ予算）
  _context.py、mapping.py、tts.py、compat/pyopenjtalk.py（文脈辞書、位置対応、音声合成向け変換）
  profiles.py、review.py、_review_cli.py、_review_page.py（辞書生成・統合、候補の校正と保存）
  foreign.py、tenji.py、_tenji_preprocess.py（補助変換と点字）、ipa.py（音声記号）
  training.py、_training.py、training_kit.py、registry.py（学習・キット検証・候補履歴）
  _cache_cli.py（モデルキャッシュの検査・移送。preprocess の結果キャッシュとは別）
  _input_set.py、_compression.py（入力ファイル集合と圧縮）、cli.py の corpus（コーパス変換）
  _lib/                 ビルド済みネイティブライブラリ（git 管理外）
scripts/build_native.py ネイティブビルドの入口
patches/                上流に当てる最小パッチ（git archive 後に辞書順で適用。一覧は patches/README.md）
tests/                  unit / integration / compatibility（公式 CLI との一致）
benchmarks/             速度・メモリ計測（結果は docs/BENCHMARKS.md）
examples/               使用例
docs/                   ドキュメント（利用者向けガイド、BENCHMARKS、開発者向けの ARCHITECTURE / BUILDING / RELEASING、design/ は内部の契約）
third_party/mecari      上流 google/mecari の git submodule（v0.7候補は commit 4c44452e に固定）
```

## 契約ファイル

- `native/include/pymecari/mecari_capi.h` — C ABI と analyze の JSON スキーマ。
  互換性のない変更（ヘッダか JSON スキーマ）は `MECARI_CAPI_ABI_VERSION` を上げ、Python 側の期待値も同じ変更で上げる。
- `docs/design/python_api_contract.md` — モジュール間の Python 契約。変更は合意のうえで、コードと同じ変更で更新する。

## ビルド・テスト

```bash
git submodule update --init
python scripts/build_native.py            # src/pymecari/_lib/ に共有ライブラリを置く
python scripts/build_native.py --with-cli # 公式 CLI も build/bin/ に作る（互換テスト用）
python -m pip install -e ".[dev]"         # 開発用インストール（pytest、ruff、mypy）
ruff check . && ruff format --check .     # lint（CI の lint ジョブと同じ）
mypy                                      # 範囲と strict は pyproject.toml
python -m pytest tests/unit               # ネイティブライブラリ不要
python -m pytest tests                    # 結合・互換テストも（ネイティブライブラリとモデルが必要）
```

詳しくは [CONTRIBUTING.md](CONTRIBUTING.md)。

- 前提: bazelisk（Bazel 9.x を build/ws/.bazelversion で指定）、clang（上流は clang 専用）、Python 3.11 以上。詳細は [docs/BUILDING.md](docs/BUILDING.md)。
- `PYMECARI_BAZEL_DISK_CACHE` で Bazel の disk cache、`PYMECARI_NATIVE_LIB` で読み込むライブラリを上書きできる。
- 実行時の環境変数: `PYMECARI_CACHE_DIR`（モデルのキャッシュ先）、`PYMECARI_OFFLINE=1`（ダウンロードしない）、
  `PYMECARI_MMAP=0`（展開済み .bin の mmap を使わない）、`PYMECARI_NUM_THREADS`（一括処理の既定スレッド数）、`PYMECARI_MODEL_BASE_URL`（モデルの取得元）。一覧は [docs/API.md](docs/API.md)。

## 守るべきルール

### CI と配布検証の境界

`develop` への PR では `.github/ci/scope.py` が変更に応じて試験を選ぶ。マージ直後の再実行は行わない。
パッケージのリリース PR は CI 内、main への反映後は Build wheels、タグは Release 内で各 wheel の結果を確認する。
`build-wheels.yml` の設定上は、Linux x86_64/aarch64、macOS arm64/x86_64、
Windows x86_64/arm64 の6 wheelを作り、各 wheel で CPython 3.11–3.15 と
free-threaded 3.13t–3.15t の install-test を `wheel-platform.yml` で実行する。macOS arm64 はビルド機で 2 組、それ以外は別のランナーで 4 組に分ける。これは設定された
マトリクスであり、実際の run が `completed/success` になるまで対象版の
対応実績とは扱わない。install-test はオンライン取得、オフライン再利用、
空キャッシュ時の `ModelNotFoundError`、free-threaded での GIL 状態を別々に
確認する。Tenji と5モデルの native/CLI 比較も、同じ最終 SHA の成功 run を
確認するまで未検証とする。通常の互換 CI とは別に `compatibility.yml` を
`tenji-reference=true` で実行し、上流テストと参照比較を確認する。
学習キットは Linux x86_64 と aarch64 用の独立配布物。`training_kit.py` の固定値と CI アーカイブを照合する。
追加 OS の試験や発音・アクセントの学習成功だけでは、配布対応や精度改善と扱わない。
両方のキットを `training-audit`、`training-audit-aarch64` とそれぞれ照合し、x86_64 は WSL2 でも確認する。
`train --check` は入力検査のみ。複数訂正の件数と文数を分ける。`doctor` は取得や推論を行わない。
`quality.json` の `regression.losses` は評価行ごとに確認する。`quality` と `quality-aarch64` の `quality.json` で学習・評価を確認し、
`profile-timing.json` の計測、公開候補の独立評価を区別する。
詳細は [学習](docs/TRAINING.md)、[移行](docs/MIGRATING_0_7.md)、
[v0.7台帳](docs/design/v0.7.0-plan.md)、[候補の検証](docs/audit/v070.md)、[v0.7上流監査](docs/audit/v070-upstream.md)、[v0.6監査](docs/audit/v060.md)、
[リリース](docs/RELEASING.md) を参照。v0.6 の記録は比較用の履歴として扱う。

- **上流 google/mecari へ push / PR / issue 作成をしない。** 上流の不具合は報告文を用意して人間に渡す。
- **submodule の SHA を勝手に動かさない。** 上流の更新は専用の変更で、互換テストの結果と一緒に行う。
- **モデル（`*.bin`, `*.bin.xz`）や `.cache/` をコミットしない。** モデルは実行時に公式リリースから取得する。
- **ビルド成果物（`src/pymecari/_lib/*`, `build/`, `dist/`, `wheelhouse/`）をコミットしない。**
- **force push しない。** 履歴と公開済みタグを維持する。両ブランチとも管理者を含め PR 必須。
- 通常の作業と公開後の同期は `develop` へ **Merge commit**。`main` は `main` 起点の短命な
  `release/*` から **Squash merge** のみ。`develop` を直接スカッシュしない。
  [リリース手順](docs/RELEASING.md#release-branches) に従い、検証した `develop` とツリーの一致を確認する。
  タグは再検証した `main` のスカッシュ SHA に付け、公開後はその履歴を `develop` に戻す。
- **検証していないものを「対応済み」「✅」にしない。** 凡例は ✅ 検証済み / 🚧 検証中 / ❌ 非対応。
  未検証の箇所には `<!-- TODO(verify): ... -->` を付ける。
- **ドキュメントの数値（速度・メモリ・サイズ・精度）は実測値だけを書く。** 環境（OS、CPU、Python 版）を併記する。
- **Google 公式と誤認させる表現を使わない。** 「非公式」「コミュニティ」を明記し、上流への帰属（Copyright Google LLC、Apache-2.0）を残す。
- **import 時にネットワーク通信をしない。** モデル取得は必要なモデルの初回利用か明示的な取得操作に限る。学習キットの取得も明示指定時に限る。
- 例外を C ABI の境界に出さない（上流は `-fno-exceptions`）。ネイティブ側は stdout/stderr に書かず、不正入力で abort しない。
- C ABI の所有権に従い、単独の返却バッファは `mecari_free()`、バッチは `mecari_batch_destroy()` で解放する。借用したビューや `mecari_build_info()` の戻り値は解放しない。
- 上流の `japanese_analyzer_file_loader.h` は使わない（上流が本番非推奨と明記）。モデルはメモリ上のバイト列から、XZ 上限と FlatBuffers Verifier を通して読む。
- オフセットは Python の `str` 位置（`start`/`end`）と UTF-8 バイト位置（`byte_start`/`byte_end`）を混同しない。
- `accent_type` の `0`（平板）と `None`（アクセント情報なし）を混同しない。
- Mecari は品詞推定器ではない。品詞・原形を出す機能を足さない。
- README.md と README_ja.md は同じ内容に保つ。
- 機能・モデル・測定値を変更したら `pymecari-dev-workflow` の「開発と同時に Pages を更新する」に従い、
  英語（既定）と日本語（`.ja.md`）のガイドを同時に見直す。main からの自動公開前に未公開版の混入を確認する。

### 推論の高速化と比較記事

- 共通のC++処理を変えたら、[変更前のCLIとの照合](docs/BUILDING.md#independent-cli-comparison)も行う。変更前後のSHAとモデルを記録し、同じソースから作ったCLIでの試験と区別する。
- 0.7.0の他ライブラリ比較は[公開手順](docs/RELEASING.md#publishing-the-benchmark-comparison)に従う。未公開の版の数値を公開中のPagesに載せない。

## Claude Code の skill

`.claude/skills/` に、作業の進め方をまとめた skill がある。該当する作業の前に読むこと。

- `pymecari-dev-workflow` — ブランチと PR、CI、WSL でのビルドと検証、ドキュメントのルール
- `pymecari-upstream-update` — 上流 Mecari の新しいコミット・モデルへの追従
- `pymecari-release` — 版の決め方、リリース手順、PyPI の承認、告知文

## 関連ドキュメント

[README.md](README.md) / [docs/API.md](docs/API.md) / [docs/MODELS.md](docs/MODELS.md) /
[docs/BUILDING.md](docs/BUILDING.md) / [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) /
[docs/RELEASING.md](docs/RELEASING.md) / [docs/BENCHMARKS.md](docs/BENCHMARKS.md) /
[docs/PIPER_PLUS.md](docs/PIPER_PLUS.md) / [docs/PLATFORMS.md](docs/PLATFORMS.md) /
[docs/DATASET_PREPROCESSING.md](docs/DATASET_PREPROCESSING.md) / [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) /
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) / [CONTRIBUTING.md](CONTRIBUTING.md)
