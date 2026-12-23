# -*- coding: utf-8 -*-
"""调试事件日志：MCP 服务把「识别/决策/点击」事件追加到 logs/events.jsonl，
调试窗口实时 tail 显示。文件超过 2MB 自动轮转为 events.jsonl.1。"""
from __future__ import annotations

import json
import os
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_DIR = os.path.join(ROOT, "logs")
LOG_FILE = os.path.join(LOG_DIR, "events.jsonl")


def emit(kind: str, msg: str, **data) -> None:
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        try:
            if os.path.getsize(LOG_FILE) > 2 * 1024 * 1024:
                bak = LOG_FILE + ".1"
                if os.path.exists(bak):
                    os.remove(bak)
                os.replace(LOG_FILE, bak)
        except OSError:
            pass
        rec = {"t": time.strftime("%H:%M:%S"), "ts": round(time.time(), 2),
               "kind": kind, "msg": msg}
        if data:
            rec["data"] = data
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass
