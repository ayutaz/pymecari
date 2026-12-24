# Columnar preprocessing (measured)

Environment, source identity, warmup and limitations: [dated report](README.md).
Raw measurements: [columnar-10m.json](columnar-10m.json).

10,000,000 rows; model `prons`; fields `pron`; cache False.

| Version | Workers | Median seconds (range) | Records/s |
|---|---:|---:|---:|
| candidate | 4 | 361.165 (361.165–361.165) | 27688 |
