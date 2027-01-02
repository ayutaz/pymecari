# 解析の仕組み

Pythonの関数が入力をUTF-8に変換し、同じプロセス内でMecariのC++実装を呼び出します。文ごとに外部コマンドを起動する必要はありません。

## C言語との境界 { #3-c-abi }

PythonとネイティブライブラリはC ABIを通してデータを交換します。返された解析結果はPythonのオブジェクトに変換し、ネイティブ側のバッファは専用の関数で解放します。

## モデルの読み込み { #6-model-loading }

`import` の時点ではダウンロードしません。初めて使うときにモデルを取得して検証します。展開済みのモデルは、可能な場合にメモリマップで読み込みます。

[開発時の仕様](design/python_api_contract.md) · [内部構成の詳細（英語）](https://ayutaz.github.io/pymecari/ARCHITECTURE/)
