# -*- coding: utf-8 -*-
"""统一入口：双击时打开 AI 控制台；也供控制台用同一 exe 拉起自动对局子进程。

源码运行：
    python app_entry.py
    python app_entry.py --auto-play 3 260 pvp
    python app_entry.py --leave-game 12
    python app_entry.py --selfcheck
"""
from __future__ import annotations

import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _selfcheck() -> int:
    from mcp_server import paths, winio
    out = {
        "frozen": paths.is_frozen(),
        "app_dir": paths.app_dir(),
        "resource_dir": paths.resource_dir(),
        "admin": winio.is_admin(),
        "python": sys.version.split()[0],
        "llm_conf_file": os.path.join(paths.ROOT, "llm.local.json"),
        "ui_conf_file": os.path.join(paths.ROOT, "ui_settings.json"),
        "stats_file": os.path.join(paths.ROOT, "logs", "auto_play_stats.jsonl"),
    }
    try:
        from mcp_server import vision
        out["template_dir"] = vision.TEMPLATE_DIR
        out["template_dir_exists"] = os.path.isdir(vision.TEMPLATE_DIR)
        vision.get_tpl()
        out["templates_ok"] = True
    except Exception as e:
        out["templates_ok"] = False
        out["templates_error"] = f"{type(e).__name__}: {e}"
    try:
        from mcp_server import ocr
        out["ocr_worker"] = ocr.WORKER_PS1
        out["ocr_worker_exists"] = os.path.isfile(ocr.WORKER_PS1)
        br = ocr.get_bridge()
        br._ensure()
        out["ocr_ok"] = True
        br.stop()
    except Exception as e:
        out["ocr_ok"] = False
        out["ocr_error"] = f"{type(e).__name__}: {e}"
    text = json.dumps(out, ensure_ascii=False, indent=2)
    try:
        log_dir = os.path.join(paths.app_dir(), "logs")
        os.makedirs(log_dir, exist_ok=True)
        with open(os.path.join(log_dir, "selfcheck.json"), "w", encoding="utf-8") as fp:
            fp.write(text)
    except Exception:
        pass
    try:
        print(text, flush=True)
    except Exception:
        pass
    return 0 if out.get("templates_ok") and out.get("ocr_ok") else 1


def main() -> int:
    argv = list(sys.argv[1:])
    if "--auto-play" in argv:
        i = argv.index("--auto-play")
        sys.argv = [sys.argv[0]] + argv[i + 1:]
        from tools import auto_play
        return auto_play.main()
    if "--leave-game" in argv:
        i = argv.index("--leave-game")
        timeout = float(argv[i + 1]) if i + 1 < len(argv) else 12.0
        time.sleep(0.3)
        from mcp_server import nav
        r = nav.leave_game(timeout_s=timeout)
        print(json.dumps(r, ensure_ascii=False), flush=True)
        return 0 if r.get("ok") else 1
    if "--selfcheck" in argv:
        return _selfcheck()
    if "--selftest" in argv:
        from tools import ai_console
        return ai_console.main()
    from tools import ai_console
    return ai_console.main()


if __name__ == "__main__":
    raise SystemExit(main())
