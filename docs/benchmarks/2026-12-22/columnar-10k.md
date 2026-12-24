# Columnar preprocessing (measured)

Environment, source identity, warmup and limitations: [dated report](README.md).
Raw measurements: [columnar-10k.json](columnar-10k.json).

10,000 rows; model `prons`; fields `pron`; cache False.

| Version | Workers | Median seconds (range) | Records/s |
|---|---:|---:|---:|
| 0.3.0 | 0 | 0.570 (0.567–0.876) | 17537 |
| candidate | 0 | 0.568 (0.536–0.620) | 17597 |
| candidate | 1 | 1.633 (1.474–1.639) | 6124 |
| candidate | 2 | 1.749 (1.657–1.900) | 5719 |
| candidate | 4 | 1.768 (1.754–1.808) | 5655 |
| candidate | 8 | 1.863 (1.816–1.923) | 5369 |
| candidate | 16 | 2.347 (2.322–2.478) | 4260 |
