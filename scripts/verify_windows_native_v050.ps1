<#
.SYNOPSIS
  Rebuild and smoke-test the Windows native v0.5.0 candidate.

This script is intentionally local-only. It assumes Visual Studio 18
Community, Git Bash, Bazelisk, and the v0.5 model fixture directory are
already installed. It never downloads models or publishes artifacts.
#>
[CmdletBinding()]
param(
  [Parameter(Mandatory = $true)]
  [ValidateScript({ if (-not (Test-Path -LiteralPath $_ -PathType Leaf)) {
        throw "Bazel wrapper not found: $_"
      }
      $true
    })]
  [string]$Bazel
)

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$cache = Join-Path $repo ".cache\v050"
$models = Join-Path $cache "windows-test-models"
$python = Join-Path $repo ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
  throw "Project virtualenv Python not found: $python"
}
if (-not (Test-Path -LiteralPath $models -PathType Container)) {
  throw "Windows model fixture directory not found: $models"
}
$env:BAZEL_SH = "C:\Program Files\Git\bin\bash.exe"
$env:MECARI_TEST_MODEL_DIR = $models
$env:PYMECARI_BAZEL_DISK_CACHE = Join-Path $cache "bazel-disk-windows"

& $python `
  (Join-Path $repo "scripts\build_native.py") `
  --bazel $Bazel --test --bazel-arg=--jobs=4 `
  --bazel-arg=--incompatible_enable_proto_toolchain_resolution=false `
  --ws-dir (Join-Path $cache "ws-v050-windows") `
  --out-dir (Join-Path $cache "windows-native") `
  --bin-dir (Join-Path $cache "windows-bin")
if ($LASTEXITCODE -ne 0) {
  throw "Windows native build/test failed with exit code $LASTEXITCODE"
}

$dll = Join-Path $cache "ws-v050-windows\bazel-bin\pymecari_native\mecari_capi.dll"
if (-not (Test-Path -LiteralPath $dll -PathType Leaf)) {
  throw "Native DLL was not produced: $dll"
}
$env:PYMECARI_NATIVE_LIB = $dll
$env:PYMECARI_CACHE_DIR = Join-Path $cache "windows-test-models"
$env:PYMECARI_OFFLINE = "1"
$env:PYTHONPATH = Join-Path $repo "src"
$env:PYTHONIOENCODING = "utf-8"

& $python -c @'
import os
from pathlib import Path
from pymecari import Analyzer, ForeignToKanaConverter, TenjiConverter

root = Path(os.environ["PYMECARI_CACHE_DIR"])
for model in ("readings", "readings_pitch", "prons", "prons_pitch", "tenji"):
    with Analyzer(model=model) as analyzer:
        result = analyzer.analyze("東京の23区")
        assert result.tokens, model
with ForeignToKanaConverter(root / "mecari_foreign_to_kana.bin", offline=True) as foreign:
    assert foreign.convert("hello")[0][1] == "はろー"
with TenjiConverter(
    mecari_model_path=root / "mecari_tenji.bin",
    whitespace_model_path=root / "ja_tenji_whitespace.bin",
    offline=True,
) as tenji:
    assert tenji.japanese_to_kana_for_tenji("東京の23区").output == "とーきょーの 23く"
    assert tenji.japanese_to_tenji("東京の23区").output == "⠞⠒⠈⠪⠒⠎⠀⠼⠃⠉⠩"
    assert tenji.tenji_to_hiragana("⠞⠒⠈⠪⠒⠎⠀⠼⠃⠉⠩").output == "とーきょーの　23く"
print("Windows native v0.5 smoke: PASS")
'@
$smoke_exit = $LASTEXITCODE
if ($smoke_exit -ne 0) {
  throw "Windows native smoke failed with exit code $smoke_exit"
}
