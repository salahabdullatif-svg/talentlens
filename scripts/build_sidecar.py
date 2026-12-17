"""Build the engine as a single executable for Tauri's externalBin.

    python scripts/build_sidecar.py            # uses the current interpreter (engine venv)

Writes apps/desktop/src-tauri/binaries/talentlens-engine-<rust-target-triple>[.exe],
the name Tauri expects for sidecars.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine"
OUT_DIR = ROOT / "apps" / "desktop" / "src-tauri" / "binaries"


def target_triple() -> str:
    if triple := os.environ.get("TAURI_TARGET_TRIPLE"):
        return triple
    out = subprocess.run(["rustc", "-vV"], capture_output=True, text=True, check=True).stdout
    return next(line.split(": ", 1)[1] for line in out.splitlines() if line.startswith("host:"))


def main() -> None:
    triple = target_triple()
    sep = ";" if os.name == "nt" else ":"
    work = ENGINE / "build" / "pyinstaller"
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--console",
        "--name", "talentlens-engine",
        "--distpath", str(work / "dist"),
        "--workpath", str(work / "work"),
        "--specpath", str(work),
        "--add-data", f"{ROOT / 'prompts'}{sep}prompts",
        "--add-data", f"{ROOT / 'taxonomies'}{sep}taxonomies",
        "--collect-data", "talentlens_engine",
        "--collect-all", "sqlite_vec",
        "--collect-all", "sqlcipher3",
        "--collect-submodules", "keyring",
        "--collect-submodules", "uvicorn",
        "--hidden-import", "argon2._ffi",
        # M1 document stack: Word templates, PDF engine, spreadsheets, ODF, fuzzy matching.
        "--collect-data", "docx",
        "--collect-binaries", "pymupdf",
        "--collect-submodules", "pymupdf",
        # M2 local semantic search: ONNX runtime, tokenizer and numpy (ADR-026). The model
        # itself is downloaded on request, never bundled.
        "--collect-binaries", "onnxruntime",
        "--collect-submodules", "onnxruntime",
        "--collect-all", "tokenizers",
        "--hidden-import", "numpy",
        # pymupdf 2.x ships an optional ML layout model; TalentLens does not use it.
        "--exclude-module", "pymupdf4llm",
        "--exclude-module", "pymupdf_layout",
        "--exclude-module", "pymupdf.layout",
        "--collect-submodules", "openpyxl",
        "--collect-submodules", "odf",
        "--collect-submodules", "rapidfuzz",
        "--hidden-import", "striprtf.striprtf",
        "--hidden-import", "multipart",
        "--hidden-import", "python_multipart",
        str(ENGINE / "packaging" / "entry.py"),
    ]
    subprocess.run(cmd, check=True, cwd=ENGINE)
    exe = "talentlens-engine.exe" if os.name == "nt" else "talentlens-engine"
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    target = OUT_DIR / (f"talentlens-engine-{triple}" + (".exe" if os.name == "nt" else ""))
    shutil.copy2(work / "dist" / exe, target)
    print(f"sidecar: {target} ({target.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
