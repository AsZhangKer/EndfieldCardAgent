# -*- coding: utf-8 -*-
"""多轮回归：自动进牌桌 → 自动夺权 → 自动离场，重复 N 轮并打印汇总。"""
from __future__ import annotations

import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from mcp_server import nav, vision, winio  # noqa: E402


def main() -> int:
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    results = []
    for k in range(1, rounds + 1):
        t0 = time.time()
        print(f"\n===== 第 {k} 轮 =====", flush=True)
        r_in = nav.enter_game(mode="train", timeout_s=40)
        print(f"[第{k}轮] 进入: ok={r_in.get('ok')} phase={r_in.get('phase')} "
              f"elapsed={r_in.get('elapsed')} actions={r_in.get('actions')}", flush=True)
        r_cl = {}
        r_out = {}
        if r_in.get("ok"):
            r_cl = nav.auto_claim(dry_run=False, timeout_s=32)
            fin = r_cl.get("final") or {}
            print(f"[第{k}轮] 夺权: ok={r_cl.get('ok')} result={r_cl.get('result')} "
                  f"start={r_cl.get('start_seat')} action={fin.get('action')} "
                  f"reason={fin.get('reason')} elapsed={r_cl.get('elapsed')}", flush=True)
            print(f"[第{k}轮] 日志: {r_cl.get('log')}", flush=True)
            time.sleep(0.25)
            r_out = nav.leave_game(timeout_s=25)
            print(f"[第{k}轮] 离场: ok={r_out.get('ok')} actions={r_out.get('actions')} "
                  f"elapsed={r_out.get('elapsed')} phrase={r_out.get('phrase')}", flush=True)
        try:
            f = winio.capture(require_foreground=False)
            st = vision.analyze_fast(f.frame)
            phase_after = st["phase"]
            v_after = round(st["features"]["v_mean"], 1)
        except Exception as e:
            phase_after, v_after = "err", str(e)
        print(f"[第{k}轮] 结束画面: phase={phase_after} V={v_after} 总耗时={round(time.time()-t0,1)}s",
              flush=True)
        results.append({
            "round": k,
            "enter": {"ok": r_in.get("ok"), "phase": r_in.get("phase"), "elapsed": r_in.get("elapsed")},
            "claim": {"ok": r_cl.get("ok"), "result": r_cl.get("result"),
                      "start_seat": r_cl.get("start_seat"),
                      "action": (r_cl.get("final") or {}).get("action"),
                      "reason": (r_cl.get("final") or {}).get("reason"),
                      "log": r_cl.get("log")},
            "leave": {"ok": r_out.get("ok"), "actions": r_out.get("actions")},
            "after_phase": phase_after,
        })
        if not (r_in.get("ok") and r_cl.get("ok") and r_out.get("ok")):
            print(f"[第{k}轮] 出现失败，停止后续轮次", flush=True)
            break
        time.sleep(0.6)
    print("\n===== 汇总 =====", flush=True)
    for r in results:
        print(json.dumps(r, ensure_ascii=False), flush=True)
    out = os.path.join(ROOT, "logs", "test_rounds_result.json")
    with open(out, "w", encoding="utf-8") as fp:
        json.dump(results, fp, ensure_ascii=False, indent=2)
    print("saved:", out, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
