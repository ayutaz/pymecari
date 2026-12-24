# Columnar preprocessing (measured)

Environment, source identity, warmup and limitations: [dated report](README.md).
Raw measurements: [columnar-1m.json](columnar-1m.json).

1,000,000 rows; model `prons`; fields `pron`; cache False.

| Version | Workers | Median seconds (range) | Records/s |
|---|---:|---:|---:|
| 0.3.0 | 0 | 38.692 (35.218–39.458) | 25845 |
| candidate | 0 | 36.672 (34.399–37.485) | 27269 |
| candidate | 1 | 37.248 (35.009–38.784) | 26847 |
| candidate | 2 | 36.922 (34.611–50.200) | 27084 |
| candidate | 4 | 36.786 (35.068–39.340) | 27184 |
| candidate | 8 | 37.730 (36.267–38.463) | 26504 |
| candidate | 16 | 43.404 (41.313–46.562) | 23039 |
