# -*- coding: utf-8 -*-
"""出牌阶段操作：选牌（上移校验）、出牌、不出/放弃。由后端代 AI 点击。"""
from __future__ import annotations

import time

import numpy as np

from . import eventlog, rules, vision, winio

PLAY_BTN = (1390, 832)     # 右下橄榄色【出牌】
PASS_BTN = (240, 835)      # 左下深灰【不出】/ 橙色【放弃】
FAST_HOLD_MS = 16          # 选牌/出牌按下时长（短按足够触发 UI，减少等待）
FAST_MOVE_DELAY_MS = 8     # 鼠标移到目标后的稳定时间
FAST_GAP_S = 0.02          # 连续选两张牌之间的间隔


def _card_top(frame, slot: dict):
    """在槽位可见带找卡顶白行（动态，适配不同张数/抬升幅度）。"""
    h, w = frame.shape[:2]
    sx, sy = w / 1600.0, h / 900.0
    xa = slot["x1"] + int(4 * sx)
    xb = min(slot["x2"], slot["x1"] + int(24 * sx))
    if xb <= xa:
        return None
    top0 = int(slot.get("top") or 571)
    y0 = max(0, int(top0 * sy) - int(32 * sy))
    y1 = int(top0 * sy) + int(8 * sy)
    roi = frame[y0:y1, xa:xb]
    if roi.size == 0:
        return None
    frac = (roi.min(axis=2) > 205).mean(axis=1)
    hit = np.where(frac >= 0.45)[0]
    return int(y0 + hit[0]) if len(hit) else None


def _lifted(frame, slot: dict) -> bool:
    """选中校验：卡顶比原始槽位上移 >=5px；旧固定白带判据做兜底。"""
    h, w = frame.shape[:2]
    sx, sy = w / 1600.0, h / 900.0
    top0 = slot.get("top") or 0
    if top0:
        t = _card_top(frame, slot)
        if t is not None and t <= top0 * sy - 5:
            return True
    xa = slot["x1"] + int(3 * sx)
    xb = min(slot["x2"], slot["x1"] + int(20 * sx))
    if xb <= xa:
        return False
    roi = frame[int(555 * sy):int(568 * sy), xa:xb]
    if roi.size == 0:
        return False
    return float((roi.min(axis=2) > 205).mean()) > 0.5


def _click_card(frame, slot: dict, y: int = 660) -> dict:
    cx = (slot["x1"] + slot["x2"]) // 2
    return winio.click_frame(frame, cx, y, hold_ms=FAST_HOLD_MS,
                             move_delay_ms=FAST_MOVE_DELAY_MS)


def _lifted_runs(frame) -> list[tuple[int, int]]:
    """直接扫描手牌上方抬升白带（y≈552..569），返回每张选中牌的 x 区间。
    不依赖槽位分组，避免槽位合并/宽块导致清选点错。"""
    h, w = frame.shape[:2]
    sx, sy = w / 1600.0, h / 900.0
    x0, x1 = int(250 * sx), int(1400 * sx)
    band = frame[int(552 * sy):int(569 * sy), x0:x1]
    if band.size == 0:
        return []
    col = (band.min(axis=2) > 205).mean(axis=0) > 0.5
    runs = []
    st = None
    for x in range(len(col)):
        if col[x] and st is None:
            st = x
        elif not col[x] and st is not None:
            runs.append([x0 + st, x0 + x - 1])
            st = None
    if st is not None:
        runs.append([x0 + st, x0 + len(col) - 1])
    minw = max(10, int(14 * sx))
    merged = []
    for a, b in runs:
        if b - a + 1 < minw:
            continue
        if merged and a - merged[-1][1] <= max(3, int(5 * sx)):
            merged[-1][1] = b
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged]


def _any_lifted(frame) -> bool:
    return bool(_lifted_runs(frame))


def _clear_selection(max_rounds: int = 3) -> bool:
    """若当前有选中的牌，按抬升白带逐张点回去取消。返回是否已清空。"""
    for rnd in range(max_rounds):
        f = winio.capture(require_foreground=False)
        runs = _lifted_runs(f.frame)
        if not runs:
            return True
        for a, b in runs:
            cx = (a + b) // 2
            winio.click_frame(f, cx, 660 if rnd % 2 == 0 else 672,
                              hold_ms=FAST_HOLD_MS, move_delay_ms=FAST_MOVE_DELAY_MS)
            time.sleep(FAST_GAP_S)
        deadline = time.monotonic() + 0.28
        while time.monotonic() < deadline:
            time.sleep(0.035)
            f = winio.capture(require_foreground=False)
            if not _lifted_runs(f.frame):
                return True
    f = winio.capture(require_foreground=False)
    return not _lifted_runs(f.frame)


def play_cards(cards, verify: bool = True, cached_state: dict | None = None,
               cached_frame=None) -> dict:
    """按牌面列表选牌并出牌。cards: ["Q","Q"] 等。

    cached_state/cached_frame 可传入模型决策前刚抓到的画面状态，省去出牌前再一次分析。
    """
    t0 = time.time()
    try:
        need = [rules.parse_rank(c) for c in cards]
    except Exception as e:
        return {"ok": False, "error": f"牌面无法解析：{e}"}
    if not need:
        return {"ok": False, "error": "cards 为空"}
    combo = rules.classify(need)
    if combo is None:
        return {"ok": False, "error": f"不是合法牌型：{cards}"}

    use_cache = bool(
        cached_state and cached_frame is not None
        and cached_state.get("phase") == "playing" and cached_state.get("my_turn")
        and cached_state.get("slots")
        and len(cached_state.get("hand_ranks") or []) == len(cached_state.get("slots") or [])
    )
    if use_cache:
        f, st = cached_frame, cached_state
        slots = st["slots"]
        ranks = st["hand_ranks"]
    else:
        f = winio.capture(require_foreground=False)
        st = vision.analyze_fast(f.frame)
        if st["phase"] != "playing" or not st["my_turn"]:
            return {"ok": False, "error": f"未轮到我出牌（phase={st['phase']} my_turn={st['my_turn']}）"}
        slots = st["slots"]
        ranks = st["hand_ranks"]
        if not slots:
            return {"ok": False, "error": "手牌槽位识别为空"}
    # 先清掉已有选中（按抬升白带，不依赖槽位分组）
    if _any_lifted(f.frame):
        if not _clear_selection():
            return {"ok": False, "error": "清理已有选中失败"}
        f = winio.capture(require_foreground=False)
        st = vision.analyze_fast(f.frame)
        slots = st["slots"]
        ranks = st["hand_ranks"]
        if st["phase"] != "playing" or not st["my_turn"]:
            return {"ok": False, "error": "清选后已不是我的回合"}
    # 按点数匹配槽位
    avail: dict[int, list[int]] = {}
    for i, r in enumerate(ranks):
        if r is not None:
            avail.setdefault(int(r), []).append(i)
    wanted: list[int] = []
    for r in sorted(need, reverse=True):
        pool = avail.get(r) or []
        if not pool:
            return {"ok": False, "error": f"手里没有足够的 {rules.LABEL[r]}",
                    "hand": st["hand"]}
        wanted.append(pool.pop(0))
    wanted = sorted(set(wanted))

    # 逐张快速点击（牌间 20ms，不再等待外部助手）
    for idx, i in enumerate(wanted):
        _click_card(f, slots[i])
        if idx + 1 < len(wanted):
            time.sleep(FAST_GAP_S)
    # 抬升动画：高频轮询，全部抬起立刻点出牌
    f2 = winio.capture(require_foreground=False)
    missing = [i for i in wanted if not _lifted(f2.frame, slots[i])]
    deadline = time.monotonic() + 0.60
    while missing and time.monotonic() < deadline:
        time.sleep(0.035)
        f2 = winio.capture(require_foreground=False)
        missing = [i for i in wanted if not _lifted(f2.frame, slots[i])]
    if missing:
        # 用当前槽位快速补点缺的牌
        slots2 = vision.hand_slots(f2.frame)
        for i in missing:
            if i < len(slots2):
                _click_card(f2, slots2[i], y=660)
                time.sleep(FAST_GAP_S)
        deadline = time.monotonic() + 0.35
        time.sleep(0.03)
        f2 = winio.capture(require_foreground=False)
        missing = [i for i in wanted if not _lifted(f2.frame, slots[i])]
        while missing and time.monotonic() < deadline:
            time.sleep(0.035)
            f2 = winio.capture(require_foreground=False)
            missing = [i for i in wanted if not _lifted(f2.frame, slots[i])]
        if missing:
            try:
                import cv2
                dbg = f2.frame.copy()
                for idx, sl in enumerate(slots):
                    col = (0, 0, 255) if idx in missing else (0, 255, 0)
                    cv2.rectangle(dbg, (sl["x1"], 545), (sl["x2"], 745), col, 2)
                cv2.imencode(".png", dbg)[1].tofile(
                    time.strftime("mcp_server/shots/select_fail_%H%M%S.png"))
            except Exception:
                pass
            _clear_selection()
            return {"ok": False, "error": f"选牌未生效（缺 {missing}），已清选",
                    "wanted": wanted, "hand": st["hand"]}
    # 点出牌
    want_drop = len(need)

    def _played_ok(stn: dict) -> bool:
        # 不能只看 my_turn=False（可能是我们超时被自动过牌）；必须看到手牌实际减少
        return (stn["phase"] != "playing") or (stn["n_hand"] <= st["n_hand"] - want_drop)

    r = winio.click_frame(f2, *PLAY_BTN, hold_ms=24, move_delay_ms=10)
    deadline = time.monotonic() + 0.42
    first = True
    while True:
        time.sleep(0.055 if first else 0.035)
        first = False
        f3 = winio.capture(require_foreground=False)
        st3 = vision.analyze_fast(f3.frame)
        ok = _played_ok(st3)
        if ok or time.monotonic() >= deadline:
            break
    if not ok and st3["phase"] == "playing" and st3["my_turn"]:
        time.sleep(0.04)
        r = winio.click_frame(f3, *PLAY_BTN, hold_ms=24, move_delay_ms=10)
        deadline = time.monotonic() + 0.38
        while True:
            time.sleep(0.04)
            f3 = winio.capture(require_foreground=False)
            st3 = vision.analyze_fast(f3.frame)
            ok = _played_ok(st3)
            if ok or time.monotonic() >= deadline:
                break
    res = {
        "ok": bool(ok),
        "played": [rules.LABEL[r_] for r_ in need],
        "kind": combo.kind.value,
        "slots": wanted,
        "via": r.get("via"),
        "after": {"phase": st3["phase"], "my_turn": st3["my_turn"],
                  "n_hand": st3["n_hand"], "hand": st3["hand"],
                  "zones": st3.get("zones")},
        "ms": int((time.time() - t0) * 1000),
    }
    if not ok:
        res["error"] = "点击出牌后状态未变化（可能牌型不合法或按钮未点中）"
        _clear_selection()
    eventlog.emit("action", f"出牌 {' '.join(res['played'])} → {'成功' if ok else '失败'}",
                  ok=bool(ok), ms=res["ms"])
    return res


def pass_turn() -> dict:
    """点左下「不出 / 放弃」。"""
    t0 = time.time()
    f = winio.capture(require_foreground=False)
    st = vision.analyze_fast(f.frame)
    if st["phase"] != "playing" or not st["my_turn"]:
        return {"ok": False, "error": f"未轮到我（phase={st['phase']} my_turn={st['my_turn']}）"}
    r = winio.click_frame(f, *PASS_BTN, hold_ms=24, move_delay_ms=10)
    deadline = time.monotonic() + 0.36
    st2 = st
    while True:
        time.sleep(0.035)
        f2 = winio.capture(require_foreground=False)
        st2 = vision.analyze_fast(f2.frame)
        ok = (st2["phase"] != "playing") or (not st2["my_turn"])
        if ok or time.monotonic() >= deadline:
            break
    eventlog.emit("action", f"不出/放弃 → {'成功' if ok else '失败'}", ok=bool(ok))
    return {"ok": bool(ok), "via": r.get("via"),
            "after": {"phase": st2["phase"], "my_turn": st2["my_turn"],
                      "n_hand": st2["n_hand"], "zones": st2.get("zones")},
            "ms": int((time.time() - t0) * 1000)}
