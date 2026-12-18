"""Build the engine for Tauri's externalBin.

    python scripts/build_sidecar.py            # uses the current interpreter (engine venv)
    python scripts/build_sidecar.py --onedir   # force the one-folder layout
    python scripts/build_sidecar.py --onefile  # force the one-file layout

Writes apps/desktop/src-tauri/binaries/talentlens-engine-<rust-target-triple>[.exe],
the name Tauri expects for sidecars.

Windows uses the one-folder layout (ADR-054): the executable starts without unpacking
itself, and its libraries go to binaries/_internal/, which tauri.windows.conf.json ships
next to it. Other platforms use one file (macOS starts in about 1.4 s).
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
    onedir = os.name == "nt"
    if "--onedir" in sys.argv:
        onedir = True
    if "--onefile" in sys.argv:
        onedir = False
    triple = target_triple()
    sep = ";" if os.name == "nt" else ":"
    work = ENGINE / "build" / "pyinstaller"
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onedir" if onedir else "--onefile", "--console",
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
    internal = OUT_DIR / "_internal"
    shutil.rmtree(internal, ignore_errors=True)
    if onedir:
        built = work / "dist" / "talentlens-engine"
        shutil.copy2(built / exe, target)
        # The bootloader looks for _internal next to the executable, whatever its name.
        shutil.copytree(built / "_internal", internal)
    else:
        shutil.copy2(work / "dist" / exe, target)
    print(f"sidecar: {target} ({target.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
