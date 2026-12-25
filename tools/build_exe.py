# -*- coding: utf-8 -*-
"""用 PyInstaller 打免 Python 的 Windows 目录版发行包。

用法：
    python tools/build_exe.py

输出：
    dist/exe/EndfieldCardAgent/EndfieldCardAgent.exe
"""
from __future__ import annotations

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main() -> int:
    sep = os.pathsep
    icon = os.path.join(ROOT, "assets", "icon.ico")
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onedir", "--windowed",
        "--name", "EndfieldCardAgent",
        "--icon", icon,
        "--add-data", f"{os.path.join(ROOT, 'templates')}{sep}templates",
        "--add-data", f"{os.path.join(ROOT, 'assets')}{sep}assets",
        "--add-data", f"{os.path.join(ROOT, 'mcp_server', 'ocr_worker.ps1')}{sep}mcp_server",
        "--hidden-import", "tools.auto_play",
        "--hidden-import", "mcp_server.actions",
        "--hidden-import", "mcp_server.vision",
        "--hidden-import", "mcp_server.nav",
        "--hidden-import", "mcp_server.ocr",
        "--hidden-import", "mcp_server.rules",
        "--hidden-import", "mcp_server.winio",
        "--hidden-import", "mcp_server.paths",
        "--hidden-import", "mcp_server.eventlog",
        "--hidden-import", "core.templates",
        "--exclude-module", "matplotlib",
        "--exclude-module", "scipy",
        "--exclude-module", "pandas",
        "--exclude-module", "IPython",
        "--exclude-module", "pytest",
        "--paths", ROOT,
        "--distpath", os.path.join(ROOT, "dist", "exe"),
        "--workpath", os.path.join(ROOT, "build", "pyinstaller"),
        "--specpath", os.path.join(ROOT, "build", "pyinstaller"),
        os.path.join(ROOT, "app_entry.py"),
    ]
    print("Running:", " ".join(cmd), flush=True)
    return subprocess.call(cmd, cwd=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
