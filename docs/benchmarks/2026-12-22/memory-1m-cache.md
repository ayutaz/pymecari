# Columnar preprocessing (measured)

Environment, source identity, warmup and limitations: [dated report](README.md).
Raw measurements: [memory-1m-cache.json](memory-1m-cache.json).

1,000,000 rows; model `prons`; fields `pron`; cache True.

| Version | Workers | Median seconds (range) | Records/s |
|---|---:|---:|---:|
| candidate | auto | 4.272 (4.272–4.272) | 234067 |
