"""Build script to create a standalone jarvis-companion.exe executable with PyInstaller."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def build() -> None:
    companion_dir = Path(__file__).resolve().parent
    spec_file = companion_dir / "jarvis-companion.spec"

    print("=== Building Standalone JARVIS Companion Binary ===")
    print(f"Spec file: {spec_file}")

    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("[!] PyInstaller is not installed in the current environment.")
        print("    Install it via: pip install pyinstaller")
        print("    Then re-run: python build_exe.py")
        sys.exit(1)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--clean",
        "--noconfirm",
        str(spec_file),
    ]

    print(f"Executing: {' '.join(cmd)}")
    result = subprocess.run(cmd, cwd=companion_dir)
    if result.returncode == 0:
        dist_path = companion_dir / "dist" / "jarvis-companion.exe"
        print(f"\n[SUCCESS] Standalone executable generated at:\n  {dist_path}\n")
    else:
        print(f"\n[FAIL] PyInstaller build failed with exit code {result.returncode}")
        sys.exit(result.returncode)


if __name__ == "__main__":
    build()

