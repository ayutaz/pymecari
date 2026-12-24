# Columnar preprocessing (measured)

Environment, source identity, warmup and limitations: [dated report](README.md).
Raw measurements: [columnar-1m-cache.json](columnar-1m-cache.json).

1,000,000 rows; model `prons`; fields `pron`; cache True.

| Version | Workers | Median seconds (range) | Records/s |
|---|---:|---:|---:|
| 0.3.0 | 0 | 5.106 (5.098–5.203) | 195865 |
| candidate | 0 | 5.457 (5.152–5.865) | 183245 |
| candidate | 1 | 5.712 (5.611–6.319) | 175055 |
| candidate | 2 | 3.975 (3.906–4.024) | 251556 |
| candidate | 4 | 3.552 (3.488–3.643) | 281564 |
| candidate | 8 | 4.052 (3.945–4.373) | 246802 |
| candidate | 16 | 6.524 (6.501–7.132) | 153286 |
