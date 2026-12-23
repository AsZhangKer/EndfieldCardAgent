# -*- coding: utf-8 -*-
"""实时调试窗口：置顶小窗展示 AI 助手的识别与操作。

- 每 0.12s 抓取游戏客户区 → 像素监视识别：阶段、手牌张数与点数、是否轮到我、
  可出牌/无牌可出、夺权黄标、身份徽章。
- 同时 tail logs/events.jsonl（MCP 服务写入的操作日志：进入游戏、夺权、点击…）滚动显示。

启动：python tools/debug_window.py   （或双击 启动调试窗口.bat）
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import tkinter as tk
from tkinter import font as tkfont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from mcp_server import vision, winio  # noqa: E402

EVENT_FILE = os.path.join(ROOT, "logs", "events.jsonl")

BG = "#12161d"
FG = "#e8eef7"
DIM = "#7f8c9f"
ACCENT = "#ffd24a"
GREEN = "#4ade80"
RED = "#ff6b6b"
ORANGE = "#ff9f43"
CYAN = "#5ad1e6"


class DebugWindow:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("HDDP AI 调试监视器")
        self.root.configure(bg=BG)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.94)
        sw = self.root.winfo_screenwidth()
        w, h = 264, 920
        self.root.geometry(f"{w}x{h}+{max(0, sw - w - 4)}+{160}")
        self.root.protocol("WM_DELETE_WINDOW", self._close)

        f_title = tkfont.Font(family="Microsoft YaHei UI", size=11, weight="bold")
        f_mono = tkfont.Font(family="Microsoft YaHei UI", size=9)
        f_small = tkfont.Font(family="Microsoft YaHei UI", size=9)

        top = tk.Frame(self.root, bg=BG)
        top.pack(fill="x", padx=10, pady=(8, 2))
        tk.Label(top, text="● 实时监视", fg=GREEN, bg=BG, font=f_title).pack(side="left")
        self.lbl_meta = tk.Label(top, text="窗口: --", fg=DIM, bg=BG, font=f_small)
        self.lbl_meta.pack(side="right")

        self.lbl_phase = tk.Label(self.root, text="阶段: --", fg=ACCENT, bg=BG, font=f_title, anchor="w")
        self.lbl_phase.pack(fill="x", padx=10, pady=(2, 0))

        self.lbl_flags = tk.Label(self.root, text="轮到我: --   可出牌: --   身份: --",
                                  fg=FG, bg=BG, font=f_mono, anchor="w")
        self.lbl_flags.pack(fill="x", padx=10, pady=(1, 0))

        self.lbl_hand = tk.Label(self.root, text="手牌: --", fg=FG, bg=BG, font=f_mono,
                                 anchor="w", justify="left", wraplength=248)
        self.lbl_hand.pack(fill="x", padx=10, pady=(4, 0))

        self.lbl_claim = tk.Label(self.root, text="", fg=CYAN, bg=BG, font=f_mono, anchor="w")
        self.lbl_claim.pack(fill="x", padx=10, pady=(2, 2))

        tk.Label(self.root, text="操作 / 事件日志", fg=DIM, bg=BG, font=f_small, anchor="w").pack(
            fill="x", padx=10)
        box = tk.Frame(self.root, bg=BG)
        box.pack(fill="both", expand=True, padx=10, pady=(2, 8))
        self.txt = tk.Text(box, bg="#0b0f14", fg=FG, font=f_mono, relief="flat",
                           insertbackground=FG, wrap="word", state="disabled", padx=8, pady=6)
        sb = tk.Scrollbar(box, command=self.txt.yview)
        self.txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.txt.pack(side="left", fill="both", expand=True)

        self._lock = threading.Lock()
        self._latest: dict = {}
        self._events: list[tuple[str, str]] = []
        self._stop = False
        self._last_sig = ""
        self._event_off = 0
        try:
            self._event_off = os.path.getsize(EVENT_FILE)
        except OSError:
            self._event_off = 0

        threading.Thread(target=self._watch_loop, daemon=True).start()
        threading.Thread(target=self._tail_events, daemon=True).start()
        self.root.after(120, self._ui_tick)

    def _close(self) -> None:
        self._stop = True
        try:
            self.root.destroy()
        except Exception:
            pass

    # ---------- 后台：抓屏识别 ----------
    def _watch_loop(self) -> None:
        while not self._stop:
            t0 = time.perf_counter()
            info: dict = {"ok": False}
            try:
                f = winio.capture(require_foreground=False)
                st = vision.analyze_fast(f.frame)
                info = {
                    "ok": True,
                    "phase": st["phase"],
                    "n_hand": st["n_hand"],
                    "hand": st["hand"],
                    "my_turn": st["my_turn"],
                    "can_play": st["can_play"],
                    "roles": st["roles"],
                    "claim": st["claim"],
                    "start_highlight": st["start_highlight"],
                    "sel": [i for i, s in enumerate(st["slots"]) if s["selected"]],
                    "ms": int((time.perf_counter() - t0) * 1000),
                    "fg": f.is_foreground,
                    "t": time.strftime("%H:%M:%S"),
                }
            except Exception as e:
                info = {"ok": False, "error": f"{type(e).__name__}: {e}", "t": time.strftime("%H:%M:%S")}
            with self._lock:
                self._latest = info
            time.sleep(0.12)

    # ---------- 后台：tail 服务事件 ----------
    def _tail_events(self) -> None:
        while not self._stop:
            try:
                if os.path.exists(EVENT_FILE):
                    size = os.path.getsize(EVENT_FILE)
                    if size < self._event_off:  # 轮转
                        self._event_off = 0
                    if size > self._event_off:
                        with open(EVENT_FILE, "r", encoding="utf-8", errors="replace") as fp:
                            fp.seek(self._event_off)
                            chunk = fp.read()
                            self._event_off = fp.tell()
                        for line in chunk.splitlines():
                            line = line.strip()
                            if not line:
                                continue
                            try:
                                rec = json.loads(line)
                                msg = rec.get("msg", "")
                                # 过滤菜单/过渡闪烁，避免刷屏
                                if msg.startswith("牌桌状态：") or msg.startswith("界面状态："):
                                    continue
                                prev = getattr(self, "_last_evt", None)
                                nowe = time.time()
                                if prev and prev[0] == msg and nowe - prev[1] < 1.2:
                                    continue
                                self._last_evt = (msg, nowe)
                                with self._lock:
                                    self._events.append((rec.get("t", ""), f"[操作] {msg}"))
                                    self._events = self._events[-80:]
                            except Exception:
                                pass
            except Exception:
                pass
            time.sleep(0.25)

    # ---------- UI 刷新 ----------
    def _ui_tick(self) -> None:
        with self._lock:
            info = dict(self._latest)
            events = list(self._events)
        if not info.get("ok"):
            self.lbl_meta.configure(text=f"抓屏: {info.get('t','')}")
            self.lbl_phase.configure(text="阶段: 等待游戏窗口…", fg=DIM)
            self.lbl_flags.configure(text=f"  {info.get('error','')}", fg=DIM)
            self._redraw_log(events)
            self.root.after(150, self._ui_tick)
            return

        phase = info["phase"]
        phase_cn = {
            "menu": "菜单/非牌桌", "transition": "过场/动画", "start_select": "选起始夺权玩家",
            "dealing": "发牌中", "claim_explain": "夺权说明条", "claim_wait": "等待他人夺权",
            "claim": "夺权阶段(轮到我可选)" if info["my_turn"] else "夺权阶段",
            "playing": "出牌阶段",
        }.get(phase, phase)
        color = ACCENT
        if phase == "playing":
            color = GREEN if info["my_turn"] else DIM
        elif phase == "claim" and info["my_turn"]:
            color = ORANGE
        self.lbl_phase.configure(text=f"阶段: {phase_cn}", fg=color)

        hand = info.get("hand") or []
        extra = ""
        if info.get("sel"):
            extra = f"   [已选 {len(info['sel'])} 张: 位置{info['sel']}]"
        canp = info.get("can_play")
        can_txt = "--" if canp is None else ("能出牌" if canp else "无牌可出(只能放弃)")
        roles = info.get("roles") or {}
        cn_role = {"warlord": "军阀", "pioneer": "拓荒者", None: "?"}
        # 我自己的身份读徽章；若未显示则按左右推断（后续可扩展）
        me_role = cn_role.get(roles.get("me"), "?")
        self.lbl_flags.configure(
            text=f"轮到我: {'是' if info['my_turn'] else '否'}   可出牌: {can_txt}   "
                 f"身份(我): {me_role}   左:{cn_role.get(roles.get('left'),'?')} 右:{cn_role.get(roles.get('right'),'?')}",
            fg=FG)
        if hand:
            self.lbl_hand.configure(text=f"手牌 {info['n_hand']} 张: {' '.join(hand)}{extra}")
        else:
            self.lbl_hand.configure(text="手牌: --")

        cl = info.get("claim") or {}
        bits = []
        if info.get("start_highlight"):
            bits.append(f"起始夺权玩家高亮={info['start_highlight']}")
        if cl.get("pill_left"):
            bits.append("左家已亮【抢夺上位】")
        if cl.get("pill_right"):
            bits.append("右家已亮【夺权】")
        if cl.get("explain"):
            bits.append("夺权说明横幅")
        self.lbl_claim.configure(text="夺权: " + ("；".join(bits) if bits else "无"))

        flag = "前台" if info.get("fg") else "后台"
        self.lbl_meta.configure(text=f"{info.get('t','')} · {flag} · {info.get('ms','?')}ms")

        # 状态变化记日志：手牌识别节流（1.5s 且文本变化才记），轮到状态单独去重，避免刷屏
        import time as _t
        now = _t.time()
        news = []
        if hand and phase in ("playing", "claim", "claim_wait", "claim_explain", "dealing", "start_select"):
            hk = (phase, tuple(hand))
            if hk != getattr(self, "_hand_key", None) and now - getattr(self, "_hand_ts", 0.0) >= 1.5:
                self._hand_key = hk
                self._hand_ts = now
                news.append(f"[识别] {info['n_hand']} 张: {' '.join(hand)}")
        tk = (phase, info["my_turn"])
        if tk != getattr(self, "_turn_key", None):
            self._turn_key = tk
            if phase == "claim" and info["my_turn"]:
                news.append("[状态] 轮到我选择：放弃 / 夺权")
            elif phase == "playing" and info["my_turn"]:
                news.append(f"[状态] 轮到我出牌：{'能出牌' if canp else '无牌可出→放弃'}")
        if news:
            with self._lock:
                for m in news:
                    self._events.append((info.get("t", ""), m))
                self._events = self._events[-80:]
                events = list(self._events)
        self._redraw_log(events)
        self.root.after(120, self._ui_tick)

    def _redraw_log(self, events) -> None:
        try:
            self.txt.configure(state="normal")
            self.txt.delete("1.0", "end")
            for t, m in events[-120:]:
                self.txt.insert("end", f"[{t}] {m}\n")
            self.txt.see("end")
            self.txt.configure(state="disabled")
        except Exception:
            pass

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    DebugWindow().run()
