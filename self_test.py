from __future__ import annotations

import compileall
import shutil
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent


def run(command: list[str]) -> int:
    print("$", " ".join(command))
    completed = subprocess.run(command, cwd=BASE)
    return int(completed.returncode)


def main() -> int:
    print("ShadeTools Creator OS — local verification")
    print("1. Compiling Python files...")
    if not compileall.compile_dir(BASE, quiet=1, rx=None):
        print("Python compilation failed.")
        return 1

    node = shutil.which("node")
    if node:
        print("2. Checking interface JavaScript...")
        if run([node, "--check", str(BASE / "ui" / "app.js")]) != 0:
            return 1
    else:
        print("2. Node.js is not installed; JavaScript syntax check skipped on this PC.")

    print("3. Running backend and interface tests...")
    if run([sys.executable, "-m", "pytest", "-q", "tests"]) != 0:
        return 1

    print("\nAll local checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
