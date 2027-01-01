# 困ったときは

## インストールできない

`python --version` と `python -m pip --version` を実行して、同じ環境を使っているか確認してください。Python 3.11以上と[対応するOS・CPU](PLATFORMS.md)が必要です。

## モデルが見つからない

`pymecari doctor` で状態を確認します。オフライン環境にモデルがない場合は、接続できる環境で[先に保存](MODELS.md#offline-and-air-gapped-use)してください。

## 期待した読みと違う

ふりがなには `reading`、発音には `pronunciation` を使います。人名や地名の読みを指定する場合は、[文脈付き辞書](API.md#forced-readings-and-user-dictionaries)を使います。

## 問題を報告する

[不具合の報告](https://github.com/ayutaz/pymecari/issues)には、使用した版・OS・CPU・モデルと、公開できる最小の再現例を添えてください。個人情報や非公開の原稿は削除してください。

[エラー別の詳細（英語）](https://ayutaz.github.io/pymecari/TROUBLESHOOTING/)

## ソースからのビルドに失敗する { #building-from-source }

サブモジュールを取得し、BazeliskとClangが使えるかを確認します。[準備とビルド手順](BUILDING.md)
