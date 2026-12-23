# -*- coding: utf-8 -*-
"""日志与持久化路径工具（参考 bqyw/applog.py 与 paths.py）。"""
from __future__ import annotations

import datetime
import json
import logging
import os
import sys

APP_NAME = "环带斗牌记牌器"
KEEP_LOGS = 5


def app_root() -> str:
    """返回项目根目录（打包 exe 时返回 exe 所在目录）。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def resource_root() -> str:
    """返回只读资源目录（PyInstaller 解包目录 _MEIPASS 或源码根目录）。"""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return meipass
    return app_root()


def templates_dir() -> str:
    """优先使用 exe 旁边可用户补充的 templates/，缺失时退回内置资源目录。"""
    ext = os.path.join(app_root(), "templates")
    if os.path.isdir(ext):
        return ext
    return os.path.join(resource_root(), "templates")


def config_path() -> str:
    return os.path.join(app_root(), "config.json")


def samples_dir() -> str:
    return os.path.join(app_root(), "samples")


def load_config(defaults: dict) -> dict:
    p = config_path()
    out = dict(defaults)
    if os.path.isfile(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                out.update(data)
        except Exception:
            pass
    return out


def save_config(cfg: dict) -> None:
    try:
        with open(config_path(), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def setup_logger() -> logging.Logger:
    logger = logging.getLogger("hddp_counter")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)

    log_dir = os.path.join(app_root(), "logs")
    try:
        os.makedirs(log_dir, exist_ok=True)
        # 测试可写性
        probe = os.path.join(log_dir, ".write_test")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
    except Exception:
        local = os.environ.get("LOCALAPPDATA") or app_root()
        log_dir = os.path.join(local, APP_NAME, "logs")
        os.makedirs(log_dir, exist_ok=True)

    # 仅保留最近 KEEP_LOGS 份日志
    existing = sorted(
        (os.path.join(log_dir, n) for n in os.listdir(log_dir) if n.endswith(".log")),
        key=os.path.getmtime,
        reverse=True,
    )
    for old in existing[KEEP_LOGS - 1:]:
        try:
            os.remove(old)
        except Exception:
            pass

    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    fh = logging.FileHandler(os.path.join(log_dir, f"counter_{stamp}.log"), encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    logger.addHandler(fh)
    return logger
