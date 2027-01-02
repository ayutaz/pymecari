# モデルを選ぶ

| 作りたいもの | 選ぶモデル |
|---|---|
| ふりがな | `readings` |
| ふりがなとアクセント | `readings_pitch` |
| 読み上げ用の発音 | `prons` |
| 発音とアクセント | `prons_pitch` |
| 点字用の読み | `tenji` |

初めて解析したときに、選んだモデルがダウンロードされます。次回からは保存済みのモデルを再利用します。

## ネットにつながらない場所で使う { #offline-and-air-gapped-use }

接続できる環境で、必要なモデルを先に保存します。

```python
import pymecari

pymecari.download_model("prons_pitch")
with pymecari.Analyzer("prons_pitch", offline=True) as analyzer:
    print(analyzer.analyze("東京へ行きます").pron)
```

別の端末へ移す場合は `pymecari cache export` と `pymecari cache import` を使います。読み込みに失敗したら `pymecari doctor` で状態を確認してください。

[モデルの詳細と検証方法（英語）](https://ayutaz.github.io/pymecari/MODELS/)

## 保存場所 { #cache }

キャッシュ先は `PYMECARI_CACHE_DIR` で指定できます。同じモデルを複数の処理で使う場合は、保存先をそろえてください。

## モデルのサイズ { #sizes }

初回の取得には、圧縮ファイルと展開したモデルを保存する容量が必要です。[モデル別の容量一覧（英語）](https://ayutaz.github.io/pymecari/MODELS/#sizes)で確認してください。

## 点字用のモデル { #tenji }

`tenji` は点字用の読みを推定します。一般の発音やアクセントには `prons_pitch` を使ってください。

## 0.5.1で変わった読み { #051-output-changes }

モデル更新により「目下」などの読みが変わりました。0.5.0の結果を再現する場合はパッケージの版を固定してください。

## 0.7開発版でモデルを検証する

```python
import pymecari

report = pymecari.validate_model("prons_pitch", offline=True)
print(report["sha256"])
```

保存済みのモデルのハッシュと内部構造を確認できます。ファイルのパスも指定できます。
自作モデルは元のファイルを残し、想定したハッシュおよび評価文の出力と照合してください。
構造の検証だけでは、読みが正しいかどうかは分かりません。
