# Usage patterns / 用途別ガイド

pymecari is an **unofficial, community-maintained** binding for Google Mecari.
These are reproducible usage patterns, not claims of third-party production adoption.
The library sends no usage telemetry. Repository badges use public PyPI/GitHub counts;
they do not measure active users, private use or dataset quality.

| Need / 目的 | Starting point | Practical boundary |
|---|---|---|
| Contextual readings / 読み分け | [Context rules](API.md#forced-readings-and-user-dictionaries) | Check both target and unaffected sentences |
| Speech inputs / 音声合成 | [Mapping](reference/mapping.md), [Open JTalk migration](OPENJTALK.md) | Check the phone inventory, token boundaries and pitch conventions |
| Adapt pronunciation / 発音の追加学習 | [Training](TRAINING.md) | Use the separate Linux x86_64 kit and select the derived model explicitly |
| TTS/ASR dataset reading and accents / 音声データ前処理 | [Dataset guide](DATASET_PREPROCESSING.md), `pymecari preprocess` | Stream records, retain IDs/columns, checkpoint and validate output; no part-of-speech tagging |
| Large Parquet / Arrow / 大きい列指向データ | `preprocess data.parquet -o out.parquet --workers auto` | Input Row Groups/IPC file batches bound shard choices; benchmark your workload, do not assume more workers are faster |
| HF Dataset maps / HF Datasets 連携 | [hf_datasets.py](../examples/hf_datasets.py) | Process-local analyzer, thread budget and version/model cache identity; datasets/Arrow are optional |
| Streaming Dataset / ストリーミング | [Notebook](../examples/colab/pymecari_quickstart.ipynb) | Use batched map without collecting the complete dataset |
| Interactive inspection / 読み・アクセントの確認 | [Spaces source](../examples/spaces/README.md) | CPU demo with input and queue limits; local validation, no hosted deployment yet |
| Learn and measure / 最初に試す | [Colab/Jupyter guide](../examples/colab/README.md) | All cells tested locally; hosted Colab remains unverified |

The historical ITA-based 1M/10M Parquet workloads and their exact
limitations are recorded in [the measured results](benchmarks/2026-12-22/README.md).
The same report also includes three matched-dependency rounds on one million distinct
Wikipedia-derived segments, with source/license provenance; four workers did not
improve elapsed time. Repeated public-domain ITA texts test processing mechanics; they do not establish
linguistic accuracy on millions of distinct sentences. Keep numerical, output-
compatibility and human-quality claims separate. Third-party integrations are
outside the current development scope.

日本語: まず少量で出力を照合し、必要な列だけを選び、処理を再開できる状態で規模を広げてください。
モデルの読みとアクセントの品質は処理件数・速度とは別に評価します。ホスト環境による実測と
未確認の環境を混同せず、利用中の版に対応したガイドを参照してください。
