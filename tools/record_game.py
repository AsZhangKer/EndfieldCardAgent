# -*- coding: utf-8 -*-
"""每 0.2s 无损抓取 Endfield 无边框客户区（1600×900）存 PNG，供事后回看操作过程。

用法：
    python tools/record_game.py                    # 默认 0.2s 间隔、最多 300s / 1500 帧
    python tools/record_game.py --out recordings/my_round --duration 60

输出（默认 recordings/round_<时间>/）：
    meta.json       窗口位置、尺寸、间隔等
    manifest.jsonl  每帧一行：序号、时间戳、文件、相对开始毫秒、是否前台、文件大小
    frame_00000.png ...  无损 PNG（色彩与客户区原始像素一致）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from mcp_server import winio  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", type=float, default=0.2, help="抓帧间隔秒（默认 0.2）")
    ap.add_argument("--duration", type=float, default=300.0, help="最长录制秒数（默认 300）")
    ap.add_argument("--max-frames", type=int, default=0, help="最多帧数（0=按 duration 算）")
    ap.add_argument("--out", default="", help="输出目录（默认 recordings/round_<时间>）")
    ap.add_argument("--compression", type=int, default=1, help="PNG 压缩级别 0-9（越低越快越大）")
    args = ap.parse_args()

    interval = max(0.05, args.interval)
    max_frames = args.max_frames or int(args.duration / interval) + 1

    stamp = time.strftime("%Y%m%d_%H%M%S")
    out = args.out or os.path.join(ROOT, "recordings", f"round_{stamp}")
    out = os.path.abspath(out)
    os.makedirs(out, exist_ok=True)

    meta = {
        "started": time.strftime("%Y-%m-%d %H:%M:%S"),
        "interval_s": interval,
        "duration_limit_s": args.duration,
        "max_frames": max_frames,
        "png_compression": args.compression,
        "out_dir": out,
    }
    try:
        meta["window"] = winio.info()
    except Exception as e:
        meta["window_error"] = str(e)
    with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    mf = open(os.path.join(out, "manifest.jsonl"), "w", encoding="utf-8")
    start = time.perf_counter()
    next_t = start
    saved = 0
    errors = 0
    lo, hi = start, start

    def log(obj):
        mf.write(json.dumps(obj, ensure_ascii=False) + "\n")
        mf.flush()

    print(f"[record] out={out} interval={interval}s max_frames={max_frames}", flush=True)
    for i in range(max_frames):
        tick = time.perf_counter()
        lo = min(lo, tick)
        hi = max(hi, tick)
        try:
            frame = winio.capture()
            ok, buf = cv2.imencode(".png", frame.frame,
                                   [cv2.IMWRITE_PNG_COMPRESSION, int(args.compression)])
            if not ok:
                raise RuntimeError("png encode failed")
            name = f"frame_{i:05d}.png"
            with open(os.path.join(out, name), "wb") as fp:
                fp.write(buf.tobytes())
            saved += 1
            log({
                "i": i,
                "t": round(time.time(), 3),
                "ms": int((time.perf_counter() - start) * 1000),
                "file": name,
                "bytes": int(buf.size),
                "foreground": frame.is_foreground,
                "origin": [frame.left, frame.top],
                "size": [frame.width, frame.height],
            })
        except Exception as e:
            errors += 1
            log({"i": i, "t": round(time.time(), 3), "error": f"{type(e).__name__}: {e}"})
        if i % 25 == 0 and i:
            span = (time.perf_counter() - lo) / min(i, 25) if i else 0
            print(f"[record] frame {i} saved={saved} errors={errors}", flush=True)
        # 节拍：保持 0.2s 一帧，落后则尽快追（不累积漂移过大）
        next_t = start + (i + 1) * interval
        delay = next_t - time.perf_counter()
        if delay > 0:
            time.sleep(delay)
        # 若落后超过 2 个周期，重新对齐到当前时间
        if time.perf_counter() - next_t > interval * 2:
            start = time.perf_counter() - (i + 1) * interval

    total = time.perf_counter() - start
    meta.update({
        "ended": time.strftime("%Y-%m-%d %H:%M:%S"),
        "saved_frames": saved,
        "errors": errors,
        "elapsed_s": round(total, 2),
        "avg_interval_s": round(total / max(1, saved), 3),
    })
    with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    mf.close()
    print(f"[record] done saved={saved} errors={errors} elapsed={total:.1f}s out={out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
