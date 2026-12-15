"""Shared helpers for the pymecari benchmarks (standard library only).

This module is imported both by the orchestrator scripts and by worker
processes that run inside other virtual environments (pyopenjtalk,
pyopenjtalk-plus), so it must not import anything outside the standard
library.
"""

from __future__ import annotations

import json
import math
import os
import platform
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Iterable, Sequence

BENCH_DIR = Path(__file__).resolve().parent
REPO_ROOT = BENCH_DIR.parent
DATA_DIR = BENCH_DIR / "data"
HARD_READINGS_TSV = DATA_DIR / "hard_readings.tsv"
DOWNLOAD_DIR = DATA_DIR / "downloads"

MODEL_NAMES = ("readings", "readings_pitch", "prons", "prons_pitch")


# ---------------------------------------------------------------------------
# Environment / memory
# ---------------------------------------------------------------------------


def _cpu_name() -> str:
    system = platform.system()
    try:
        if system == "Darwin":
            out = subprocess.run(
                ["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True, timeout=5
            )
            if out.returncode == 0 and out.stdout.strip():
                return out.stdout.strip()
        elif system == "Linux":
            with open("/proc/cpuinfo", encoding="utf-8", errors="replace") as f:
                for line in f:
                    if line.lower().startswith("model name"):
                        return line.split(":", 1)[1].strip()
        elif system == "Windows":
            return platform.processor() or os.environ.get("PROCESSOR_IDENTIFIER", "")
    except Exception:  # pragma: no cover - best effort
        pass
    return platform.processor() or "unknown"


def environment_info() -> dict[str, Any]:
    """Describe the machine the numbers were measured on."""
    is_ci = os.environ.get("CI", "").lower() == "true" or os.environ.get("GITHUB_ACTIONS") == "true"
    info: dict[str, Any] = {
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "os": platform.system(),
        "os_release": platform.release(),
        "os_version": platform.version(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu": _cpu_name(),
        "cpu_count_logical": os.cpu_count(),
        "python": sys.version.split()[0],
        "python_implementation": platform.python_implementation(),
        "python_executable": sys.executable,
        "is_ci": is_ci,
        "github_actions": os.environ.get("GITHUB_ACTIONS") == "true",
        "runner_os": os.environ.get("RUNNER_OS"),
        "runner_arch": os.environ.get("RUNNER_ARCH"),
        "runner_name": os.environ.get("RUNNER_NAME"),
        "runner_environment": os.environ.get("RUNNER_ENVIRONMENT"),
    }
    try:
        gil = getattr(sys, "_is_gil_enabled", None)
        info["gil_enabled"] = gil() if gil else True
    except Exception:
        info["gil_enabled"] = None
    if platform.system() == "Darwin":
        try:
            out = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5)
            info["memory_bytes"] = int(out.stdout.strip())
        except Exception:
            pass
    elif platform.system() == "Linux":
        try:
            with open("/proc/meminfo", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("MemTotal:"):
                        info["memory_bytes"] = int(line.split()[1]) * 1024
                        break
        except Exception:
            pass
    return info


def current_rss_bytes() -> int | None:
    """Current resident set size of this process, or None if it cannot be measured."""
    try:
        import psutil  # type: ignore[import-not-found]

        return int(psutil.Process().memory_info().rss)
    except Exception:
        pass
    if sys.platform.startswith("linux"):
        try:
            with open("/proc/self/statm", encoding="ascii") as f:
                pages = int(f.read().split()[1])
            return pages * os.sysconf("SC_PAGE_SIZE")
        except Exception:
            return None
    if sys.platform == "darwin":
        try:
            out = subprocess.run(
                ["ps", "-o", "rss=", "-p", str(os.getpid())], capture_output=True, text=True, timeout=5
            )
            return int(out.stdout.strip()) * 1024
        except Exception:
            return None
    return None


def peak_rss_bytes() -> tuple[int | None, str]:
    """Peak RSS of this process and the method used.

    POSIX: resource.getrusage (ru_maxrss is bytes on macOS, KiB on Linux).
    Windows: psutil peak_wset when psutil is installed, otherwise None.
    """
    try:
        import resource

        maxrss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        if sys.platform == "darwin":
            return int(maxrss), "resource.getrusage(ru_maxrss, bytes)"
        return int(maxrss) * 1024, "resource.getrusage(ru_maxrss, KiB)"
    except ImportError:
        pass
    try:
        import psutil  # type: ignore[import-not-found]

        mi = psutil.Process().memory_info()
        peak = getattr(mi, "peak_wset", None)
        if peak is not None:
            return int(peak), "psutil.memory_info().peak_wset"
    except Exception:
        pass
    return None, "unavailable (Windows without psutil)"


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------


def percentile(sorted_values: Sequence[float], q: float) -> float:
    """Linear-interpolated percentile (q in [0, 100]) of already sorted values."""
    if not sorted_values:
        return float("nan")
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    pos = (len(sorted_values) - 1) * q / 100.0
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return float(sorted_values[lo])
    return float(sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo))


def latency_summary(seconds: Iterable[float]) -> dict[str, Any]:
    vals = sorted(seconds)
    if not vals:
        return {"n": 0}
    total = sum(vals)
    return {
        "n": len(vals),
        "mean_ms": statistics.fmean(vals) * 1e3,
        "p50_ms": percentile(vals, 50) * 1e3,
        "p95_ms": percentile(vals, 95) * 1e3,
        "p99_ms": percentile(vals, 99) * 1e3,
        "min_ms": vals[0] * 1e3,
        "max_ms": vals[-1] * 1e3,
        "sentences_per_sec": len(vals) / total if total > 0 else None,
    }


# ---------------------------------------------------------------------------
# Corpora
# ---------------------------------------------------------------------------


def load_hard_readings(path: Path = HARD_READINGS_TSV) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    header: list[str] | None = None
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.rstrip("\n").rstrip("\r")
            if not line or line.startswith("#"):
                continue
            cols = line.split("\t")
            if header is None:
                header = cols
                continue
            cols += [""] * (len(header) - len(cols))
            rows.append(dict(zip(header, cols)))
    return rows


def perf_corpus(quick: bool = False) -> list[str]:
    """Self-made sentences (from hard_readings.tsv) plus concatenations for longer inputs.

    Deterministic: the same list every run.
    """
    base = [r["text"] for r in load_hard_readings()]
    out = list(base)
    # Longer inputs: join consecutive sentences (2, 4, 8, 16 at a time).
    for k in (2, 4, 8, 16):
        for i in range(0, len(base) - k + 1, k):
            out.append("".join(base[i : i + k]))
    if quick:
        out = out[::4]
    return out


LENGTH_BUCKETS = ((1, 20), (21, 60), (61, 150), (151, 400), (401, 10_000))


def length_bucket(n_chars: int) -> str:
    for lo, hi in LENGTH_BUCKETS:
        if lo <= n_chars <= hi:
            return f"{lo}-{hi}" if hi < 10_000 else f"{lo}+"
    return "0"


# ---------------------------------------------------------------------------
# Kana / mora utilities
# ---------------------------------------------------------------------------

_SMALL = set("ャュョァィゥェォヮ")
_KATA_RE = re.compile(r"[ァ-ヴー]")


def hira_to_kata(s: str) -> str:
    return "".join(chr(ord(c) + 0x60) if "ぁ" <= c <= "ゖ" else c for c in s)


def kana_only(s: str) -> str:
    """Katakana and the long-vowel mark only (punctuation, spaces, symbols removed)."""
    s = hira_to_kata(s)
    return "".join(c for c in s if _KATA_RE.fullmatch(c))


def split_moras(kana: str) -> list[str]:
    moras: list[str] = []
    for c in kana:
        if c in _SMALL and moras:
            moras[-1] += c
        else:
            moras.append(c)
    return moras


# Strict normalization: spelling variants that are pronounced identically.
_STRICT_MAP = str.maketrans({"ヲ": "オ", "ヅ": "ズ", "ヂ": "ジ", "ヮ": "ァ"})

_VOWEL_OF: dict[str, str] = {}
for _row, _v in (
    ("アカガサザタダナハバパマヤラワァャ", "ア"),
    ("イキギシジチヂニヒビピミリィ", "イ"),
    ("ウクグスズツヅヌフブプムユルゥュヴ", "ウ"),
    ("エケゲセゼテデネヘベペメレェ", "エ"),
    ("オコゴソゾトドノホボポモヨロヲォョ", "オ"),
):
    for _c in _row:
        _VOWEL_OF[_c] = _v


def normalize_pron(kana: str, mode: str = "strict") -> str:
    """Normalize a pronunciation string for comparison.

    strict: kana only, ヲ→オ, ヅ→ズ, ヂ→ジ.
    loose:  strict + long vowels written out as vowels (ー → preceding vowel,
            e-row + イ → e-row + エ, o-row + ウ → o-row + オ). Mora count is preserved.
    """
    s = kana_only(kana).translate(_STRICT_MAP)
    if mode == "strict":
        return s
    moras = split_moras(s)
    out: list[str] = []
    for m in moras:
        prev_v = _VOWEL_OF.get(out[-1][-1]) if out else None
        if m == "ー" and prev_v:
            out.append(prev_v)
        elif m == "イ" and prev_v == "エ":
            out.append("エ")
        elif m == "ウ" and prev_v == "オ":
            out.append("オ")
        else:
            out.append(m)
    return "".join(out)


def edit_alignment(ref: Sequence[str], hyp: Sequence[str]) -> tuple[int, list[tuple[int | None, int | None]]]:
    """Levenshtein distance and an alignment (pairs of ref/hyp indices, None for gaps)."""
    n, m = len(ref), len(hyp)
    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        dp[i][0] = i
    for j in range(m + 1):
        dp[0][j] = j
    for i in range(1, n + 1):
        ri = ref[i - 1]
        row, prev = dp[i], dp[i - 1]
        for j in range(1, m + 1):
            cost = 0 if ri == hyp[j - 1] else 1
            row[j] = min(prev[j] + 1, row[j - 1] + 1, prev[j - 1] + cost)
    pairs: list[tuple[int | None, int | None]] = []
    i, j = n, m
    while i > 0 or j > 0:
        if i > 0 and j > 0 and dp[i][j] == dp[i - 1][j - 1] + (0 if ref[i - 1] == hyp[j - 1] else 1):
            pairs.append((i - 1, j - 1))
            i, j = i - 1, j - 1
        elif i > 0 and dp[i][j] == dp[i - 1][j] + 1:
            pairs.append((i - 1, None))
            i -= 1
        else:
            pairs.append((None, j - 1))
            j -= 1
    pairs.reverse()
    return dp[n][m], pairs


# ---------------------------------------------------------------------------
# OpenJTalk full-context labels
# ---------------------------------------------------------------------------

_F_RE = re.compile(r"/F:(\w+)_(\w+)#(\w+)_(\w+)@(\w+)_(\w+)\|(\w+)_(\w+)")
_A_RE = re.compile(r"/A:([-\w]+)\+(\w+)\+(\w+)")
_I_RE = re.compile(r"/I:(\w+)-(\w+)@(\w+)\+(\w+)&(\w+)-(\w+)\|(\w+)\+(\w+)")
_P_RE = re.compile(r"\-(.+?)\+")


def phrases_from_fullcontext(labels: Sequence[str]) -> list[dict[str, int]]:
    """Accent phrases (mora count, accent type) from HTS full-context labels.

    A phrase is identified by (I:i3 = breath group index, F:f5 = phrase index in the
    breath group). F:f1 = moras in the phrase, F:f2 = accent type (nucleus mora).
    A:a2 (mora position in phrase) is used to count the moras actually present, as a
    cross-check against F:f1.

    OpenJTalk (JPCommon) writes heiban phrases as F:f2 == F:f1, i.e. the same value as a
    nucleus on the last mora, so the labels cannot tell heiban from a phrase-final
    nucleus. Such phrases are returned with accent 0 (heiban) and accent_raw == f1.
    """
    phrases: list[dict[str, int]] = []
    key_prev: tuple[str, str] | None = None
    for lab in labels:
        pm = _P_RE.search(lab)
        if not pm or pm.group(1) in ("sil", "pau"):
            continue
        fm, am, im = _F_RE.search(lab), _A_RE.search(lab), _I_RE.search(lab)
        if not fm or not am or not im or fm.group(1) == "xx":
            continue
        key = (im.group(3), fm.group(5))
        a2 = int(am.group(2))
        if key != key_prev:
            f1, f2 = int(fm.group(1)), int(fm.group(2))
            phrases.append({"moras": f1, "accent": 0 if f2 == f1 else f2, "accent_raw": f2, "seen_moras": a2})
            key_prev = key
        else:
            phrases[-1]["seen_moras"] = max(phrases[-1]["seen_moras"], a2)
    return phrases


# ---------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, default=str)
        f.write("\n")


def fmt(v: Any, digits: int = 2) -> str:
    if v is None:
        return "-"
    if isinstance(v, float):
        if math.isnan(v):
            return "-"
        return f"{v:.{digits}f}"
    return str(v)


def mib(v: int | None) -> str:
    return "-" if v is None else f"{v / (1024 * 1024):.1f}"


def md_table(headers: Sequence[str], rows: Iterable[Sequence[Any]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for r in rows:
        lines.append("| " + " | ".join(str(x) for x in r) + " |")
    return "\n".join(lines)


def run_worker(cmd: Sequence[str], *, env: dict[str, str] | None = None, timeout: float = 3600) -> dict[str, Any]:
    """Run a worker subprocess that prints one JSON object on its last stdout line."""
    full_env = dict(os.environ)
    full_env.setdefault("PYTHONIOENCODING", "utf-8")
    if env:
        full_env.update(env)
    proc = subprocess.run(list(cmd), capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env=full_env, timeout=timeout)
    if proc.returncode != 0:
        return {
            "ok": False,
            "error": f"worker exited with {proc.returncode}",
            "stderr_tail": proc.stderr[-4000:],
            "cmd": list(cmd),
        }
    last = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""
    try:
        res = json.loads(last)
    except json.JSONDecodeError:
        return {"ok": False, "error": "worker output is not JSON", "stdout_tail": proc.stdout[-2000:],
                "stderr_tail": proc.stderr[-2000:], "cmd": list(cmd)}
    res.setdefault("ok", True)
    return res


def pymecari_env(pythonpath: str | None) -> dict[str, str]:
    env: dict[str, str] = {}
    if pythonpath:
        old = os.environ.get("PYTHONPATH")
        env["PYTHONPATH"] = pythonpath + (os.pathsep + old if old else "")
    return env


def default_pymecari_pythonpath() -> str | None:
    """Use the source tree (src/) when it has a built native library, otherwise rely on an installed wheel."""
    lib_dir = REPO_ROOT / "src" / "pymecari" / "_lib"
    if lib_dir.is_dir() and any(p.suffix in (".so", ".dylib", ".dll") for p in lib_dir.iterdir()):
        return str(REPO_ROOT / "src")
    return None


# ---------------------------------------------------------------------------
# OpenJTalk virtual environments
# ---------------------------------------------------------------------------

# pyopenjtalk and pyopenjtalk-plus both install the import package `pyopenjtalk`,
# so they cannot live in the same environment. Each gets its own venv.
OJT_PACKAGES: dict[str, list[str]] = {
    "pyopenjtalk": ["pyopenjtalk", "psutil"],
    # The onnxruntime extra enables pyopenjtalk-plus's "何" reading prediction (its recommended setup).
    "pyopenjtalk-plus": ["pyopenjtalk-plus[onnxruntime]", "psutil"],
}
DEFAULT_VENV_BASE = REPO_ROOT / ".cache" / "bench-venvs"


def _venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def ensure_ojt_venv(name: str, base: Path = DEFAULT_VENV_BASE, *, install: bool = True,
                    python_version: str = "3.12") -> Path:
    """Return the interpreter of the venv for `name`, creating it with uv (or venv+pip) when missing.

    Never installs into the global environment.
    """
    import shutil

    venv = base / name
    py = _venv_python(venv)
    # Running g2p once also downloads pyopenjtalk's dictionary if needed, so that it is never timed.
    warm = [str(py), "-c", "import pyopenjtalk; pyopenjtalk.g2p('あ')"]
    ok = py.is_file() and subprocess.run(warm, capture_output=True).returncode == 0
    if ok:
        return py
    if not install:
        raise RuntimeError(f"{name} venv not found at {venv} (run without --no-install)")
    base.mkdir(parents=True, exist_ok=True)
    uv = shutil.which("uv")
    if uv:
        subprocess.run([uv, "venv", "-q", "-p", python_version, str(venv)], check=True)
        subprocess.run([uv, "pip", "install", "-q", "-p", str(py), *OJT_PACKAGES[name]], check=True)
    else:
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
        subprocess.run([str(py), "-m", "pip", "install", "-q", *OJT_PACKAGES[name]], check=True)
    subprocess.run(warm, check=True, capture_output=True)
    return py


def package_versions(python: str | Path, names: Sequence[str]) -> dict[str, str | None]:
    code = (
        "import json,sys\nfrom importlib.metadata import version\nout={}\n"
        "for n in sys.argv[1:]:\n    try: out[n]=version(n)\n    except Exception: out[n]=None\n"
        "print(json.dumps(out))"
    )
    proc = subprocess.run([str(python), "-c", code, *names], capture_output=True, text=True)
    try:
        return json.loads(proc.stdout.strip().splitlines()[-1])
    except Exception:
        return {n: None for n in names}
