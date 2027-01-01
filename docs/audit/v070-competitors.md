# v0.7.0 競合・関連実装監査

調査日は 2027-01-01 JST。GitHub API の default branch、PyPI の配布メタデータ、各プロジェクトの README と実装入口を確認した。競合の公称値は pymecari の測定値として扱わない。実行比較は同じ入力・採点器・Windows 11 x64・Ryzen 9 5900X・CPython 3.12.13で別環境に分けた。

## 結論

- pymecariはMecari/Tenji公式モデルをCPUで読む軽量なPython/C ABIバインディングで、読み、発音、アクセント、点字、オフラインキャッシュ、前処理を一つの契約で扱う。
- Open JTalk系、Haqumei、Yomogi、Mecari-rsは直接のG2P比較対象である。0.6.0標準経路を置き換える根拠は得られないため、既定モデルは変更しない。
- g2pflow、mecari_vv、Yomi Arena、Style-Bert-VITS2、ESPnetは連携先であり、コアへ依存を追加しない。
- LexiBit-Yomi、kashi-g2p、chibi-yomi/chibi-tts、SLM-JA-G2P、LongTail-TTSは軽量化、ブラウザ、低頻度語、TTS評価の参考になる。モデル・データ・実行環境が異なるため、標準依存には採用しない。
- B17は固定難例とParakeetの読みデータで実行した。結果は機械可読記録 docs/benchmarks/v0.7.0-competitors.json にあり、音声をASRするSpeechFreq-Yomiとは別指標である。

## 固定した参照点

| 実装 | 参照先と先端 | ライセンス | 確認した特徴 | 判定 |
|---|---|---|---|---|
| pyopenjtalk | r9y9/pyopenjtalk@0f0fc44, PyPI 0.4.1 | MIT。Open JTalk/HTSは別帰属 | g2p、kana、Marine任意経路 | 比較対象 |
| pyopenjtalk-plus | tsukumijima/pyopenjtalk-plus@a55a622, PyPI 0.4.1.post11 | MIT。Open JTalk/HTS/Mecab は同梱の個別帰属 | Marine-plus、tsqyomi、ONNX、「何」判定、char_span、音素・アクセント・品詞map | 比較対象。追加依存は同梱しない |
| Haqumei | o24s/haqumei@8ace461, PyPI 0.12.5 | Apache-2.0と同梱ソフト個別表示 | Rust、mapping、未知語、IPA、候補、韻律 | 比較対象。未提供の確率を捏造しない |
| Yomogi | prj-beatrice/yomogi@fe1ee0d, PyPI 2.0.0 | MITと同梱ソフト個別帰属 | 依存の少ない読み、詳細結果、追加エントリ、同梱モデル | 読み比較対象 |
| Mecari-rs | willailora/mecari-rs@10c3513 | Apache-2.0 | Mecari Rust推論、モデル共有、thread別Analyzer | README公称の30,978件・速度は未再測定 |
| pymecari-readings | prj-beatrice/pymecari-readings@91b3a32 | Apache-2.0 | readings専用、未知語、Linux x86-64/CPython 3.12+ wheel | 読み専用の比較対象 |
| g2pflow | openvpi/g2pflow@1986b6b, PyPI 0.5.1 | MIT/Apache-2.0/CC-BY混在 | 複数候補、発音経路、設定検証、JapaneseKana/MeCab/Kashi | B10連携。標準依存へ追加しない |
| mecari_vv | 0266st/mecari_vv@7e09690 | MIT。音声・モデルは個別条件 | Mecari CLIからVOICEVOXトークン | 既存opt-in adapterで連携 |
| Yomi Arena | prj-beatrice/yomi-arena@67e1c31 | MIT | 複数読み推定器とLLM判定 | 独立readerとして提案済み |
| ESPnet | espnet/espnet@003eedb3 | Apache-2.0 | 大規模音声toolkit、pyopenjtalk日本語tokenizer | 連携候補。必須依存にしない |
| Style-Bert-VITS2 | litagin02/Style-Bert-VITS2@66de777 | AGPL-3.0 | BERT tokenizationと phones/tones/word2ph | 既存adapterを維持 |
| chibi-tts | simulacra-inc/chibi-tts@3434ee5 | Apache-2.0 | 24kHz TTS、chibi-yomi、ブラウザ小型モデル | TTS製品。標準依存にしない |
| LongTail-TTS | SakanaAI/longtail-tts@e64d128 | リポジトリ表示は未確定 | SpeechFreq-Yomi、Joyo、JSUTを使う教師/TTS評価 | 音声評価の参考 |
| kashi-g2p | Xiantaidu/kashi-g2p, v1.1.0 d737cd3 | Apache-2.0 | 歌詞向け候補＋global decoding、ONNX CPU | 歌詞ドメインの比較候補 |
| LexiBit-Yomi | HF model card sizumita/lexibit-yomi | model CC-BY-SA-4.0。runtime codeはApache-2.0 | 338k surfaceのLOUDS辞書、WFST、CRF、int4/int8、WASM | C01の参考。同梱しない |
| libkuraji | nishimotz/libkuraji@c444a38 | BSD-3-Clause | NVDA由来日本語点字、位置map、Unicode点字 | B18独立比較候補 |
| SLM-JA-G2P | model card t2-fujii/slm-ja-g2p-v11-lora | ベースMIT。LoRA・データはカード条件 | 1B LoRA、beam search、GPU 6-8GB推奨 | 教師候補。CPU標準にしない |

GitHub APIでは LexiBit-Yomi と SakanaAI/speechfreq-yomi-bench のcanonical repositoryは確認できなかった。HFのカードを唯一の参照先にし、類似名の別パッケージを採用しない。

## 参照元と配布フットプリント

機械可読なURL・参照コミットは `docs/benchmarks/v0.7.0-competitors.json` の `provenance` に固定した。GitHub APIのdefault branch先端を調査日に取得し、PyPIの比較版も同じ記録に置いた。以下のサイズは、比較に使用した一時的なCPython 3.12.13/Windows x64環境で `importlib.metadata` の配布ファイルを合計した値であり、ダウンロードサイズ、展開モデル、キャッシュ、pymecariのリリースサイズではない。

| 配布物 | version | installed distribution bytes |
|---|---:|---:|
| pyopenjtalk-plus | 0.4.1.post11 | 113,784,950 |
| haqumei | 0.12.5 | 55,947,847 |
| yomogi | 2.0.0 | 1,483,899 |
| g2pflow | 0.5.1 | 817,675 |
| rapidfuzz（比較環境の依存） | 4.0.1 | 7,815,577 |
| numpy（比較環境の依存） | 2.6.0 | 47,399,259 |

この表は依存をpymecariへ追加する提案ではない。ネイティブライブラリ、モデル、OS/ABIが異なるため、単純な足し算を「実行時メモリ」や「wheelサイズ」と解釈しない。

## B17 実行比較

固定入力は benchmarks/data/hard_readings.tsv 165行とParakeet Edition 13,536行。採点器は benchmarks/eval_external.py のstrict whole-string、loose normalization、CER、MERを使用した。各環境は Windows 11 Education x64、Ryzen 9 5900X、CPython 3.12.13の独立virtualenvで実行し、同じ入力ハッシュと採点器にした。pronsは発音、readingsは読みを評価する。target_hitsはParakeetタグ付き範囲の局所指標で、文全体の正解率ではない。

| 実装 | 入力 | strict | loose | CER | MER | 備考 |
|---|---|---:|---:|---:|---:|---|
| pymecari 0.6.0 prons | hard 165 | 148 | 150 | 1.527% | 1.578% | baseline |
| pyopenjtalk-plus 0.4.1.post11 | hard 165 | 83 | 152 | 5.344% | 5.471% | default |
| Haqumei 0.12.5 | hard 165 | 84 | 153 | 5.242% | 5.366% | default |
| pymecari 0.6.0 readings | Parakeet 13,536 | 4,299 | 4,392 | 3.375% | 3.474% | target 13,169/13,536 |
| Yomogi 2.0.0 | Parakeet 13,536 | 4,404 | 4,497 | 3.293% | 3.404% | target 13,372/13,536 |

この結果だけで優劣を断定しない。hardは小規模自作難例、Parakeetは音声評価ではなくタグ付き読みである。Mecari-rsのREADME速度値も未再測定である。pyopenjtalk-plusの通常経路は上表の固定環境で比較済みだが、追加モデルを使う結果は下記に分けた。

### B17 追加オプションの実行可否

既存の `pyopenjtalk-plus==0.4.1.post11` 環境で、`g2p` のオプションを実際に呼び出した。
通常の `g2p(text)` は動作した。`run_marine=True` は、公式に記載された任意依存
`marine-plus>=0.0.6.post4` が環境にないため `ImportError` になった。
[`marine-plus` の PyPI メタデータ](https://pypi.org/project/marine-plus/0.0.6.post4/)
では `marine-plus==0.0.6.post4` は Apache-2.0 だが、`torch>=2.0` を含む依存を追加する。
Windows と Python 3.12 を対象にした実行は可能とされる一方、今回の比較環境には
Torch、Marine の学習済み重み、依存ライセンス一式がなく、追加導入は500 MBを超える
可能性があるため実施しなかった。

`use_tsqyomi=True` はモデル未ロードの状態では `RuntimeError` になった。追加依存
（`tokenizers`、`onnxruntime`）を隔離環境へ入れた後、固定した v6 の3ファイルを
ローカル `model_dir` からCPUで読み込み、hard 165文を実行できた。
使用版は [v6 の固定リビジョン](https://huggingface.co/Aivis-Project/tsqyomi-models/tree/917a89d2c93420d1c43213c1e0232b25f7a6aa5f)。
`load_model()` は
[`Aivis-Project/tsqyomi-models`](https://huggingface.co/Aivis-Project/tsqyomi-models)
からONNXモデルを取得する仕様で、APIの
ツリーを調査した時点で v1〜v6 のモデルは各約74〜141 MB、各バージョンのtokenizerは
約6.7 MBだった。全6版を取得すると500 MBを超える。LICENSE.txt はリポジトリにあるが、
実行時モデルの利用条件を確認するため、v6のLICENSE.txtも取得した。LICENSEはMIT
（SHA-256 `9f0d948e295c93703508d470a112b1004f29351f41ba33a32dd692adaed0f7c3`）である。
v6の固定ファイルは次のハッシュだった。

| asset | bytes | SHA-256 |
|---|---:|---|
| `model.onnx` | 141,194,012 | `e167967ab2f43f5c62ab27b7e8e189cd6dace588247be31e47eec8613b08378e` |
| `tokenizer.json` | 6,718,495 | `602e630d3368fe905ace80022f235b21ca1461fcad28dfe40d073a19cfade22f` |
| `metadata.json` | 46,404 | `6a0734cf21c802169deaffe719bc2ef12bb9d0be37e54b61ed27aa89394723d` |

同じ `hard_readings.tsv`（165文、入力SHA-256 `80fce7ec7f6641a23adb2d600742720e7ac8273afe38e7c557b6677551a07b59`）を
`kana=True` で評価した。CPU 1スレッドで推論時間は0.869秒だった。
strict一致は92/165、loose一致は163/165、CER 3.9186%、MER 4.0505%だった。
73件のstrict不一致のうち71件はワ/ハ、ヘ/エ、オ/ヲの置換だけだった。
これは既存のpyopenjtalk-plus通常経路の83/165 strict、152/165 looseと同じ採点条件で比較できる。
音声品質や一般化を示す数値ではなく、固定hard文のG2P機械評価である。

再現する場合は、比較用の隔離環境で `pip install 'pyopenjtalk-plus[marine]'` または
`pip install 'pyopenjtalk-plus[tsqyomi]'` を行い、追加依存とモデルのライセンス・SHA・
ディスク使用量を記録してから、上表と同じ `hard_readings.tsv` と採点器で測定する。
標準依存への追加、pymecari の既定経路変更、追加モデルの再配布は採用しない。

## C01 軽量化・量子化

固定した対照8文では量子化後も変化しなかったが、広い対象外386文では量子化だけで発音と句が各2件変化した。上流Mecariの公式推論形式にint4はない。LexiBit-Yomiはint4/int8・WASM・1.10M/2.77Mパラメータの有力例だが、辞書・モデル・データのライセンスと出力契約が異なる。

判定は REJECTED（標準モデルへのint4/prune導入）。上流形式との互換性がなく、5モデル契約を保てず、専用モデルの配布・更新・ライセンス監査が増えるためである。今版はfixed8の再現性、checksum、offline cacheを改善対象とし、専用読みモデルは独立パッケージとして将来評価する。

## C02 用途特化モデル

判定は REJECTED（標準配布への追加）。readings、prons、prons_pitch、tenjiは既に用途別モデルとして存在する。追加モデルには公式モデルとの差分評価、配布サイズ、更新、ライセンス、6種類のwheelとPythonの行列が必要で、0.7.0の測定根拠がない。pymecari-readingsやLexiBit-Yomiは連携・比較資料に留める。

## 状態

| ID | 状態 | 根拠 |
|---|---|---|
| B17 | DONE | 固定入力、同一採点器、最新参照点、機械可読結果、限界を記録 |
| C01 | REJECTED | fixed8を維持。int4/pruneは互換性・ライセンス根拠不足 |
| C02 | REJECTED | 既存用途別モデルで要件を満たし、追加モデルの評価不足 |

## 再現

PowerShellで独立環境のPythonを使い、benchmarks/eval_external.pyにhard_readings.tsvを渡す。各runで別の出力名を使う。評価データは再配布せず、取得元revisionとSHA-256だけを記録する。

## 比較対象の範囲

- [SpeechFreq-Yomi](../benchmarks/v0.7.0-speechfreq.md) は G2P で対象語の読みを測定した。音声合成と ASR の検証は別に必要。
- tsqyomi v6 は測定済み。MARINE は追加の実行環境と学習済み重みの確認が残る。
- [libkuraji との比較](../benchmarks/v0.7.0-accent-tenji.md) は固定したテストの出力文字列を対象にした。外部ツールの位置マップや NVDA の操作は未検証。
<!-- TODO(verify): MARINE のアクセント評価と外部点字ツールの位置対応 -->

## 実装後の再確認

2027-01-01 JST に PyPI の配布メタデータを再取得した。
[pyopenjtalk](https://pypi.org/project/pyopenjtalk/0.4.1/)、
[pyopenjtalk-plus](https://pypi.org/project/pyopenjtalk-plus/0.4.1.post11/)、
[Haqumei](https://pypi.org/project/haqumei/0.12.5/)、
[Yomogi](https://pypi.org/project/yomogi/2.0.0/)、
[g2pflow](https://pypi.org/project/g2pflow/0.5.1/) は評価時と同じ版だった。
[g2pflow の候補表現](https://github.com/openvpi/g2pflow) との連携は任意の
`pymecari.compat.g2pflow` に分離した。SudachiPy 0.7.0 は形態素解析の連携候補であり、
同一タスクの発音推定器としての順位付けは行わなかった。

## 最終再取得

作業中の再取得でも、Mecari `4c44452e`、pyopenjtalk-plus
`a55a622`、Haqumei `8ace461`、Yomogi `fe1ee0d`、g2pflow `1986b6b`、
Style-Bert-VITS2 `66de777`、LongTail-TTS `e64d128` は記録済みの参照点から
変化しなかった。libkuraji の一覧は、実際の点字テストに使用した
`c444a38` に揃えた。いずれも標準依存へ追加する根拠や、0.7.0で
既存の評価をやり直すほどの契約変更は確認できなかった。
Tenji で検出したビルド用の読み込み処理の変更は
[上流の差分監査](v070-upstream.md)に分けて記録した。
