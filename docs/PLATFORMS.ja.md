# 対応環境

## 0.6.0の検証結果 { #v060-release-evidence }

0.6.0の配布ファイルでは、次の6環境でインストールを検証しました。

| OS | CPU |
|---|---|
| Linux | x86_64、aarch64 |
| macOS | Appleシリコン、Intel |
| Windows | x64、ARM64 |

各環境でCPython 3.11〜3.15と、フリースレッド版3.13t〜3.15tを確認しました。合計48通りでオンライン取得、保存済みモデルの再利用、モデルがない場合のエラーを確認しています。

追加学習のツールはLinux x86_64とaarch64用です。WindowsではWSL2も利用できます。

[検証記録](audit/v060.md) · [対応環境の詳細と過去の試験（英語）](https://ayutaz.github.io/pymecari/PLATFORMS/)
