# -*- coding: utf-8 -*-
"""《环带斗牌》AI 助手 MCP 服务入口（像素监视快速版）。

工具：
  status()                          窗口 / 输入助手 / 服务状态
  state(debug=False)                快速单帧识别：阶段、手牌、身份、按钮、可行动提示
  enter_game(mode="train"|"pvp")    从活动页/大厅/结算/匹配界面自动点进牌桌
  auto_claim(dry_run=False)         实时监视牌桌：发牌结束即算夺权，轮到自己立刻点【夺权/放弃】
  claim(choice)                     手动点夺权按钮（warlord / pass），一般用 auto_claim
  ocr(region, scale)                当前帧 OCR（菜单导航排障用）
  tap_text(text, nth)               OCR 找文字并点击
  click(x, y)                       按截图内坐标点击
  shot(name)                        保存当前帧 PNG（排障）
  reset()                           清空状态
"""
from __future__ import annotations

import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from mcp.server.mcpserver import MCPServer  # noqa: E402

from . import actions, eventlog, nav, rules, vision, winio  # noqa: E402
from .ocr import get_bridge  # noqa: E402

SHOT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shots")
os.makedirs(SHOT_DIR, exist_ok=True)


def _j(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


server = MCPServer(
    name="hddp-ai",
    instructions=(
        "《环带斗牌》AI 打牌助手（1600×900 像素监视版）：服务内部直接抓 Endfield 客户区，"
        "用固定区域像素统计判阶段/按钮/手牌模板识别，不截图给模型。"
        "常规流程：enter_game(mode) 进牌桌 → auto_claim() 完成夺权 → 后续用 state 查看局面。"
    ),
)


@server.tool(description="窗口位置、前台状态、提权输入助手是否可用。")
def status() -> str:
    return _j(winio.info())


@server.tool(description="快速单帧识别：返回阶段(phase)、是否轮到我(my_turn)、手牌(hand)、身份(roles)、夺权状态与建议。debug=true 保存标注图。")
def state(debug: bool = False) -> str:
    try:
        t0 = time.perf_counter()
        f = winio.capture(require_foreground=False)
        st = vision.analyze_fast(f.frame)
        ranks = [r for r in st.get("hand_ranks", []) if r is not None]
        # 夺权阶段给出即时建议
        hl = st.get("start_highlight")
        if st["phase"] in ("claim", "claim_wait", "claim_explain") and len(ranks) >= 15:
            cl = st["claim"]
            st["claim_advice"] = vision.claim_decision(ranks, hl, cl["pill_left"], cl["pill_right"])
        out = {
            "ok": True,
            "phase": st["phase"],
            "my_turn": st["my_turn"],
            "can_play": st["can_play"],
            "n_hand": st["n_hand"],
            "hand": st["hand"],
            "roles": st["roles"],
            "claim": st["claim"],
            "start_highlight": st["start_highlight"],
            "slots": [{"i": i, "x1": s["x1"], "x2": s["x2"], "top": s["top"],
                       "sel": s["selected"], "rank": st["hand"][i] if i < len(st["hand"]) else "?"}
                      for i, s in enumerate(st["slots"])],
            "features": st["features"],
            "ms": int((time.perf_counter() - t0) * 1000),
        }
        if "claim_advice" in st:
            out["claim_advice"] = st["claim_advice"]
        if st["phase"] == "playing":
            out["zones"] = st.get("zones")
            out["current"] = st.get("current")
            if st["my_turn"] and ranks and st.get("n_hand", 0) > 0:
                cur = st.get("current")
                combo = None
                terr = None
                if cur is not None:
                    if all(r is not None for r in cur["cards"]):
                        combo = rules.classify(cur["cards"])
                        if combo is None:
                            terr = f"上家出牌不是合法牌型/识别错误: {cur['labels']}"
                    else:
                        terr = f"上家出牌有未识别牌: {cur['labels']}"
                roles = st.get("roles") or {}
                me = roles.get("me")
                partner = None
                if me == "pioneer":
                    if roles.get("left") == "pioneer":
                        partner = "left"
                    elif roles.get("right") == "pioneer":
                        partner = "right"
                ctx = {
                    "role": me, "partner": partner,
                    "last_by": cur["by"] if cur else None,
                    "counts": {},
                    "jokers_played": {"sj": True, "bj": True},  # 暂未做本局王追踪
                }
                if terr is None:
                    out["advice"] = rules.advise(ranks, combo, ctx).as_dict()
                else:
                    out["target_error"] = terr
        if debug:
            os.makedirs(SHOT_DIR, exist_ok=True)
            p = os.path.join(SHOT_DIR, "state_debug.png")
            import cv2
            cv2.imencode(".png", f.frame)[1].tofile(p)
            out["debug_shot"] = p
        return _j(out)
    except Exception as e:
        return _j({"ok": False, "error": f"{type(e).__name__}: {e}"})


@server.tool(description="自动进入牌桌：mode=\"train\" 训练模式(人机)，\"pvp\" 玩家匹配。从活动中心/活动页/大厅/快速匹配/结算页任意界面一路点进去，返回执行过的点击。")
def enter_game(mode: str = "train", timeout_s: float = 60.0) -> str:
    try:
        r = nav.enter_game(mode=mode, timeout_s=float(timeout_s))
        return _j(r)
    except Exception as e:
        return _j({"ok": False, "error": f"{type(e).__name__}: {e}"})


@server.tool(description="自动夺权：实时监视牌桌，发牌结束第一刻算牌决定；轮到自己出现「放弃/夺权」按钮时立刻点击。考虑起始夺权顺序（非起始且前面有人亮标→放弃）和全员放弃重发牌。dry_run=true 只给决策不点击。")
def auto_claim(dry_run: bool = False, timeout_s: float = 35.0) -> str:
    try:
        r = nav.auto_claim(dry_run=bool(dry_run), timeout_s=float(timeout_s))
        return _j(r)
    except Exception as e:
        return _j({"ok": False, "error": f"{type(e).__name__}: {e}"})


@server.tool(description="出牌：cards 为牌面列表（如 [\"Q\",\"Q\"] 或 [\"3\",\"4\",\"5\",\"6\",\"7\"]）。后端自动选牌→校验上移→点【出牌】→回读验证。AI 根据 state 的 advice 决定牌张后调用。")
def play(cards: list[str]) -> str:
    try:
        return _j(actions.play_cards(cards))
    except Exception as e:
        return _j({"ok": False, "error": f"{type(e).__name__}: {e}"})


@server.tool(description="不出/放弃：轮到我但我选择过牌时调用（无牌可出时也点这个）。自动点左下按钮并验证。")
def pass_turn() -> str:
    try:
        return _j(actions.pass_turn())
    except Exception as e:
        return _j({"ok": False, "error": f"{type(e).__name__}: {e}"})


@server.tool(description="自动离场：点左上角「离场」并处理确认弹窗，返回活动页/大厅后返回 ok。")
def leave_game(timeout_s: float = 25.0) -> str:
    try:
        return _j(nav.leave_game(timeout_s=float(timeout_s)))
    except Exception as e:
        return _j({"ok": False, "error": f"{type(e).__name__}: {e}"})


@server.tool(description="手动夺权点击：choice=\"warlord\" 点右下绿色夺权，\"pass\" 点左下放弃（需当前画面已出现对应按钮）。")
def claim(choice: str) -> str:
    try:
        f = winio.capture(require_foreground=False)
        c = str(choice).lower()
        if c not in ("warlord", "pass"):
            return _j({"ok": False, "error": "choice 只能是 warlord 或 pass"})
        x, y = nav.CLAIM_BTN if c == "warlord" else nav.PASS_BTN
        r = winio.click_frame(f, x, y)
        eventlog.emit("click", f"手动夺权点击 {'夺权' if c=='warlord' else '放弃'}", at=[x, y])
        return _j({"ok": True, "choice": c, "clicked": [x, y], "via": r.get("via")})
    except Exception as e:
        return _j({"ok": False, "error": f"{type(e).__name__}: {e}"})


@server.tool(description="对当前画面（或区域 x1,y1,x2,y2）做 OCR，返回文本行与截图内坐标。")
def ocr(region: str = "", scale: float = 1.0) -> str:
    try:
        f = winio.capture(require_foreground=False)
        img = f.frame
        ox = oy = 0
        if region:
            x1, y1, x2, y2 = (int(float(v)) for v in region.replace("，", ",").split(","))
            img = img[y1:y2, x1:x2]
            ox, oy = x1, y1
        lines = [ln.as_dict() for ln in get_bridge().ocr(img, scale=scale)]
        for ln in lines:
            for k, add in (("x", ox), ("cx", ox)):
                ln[k] += add
            for k, add in (("y", oy), ("cy", oy)):
                ln[k] += add
        return _j({"ok": True, "frame_size": [f.width, f.height], "lines": lines})
    except Exception as e:
        return _j({"ok": False, "error": f"{type(e).__name__}: {e}"})


@server.tool(description="OCR 找包含 text 的文字并点击中心（菜单导航/应急用）。")
def tap_text(text: str, nth: int = 0) -> str:
    try:
        f = winio.capture(require_foreground=True)
        lines = get_bridge().ocr(f.frame, scale=1.0)
        key = text.replace(" ", "").lower()
        hits = [ln for ln in lines if key in ln.text.replace(" ", "").lower()]
        if not hits:
            return _j({"ok": False, "error": f"没找到：{text}", "texts": [ln.text for ln in lines][:25]})
        pick = hits[min(max(0, int(nth)), len(hits) - 1)]
        r = winio.click_frame(f, pick.cx, pick.cy)
        eventlog.emit("click", f"tap_text {text} -> {pick.text.strip()} ({pick.cx},{pick.cy})")
        return _j({"ok": True, "clicked_text": pick.text.strip(), "at": [pick.cx, pick.cy], "via": r.get("via")})
    except Exception as e:
        return _j({"ok": False, "error": f"{type(e).__name__}: {e}"})


@server.tool(description="按截图内坐标点击。")
def click(x: int, y: int, button: str = "left") -> str:
    try:
        f = winio.capture(require_foreground=False)
        r = winio.click_frame(f, x, y, button=button)
        eventlog.emit("click", f"click ({x},{y})")
        return _j({"ok": True, "clicked": [x, y], "via": r.get("via")})
    except Exception as e:
        return _j({"ok": False, "error": f"{type(e).__name__}: {e}"})


@server.tool(description="保存当前画面 PNG（排查用，平时不用调）。")
def shot(name: str = "shot") -> str:
    try:
        import cv2
        f = winio.capture(require_foreground=False)
        os.makedirs(SHOT_DIR, exist_ok=True)
        p = os.path.join(SHOT_DIR, f"{name}.png")
        cv2.imencode(".png", f.frame)[1].tofile(p)
        return _j({"ok": True, "path": p, "size": [f.width, f.height]})
    except Exception as e:
        return _j({"ok": False, "error": f"{type(e).__name__}: {e}"})


@server.tool(description="重置内部状态（记牌/决策缓存）。")
def reset() -> str:
    eventlog.emit("info", "reset")
    return _j({"ok": True})


if __name__ == "__main__":
    server.run(transport="stdio")
