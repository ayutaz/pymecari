# Columnar preprocessing (measured)

Environment, source identity, warmup and limitations: [dated report](README.md).
Raw measurements: [final-100k.json](final-100k.json).

100,000 rows; model `prons`; fields `pron`; cache False.

| Version | Workers | Median seconds (range) | Records/s |
|---|---:|---:|---:|
| 0.3.0 | 0 | 3.656 (3.501–3.657) | 27349 |
| candidate | 0 | 3.564 (3.452–3.704) | 28061 |
| candidate | 4 | 4.784 (4.695–4.917) | 20904 |
