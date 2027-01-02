# ソースからビルドする

配布版を使う場合は[インストール方法](index.md#まず試す)をご覧ください。ここではネイティブライブラリを自分でビルドする手順を説明します。

## 準備

Python 3.11以上、Bazelisk、Clangを用意します。上流のソースはリポジトリが指定するコミットを使います。

```bash
git clone --recursive https://github.com/ayutaz/pymecari.git
cd pymecari
python scripts/build_native.py --with-cli
python -m pip install -e ".[dev]"
python -m pytest tests/unit
```

公式CLIとの比較にはモデルとテスト用の環境設定も必要です。

## 変更ごとの試験 { #which-checks-run }

| 変更内容 | 実行する試験 |
|---|---|
| Pagesの本文や画像 | サイトの厳格ビルド |
| 単体テストのみ | 変更したモジュール。共通設定を変えた場合は全件 |
| Pythonの機能 | 単体・結合試験とサンプルの確認 |
| ネイティブ実装 | Linuxのwheelや公式CLIとの比較 |
| パッケージのリリース | 全6環境のwheelとインストール試験 |

開発ブランチへのマージ後は同じ試験を繰り返しません。必要に応じて `full-ci` ラベルで全環境を検証します。

[OS別の設定と全手順（英語）](https://ayutaz.github.io/pymecari/BUILDING/)

## 0.7開発版の比較試験 { #independent-cli-comparison }

共有するC++実装を変更する前に、別の作業ディレクトリで比較用CLIをビルドします。
変更後のライブラリと同じモデル・入力で比べ、発音、句境界、アクセント核、トークン分割の差を別々に記録します。
[上流更新の検証](audit/v070-upstream.md)では、空白とゼロ幅接合子を組み合わせた例も使っています。
0013は0018と0019が利用する一括検索処理を含むので、キャッシュだけを比較するときはパッチ全体を外さないでください。
