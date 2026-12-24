# Columnar preprocessing (measured)

Environment, source identity, warmup and limitations: [dated report](README.md).
Raw measurements: [columnar-100k.json](columnar-100k.json).

100,000 rows; model `prons`; fields `pron`; cache False.

| Version | Workers | Median seconds (range) | Records/s |
|---|---:|---:|---:|
| 0.3.0 | 0 | 3.966 (3.205–4.120) | 25217 |
| candidate | 0 | 3.500 (3.350–3.823) | 28571 |
| candidate | 1 | 4.786 (4.334–5.391) | 20892 |
| candidate | 2 | 4.731 (4.505–4.787) | 21139 |
| candidate | 4 | 4.512 (4.323–4.602) | 22165 |
| candidate | 8 | 4.953 (4.597–5.126) | 20189 |
| candidate | 16 | 6.782 (6.025–6.833) | 14745 |
