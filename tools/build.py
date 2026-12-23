# -*- coding: utf-8 -*-
"""使用 PyInstaller 打包 Windows 单文件可执行文件（不强制提权）。

用法：
    python tools/build.py
"""
from __future__ import annotations

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main() -> int:
    icon_path = os.path.join(ROOT, "assets", "icon.ico")
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name", "hddp-card-counter",
        "--icon", icon_path,
        "--add-data", f"{os.path.join(ROOT, 'templates')}{os.pathsep}templates",
        "--add-data", f"{os.path.join(ROOT, 'assets')}{os.pathsep}assets",
        "--exclude-module", "matplotlib",
        "--exclude-module", "scipy",
        "--exclude-module", "pandas",
        "--exclude-module", "IPython",
        "--exclude-module", "pytest",
        "--distpath", os.path.join(ROOT, "dist"),
        "--workpath", os.path.join(ROOT, "build"),
        os.path.join(ROOT, "gui.py"),
    ]
    print("Running:", " ".join(cmd))
    return subprocess.call(cmd, cwd=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
