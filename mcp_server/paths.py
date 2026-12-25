# -*- coding: utf-8 -*-
"""运行路径解析：源码运行时是项目根目录，PyInstaller 打包后是 exe 所在目录。

- app_dir(): 可写目录（配置 llm.local.json、ui_settings.json、logs/ 都放这里）
- resource_dir(): 只读内置资源目录（打包后是临时解包目录 sys._MEIPASS）
"""
from __future__ import annotations

import os
import sys


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_dir() -> str:
    if is_frozen():
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def resource_dir() -> str:
    if is_frozen():
        return getattr(sys, "_MEIPASS", app_dir())
    return app_dir()


def resource_path(*parts: str) -> str:
    for base in (resource_dir(), app_dir()):
        p = os.path.join(base, *parts)
        if os.path.exists(p):
            return p
    return os.path.join(resource_dir(), *parts)


ROOT = app_dir()
RES_ROOT = resource_dir()
