# -*- coding: utf-8 -*-
"""《环带斗牌》悬浮记牌器 —— Tkinter + Win32 桌面入口。

启动：
    python gui.py
    pythonw gui.py   （无控制台窗口）

特点：
- 置顶半透明紧凑横条，风格贴合《终末地》工业暗色 + 荧光黄点缀。
- 自动启用 WDA_EXCLUDEFROMCAPTURE，悬浮窗不会被 mss 截屏抓进去干扰识别。
- 不强制管理员权限；仅在检测到游戏为提权进程时于设置/状态栏提示并提供重启选项。
"""
from __future__ import annotations

import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

# 限制 OpenBLAS / NumPy 线程池，避免像 bqyw 早期版本那样白占数百 MB 提交内存
for _env in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_env, "1")

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from platform_win.screen import (  # noqa: E402
    ScreenCapture,
    enable_dpi_awareness,
    is_admin,
    is_hwnd_elevated,
    list_candidate_windows,
    relaunch_as_admin,
)

enable_dpi_awareness()

from core import __version__  # noqa: E402
from core.cards import DISPLAY_ORDER, RANK_LABEL, Rank  # noqa: E402
from core.geometry import UnsupportedResolution  # noqa: E402
from core.state import GameStateMachine  # noqa: E402
from core.templates import TemplateSet  # noqa: E402
from core.vision import analyze_frame  # noqa: E402
from platform_win.applog import (  # noqa: E402
    load_config,
    resource_root,
    save_config,
    setup_logger,
    templates_dir,
)
from platform_win.hotkey import GlobalHotkeys  # noqa: E402
from platform_win.overlay_win32 import (  # noqa: E402
    set_click_through,
    set_exclude_from_capture,
    set_toolwindow,
)

DEFAULT_CFG = {
    "x": 640,
    "y": 16,
    "alpha": 0.90,
    "hotkey_clickthrough": "F9",
    "hotkey_reset": "F10",
    "poll_ms": 220,
    "show_history": False,
    "target_window_title": "",
}

# 配色方案：终末地工业暗色 + 荧光黄绿 + 洋红王炸高亮
BG_ROOT = "#15181D"
BG_CELL = "#1F242C"
BG_CELL_BOMB = "#363315"
BG_CELL_ROCKET = "#3A1B2E"
BG_BTN = "#262C36"
BG_BTN_ACTIVE = "#363E4C"
FG_TEXT = "#E8ECF2"
FG_MUTED = "#67707F"
FG_ACCENT = "#D7E83C"
FG_RED = "#FF4F93"
FG_WARN = "#FFB84D"
BORDER_SUBTLE = "#2E3540"


class CardCounterApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.logger = setup_logger()
        self.cfg = load_config(DEFAULT_CFG)

        self.title(f"环带斗牌记牌器 v{__version__}")
        ico = os.path.join(resource_root(), "assets", "icon.ico")
        if os.path.isfile(ico):
            try:
                self.iconbitmap(ico)
            except Exception:
                pass
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-alpha", float(self.cfg["alpha"]))
        self.configure(bg=BG_ROOT, highlightbackground=BORDER_SUBTLE, highlightthickness=1)
        self.geometry(f"+{int(self.cfg['x'])}+{int(self.cfg['y'])}")

        self.tpl = TemplateSet(templates_dir())
        self.sm = GameStateMachine()
        self.ui_q: queue.Queue = queue.Queue()
        self.lock = threading.Lock()
        self.stop_evt = threading.Event()

        self.click_through = False
        self.show_history = bool(self.cfg.get("show_history", False))
        self.elevated_warning = False
        self.capture_ok = False
        self._drag_ox = 0
        self._drag_oy = 0
        self._settings_win: tk.Toplevel | None = None
        self._target_hwnd: int | None = None
        self._target_keyword: str = str(self.cfg.get("target_window_title") or "").strip()
        self._target_ver: int = 0
        self._matched_window_text: str = "自动匹配中..."

        self.rank_frames: dict[Rank, tk.Frame] = {}
        self.rank_titles: dict[Rank, tk.Label] = {}
        self.rank_counts: dict[Rank, tk.Label] = {}

        self._build_ui()
        self.update_idletasks()
        set_toolwindow(self)
        self.capture_ok = set_exclude_from_capture(self, True)
        if not self.capture_ok:
            self.logger.warning("SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE) 失败，请避免将悬浮窗拖至牌面。")

        self.hotkeys = GlobalHotkeys({
            str(self.cfg["hotkey_clickthrough"]): lambda: self.ui_q.put(("toggle_ct", None)),
            str(self.cfg["hotkey_reset"]): lambda: self.ui_q.put(("reset", None)),
        })
        failed = self.hotkeys.start()
        if failed:
            self.logger.warning("部分全局热键注册失败：%s", failed)

        self.worker = threading.Thread(target=self._loop, daemon=True)
        self.worker.start()

        self._render_counter()
        self.after(60, self._drain_queue)

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        # 顶部控制栏（可拖拽）
        bar = tk.Frame(self, bg="#1B1F26", padx=6, pady=3)
        bar.pack(fill="x")
        bar.bind("<ButtonPress-1>", self._on_drag_start)
        bar.bind("<B1-Motion>", self._on_drag_move)
        bar.bind("<ButtonRelease-1>", self._on_drag_end)

        self.status_dot = tk.Label(bar, text="●", fg=FG_ACCENT, bg="#1B1F26", font=("Microsoft YaHei UI", 9))
        self.status_dot.pack(side="left", padx=(2, 4))
        self.status_dot.bind("<ButtonPress-1>", self._on_drag_start)
        self.status_dot.bind("<B1-Motion>", self._on_drag_move)

        self.status_lbl = tk.Label(
            bar,
            text="等待进入牌局",
            fg=FG_TEXT,
            bg="#1B1F26",
            font=("Microsoft YaHei UI", 9),
            anchor="w",
        )
        self.status_lbl.pack(side="left", fill="x", expand=True)
        self.status_lbl.bind("<ButtonPress-1>", self._on_drag_start)
        self.status_lbl.bind("<B1-Motion>", self._on_drag_move)
        self.status_lbl.bind("<ButtonRelease-1>", self._on_drag_end)

        def mk_btn(text: str, cmd, fg: str = FG_TEXT) -> tk.Button:
            b = tk.Button(
                bar, text=text, command=cmd, fg=fg, bg=BG_BTN,
                activebackground=BG_BTN_ACTIVE, activeforeground=FG_TEXT,
                relief="flat", bd=0, padx=6, pady=1,
                font=("Microsoft YaHei UI", 8), cursor="hand2",
            )
            b.pack(side="left", padx=(3, 0))
            return b

        self.btn_elev = tk.Button(
            bar, text="提权", command=self._relaunch_admin, fg="#1B1F26", bg=FG_WARN,
            activebackground="#FFD080", activeforeground="#1B1F26",
            relief="flat", bd=0, padx=6, pady=1,
            font=("Microsoft YaHei UI", 8, "bold"), cursor="hand2",
        )
        # 仅在检测到游戏为管理员权限且当前未提权时显示
        self.btn_hist = mk_btn("历史", self._toggle_history)
        mk_btn("重置", self._reset_counter)
        self.btn_ct = mk_btn(f"穿透({self.cfg['hotkey_clickthrough']})", self._toggle_click_through)
        mk_btn("⚙", self._open_settings)
        mk_btn("×", self._quit, fg="#FF7A7A")

        # 15 列剩余未知牌数
        grid = tk.Frame(self, bg=BG_ROOT, padx=5, pady=5)
        grid.pack(fill="x")
        for col, rank in enumerate(DISPLAY_ORDER):
            cell = tk.Frame(grid, bg=BG_CELL, width=36, height=48, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
            cell.grid(row=0, column=col, padx=2)
            cell.grid_propagate(False)
            cell.pack_propagate(False)

            title_fg = FG_RED if rank == Rank.BIG_JOKER else (FG_ACCENT if rank == Rank.R2 else FG_TEXT)
            t = tk.Label(cell, text=RANK_LABEL[rank], fg=title_fg, bg=BG_CELL, font=("Microsoft YaHei UI", 9, "bold"))
            t.pack(pady=(2, 0))
            c = tk.Label(cell, text="4", fg=FG_TEXT, bg=BG_CELL, font=("Consolas", 13, "bold"))
            c.pack(expand=True, pady=(0, 2))

            for w in (cell, t, c):
                w.bind("<Button-1>", lambda _e, r=rank: self._adjust_rank(r, -1))
                w.bind("<Button-3>", lambda _e, r=rank: self._adjust_rank(r, +1))
                w.bind("<MouseWheel>", lambda e, r=rank: self._adjust_rank(r, 1 if e.delta > 0 else -1))

            self.rank_frames[rank] = cell
            self.rank_titles[rank] = t
            self.rank_counts[rank] = c

        # 可折叠历史出牌抽屉
        self.hist_frame = tk.Frame(self, bg="#181C22", padx=8, pady=4)
        self.hist_left_lbl = tk.Label(
            self.hist_frame, text="上家：—", fg="#C8D0DC", bg="#181C22",
            font=("Microsoft YaHei UI", 8), anchor="w", justify="left", wraplength=580,
        )
        self.hist_left_lbl.pack(fill="x")
        self.hist_right_lbl = tk.Label(
            self.hist_frame, text="下家：—", fg="#C8D0DC", bg="#181C22",
            font=("Microsoft YaHei UI", 8), anchor="w", justify="left", wraplength=580,
        )
        self.hist_right_lbl.pack(fill="x", pady=(2, 0))
        if self.show_history:
            self.hist_frame.pack(fill="x")

    # ------------------------------------------------------------------ 拖拽与窗口控制
    def _on_drag_start(self, e) -> None:
        self._drag_ox = e.x_root - self.winfo_x()
        self._drag_oy = e.y_root - self.winfo_y()

    def _on_drag_move(self, e) -> None:
        self.geometry(f"+{e.x_root - self._drag_ox}+{e.y_root - self._drag_oy}")

    def _on_drag_end(self, _e) -> None:
        self.cfg["x"] = int(self.winfo_x())
        self.cfg["y"] = int(self.winfo_y())
        save_config(self.cfg)

    def _toggle_history(self) -> None:
        self.show_history = not self.show_history
        if self.show_history:
            self.hist_frame.pack(fill="x")
            self.btn_hist.configure(fg=FG_ACCENT)
        else:
            self.hist_frame.pack_forget()
            self.btn_hist.configure(fg=FG_TEXT)
        self.cfg["show_history"] = self.show_history
        save_config(self.cfg)

    def _toggle_click_through(self) -> None:
        self.click_through = not self.click_through
        set_click_through(self, self.click_through)
        if self.click_through:
            key = self.cfg["hotkey_clickthrough"]
            self.btn_ct.configure(text=f"解锁({key})", fg=FG_ACCENT)
            if not is_admin():
                tip = f"鼠标穿透已开启（按 {key} 恢复；游戏内需管理员权限，或切到游戏外其他窗口按）"
            else:
                tip = f"鼠标穿透已开启（按 {key} 恢复）"
            self.status_lbl.configure(text=tip)
        else:
            self.btn_ct.configure(text=f"穿透({self.cfg['hotkey_clickthrough']})", fg=FG_TEXT)
            with self.lock:
                self.status_lbl.configure(text=self.sm.status_note)

    def _reset_counter(self) -> None:
        with self.lock:
            self.sm.reset()
        self._render_counter()

    def _adjust_rank(self, rank: Rank, delta: int) -> None:
        with self.lock:
            self.sm.counter.adjust(rank, delta)
        self._render_counter()

    def _quit(self) -> None:
        self.stop_evt.set()
        self.hotkeys.stop()
        self.cfg["x"] = int(self.winfo_x())
        self.cfg["y"] = int(self.winfo_y())
        save_config(self.cfg)
        self.destroy()

    # ------------------------------------------------------------------ 设置弹窗
    def _open_settings(self) -> None:
        if self._settings_win and self._settings_win.winfo_exists():
            self._settings_win.lift()
            return
        win = tk.Toplevel(self)
        win.title("记牌器设置")
        win.attributes("-topmost", True)
        win.configure(bg=BG_ROOT, padx=14, pady=12)
        win.resizable(False, False)
        self._settings_win = win

        tk.Label(win, text=f"环带斗牌记牌器 v{__version__}", fg=FG_ACCENT, bg=BG_ROOT,
                 font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w")

        # 透明度滑块
        row_a = tk.Frame(win, bg=BG_ROOT)
        row_a.pack(fill="x", pady=(10, 4))
        tk.Label(row_a, text="透明度：", fg=FG_TEXT, bg=BG_ROOT, font=("Microsoft YaHei UI", 9)).pack(side="left")
        alpha_var = tk.DoubleVar(value=float(self.cfg["alpha"]))

        def on_alpha(val):
            v = max(0.35, min(1.0, float(val)))
            self.attributes("-alpha", v)
            self.cfg["alpha"] = round(v, 2)
            save_config(self.cfg)

        ttk.Scale(row_a, from_=0.35, to=1.0, variable=alpha_var, command=on_alpha, length=200).pack(side="left", padx=6)

        # 目标窗口（支持云游戏浏览器窗口自定义指定）
        win_sec = tk.LabelFrame(
            win, text="目标窗口（支持云游戏浏览器）", fg=FG_TEXT, bg=BG_ROOT,
            font=("Microsoft YaHei UI", 8), padx=8, pady=6, bd=1, relief="groove",
        )
        win_sec.pack(fill="x", pady=(8, 4))

        cur_lbl = tk.Label(
            win_sec, text=f"当前：{self._matched_window_text}", fg="#C8D0DC", bg=BG_ROOT,
            font=("Microsoft YaHei UI", 8), anchor="w", wraplength=340, justify="left",
        )
        cur_lbl.pack(fill="x", pady=(0, 4))

        row_w = tk.Frame(win_sec, bg=BG_ROOT)
        row_w.pack(fill="x")
        win_var = tk.StringVar()
        win_combo = ttk.Combobox(row_w, textvariable=win_var, state="readonly", width=36)
        win_combo.pack(side="left", fill="x", expand=True)
        cand_map: dict[str, tuple[int, str]] = {}

        def refresh_candidates() -> None:
            cand_map.clear()
            labels: list[str] = []
            for hwnd, title, box, ok169 in list_candidate_windows():
                short = title if len(title) <= 28 else title[:27] + "…"
                tag = "16:9" if ok169 else "非16:9"
                label = f"{short} [{box['width']}×{box['height']} {tag}]"
                while label in cand_map:
                    label += " "
                cand_map[label] = (hwnd, title)
                labels.append(label)
            win_combo["values"] = labels
            if labels and win_var.get() not in cand_map:
                win_var.set(labels[0])

        ttk.Button(row_w, text="刷新", width=5, command=refresh_candidates).pack(side="left", padx=(4, 0))

        row_wb = tk.Frame(win_sec, bg=BG_ROOT)
        row_wb.pack(fill="x", pady=(5, 2))

        def apply_selected() -> None:
            sel = cand_map.get(win_var.get())
            if not sel:
                return
            hwnd, title = sel
            with self.lock:
                self._target_hwnd = hwnd
                self._target_keyword = title
                self._target_ver += 1
                self.sm.reset("已切换目标窗口，等待识别")
            self.cfg["target_window_title"] = title
            save_config(self.cfg)
            cur_lbl.configure(text=f"当前：已指定 {title}")
            self._render_counter()

        def restore_auto() -> None:
            with self.lock:
                self._target_hwnd = None
                self._target_keyword = ""
                self._target_ver += 1
                self.sm.reset("已恢复自动匹配原生窗口")
            self.cfg["target_window_title"] = ""
            save_config(self.cfg)
            cur_lbl.configure(text="当前：自动匹配（Endfield / 终末地）")
            self._render_counter()

        ttk.Button(row_wb, text="使用选中窗口", command=apply_selected).pack(side="left")
        ttk.Button(row_wb, text="恢复自动匹配", command=restore_auto).pack(side="left", padx=(6, 0))

        tk.Label(
            win_sec,
            text="提示：使用浏览器玩云游戏时，请选中该窗口并按 F11 全屏保持 16:9。",
            fg="#8F98A8", bg=BG_ROOT, font=("Microsoft YaHei UI", 8), anchor="w",
        ).pack(fill="x", pady=(4, 0))

        refresh_candidates()

        # 热键提示
        hk_text = (
            f"全局热键：{self.cfg['hotkey_clickthrough']} 鼠标穿透  |  "
            f"{self.cfg['hotkey_reset']} 重置"
        )
        tk.Label(win, text=hk_text, fg="#B8C0CC", bg=BG_ROOT, font=("Microsoft YaHei UI", 8)).pack(anchor="w", pady=(6, 4))

        # 模板状态
        miss = self.tpl.missing()
        status_lines = [
            f"手牌点数缺失：{', '.join(miss['ranks']) or '无（完整 13+2）'}",
            f"出牌点数缺失：{', '.join(miss['played_ranks']) or '无'}（缺失项自动回退手牌模板）",
            f"徽章数字缺失：{', '.join(miss['badge_digits']) or '无'}",
            f"防截屏隐身：{'已启用' if self.capture_ok else '不可用（请勿压住牌面）'}",
            f"当前权限：{'管理员' if is_admin() else '普通权限'}",
        ]
        tk.Label(win, text="\n".join(status_lines), fg="#C8D0DC", bg=BG_CELL,
                 justify="left", anchor="w", padx=8, pady=6, font=("Microsoft YaHei UI", 8)).pack(fill="x", pady=(6, 2))

        if self.elevated_warning and not is_admin():
            warn = tk.Frame(win, bg="#382B16", padx=8, pady=6)
            warn.pack(fill="x", pady=(8, 0))
            tk.Label(
                warn,
                text="检测到游戏为管理员权限，全局热键可能失效（抓屏不受影响）。",
                fg=FG_WARN, bg="#382B16", font=("Microsoft YaHei UI", 8),
            ).pack(side="left")
            ttk.Button(warn, text="以管理员重启", command=self._relaunch_admin).pack(side="right", padx=(6, 0))

    def _relaunch_admin(self) -> None:
        if relaunch_as_admin():
            self._quit()
        else:
            messagebox.showwarning("提示", "未能发起管理员重启（可能已取消 UAC）。")

    # ------------------------------------------------------------------ 后台识别线程
    def _loop(self) -> None:
        cap = ScreenCapture()
        applied_ver = -1
        last_elev_check = -999.0
        last_err = ""
        poll_s = max(0.08, float(self.cfg.get("poll_ms", 220)) / 1000.0)
        try:
            while not self.stop_evt.is_set():
                t0 = time.monotonic()
                try:
                    with self.lock:
                        cur_ver = self._target_ver
                        t_hwnd = self._target_hwnd
                        t_kw = self._target_keyword
                    if cur_ver != applied_ver:
                        applied_ver = cur_ver
                        cap.set_custom_window(t_hwnd, t_kw)
                        cap.refresh_window()
                        self._matched_window_text = cap.matched_title
                        last_elev_check = -999.0

                    frame, layout = cap.grab_frame()
                    self._matched_window_text = cap.matched_title
                    # 定期检查目标窗口是否提权（决定是否提示热键可能失效）
                    if t0 - last_elev_check > 5.0:
                        last_elev_check = t0
                        elev = bool(is_hwnd_elevated(cap.hwnd)) if cap.hwnd else False
                        if elev != self.elevated_warning:
                            self.elevated_warning = elev
                            self.ui_q.put(("elevated", elev))

                    obs = analyze_frame(frame, self.tpl, layout)
                    with self.lock:
                        events = self.sm.update(obs)
                        note = self.sm.status_note
                    if events:
                        self.logger.info("events=%s note=%s", events, note)
                    self.ui_q.put(("refresh", note))
                    last_err = ""
                except UnsupportedResolution as exc:
                    msg = str(exc)
                    if cap.using_custom:
                        msg += "（浏览器请按 F11 全屏）"
                    if msg != last_err:
                        last_err = msg
                        self.logger.warning(msg)
                    self.ui_q.put(("warn", msg))
                except Exception as exc:
                    msg = f"识别异常：{exc}"
                    if msg != last_err:
                        last_err = msg
                        self.logger.exception("后台识别出错")
                    self.ui_q.put(("warn", msg))

                elapsed = time.monotonic() - t0
                if elapsed < poll_s:
                    self.stop_evt.wait(poll_s - elapsed)
        finally:
            cap.close()

    # ------------------------------------------------------------------ 刷新渲染
    def _drain_queue(self) -> None:
        if self.stop_evt.is_set():
            return
        dirty = False
        while True:
            try:
                kind, payload = self.ui_q.get_nowait()
            except queue.Empty:
                break
            if kind == "toggle_ct":
                self._toggle_click_through()
            elif kind == "reset":
                self._reset_counter()
            elif kind == "refresh":
                dirty = True
                if not self.click_through:
                    self.status_lbl.configure(text=str(payload), fg=FG_TEXT)
                    self.status_dot.configure(fg=FG_ACCENT)
            elif kind == "warn":
                if not self.click_through:
                    self.status_lbl.configure(text=str(payload), fg=FG_WARN)
                    self.status_dot.configure(fg=FG_WARN)
            elif kind == "toast":
                self.status_lbl.configure(text=str(payload), fg=FG_ACCENT)
            elif kind == "elevated":
                self.elevated_warning = bool(payload)
                if self.elevated_warning and not is_admin():
                    self.btn_elev.pack(side="left", padx=(3, 0), before=self.btn_hist)
                    self.logger.warning("检测到游戏为管理员进程，Windows UIPI 会拦截普通权限全局热键；可点「提权」或以管理员身份重新运行本程序。")
                    if self.sm.phase == "idle" and not self.click_through:
                        self.status_lbl.configure(text="热键受限：游戏为管理员权限，点「提权」恢复", fg=FG_WARN)
                else:
                    self.btn_elev.pack_forget()
        if dirty:
            self._render_counter()
        self.after(60, self._drain_queue)

    def _render_counter(self) -> None:
        with self.lock:
            rem = dict(self.sm.counter.remaining)
            rocket = self.sm.counter.has_rocket_threat
            lh = [rec.text() for rec in self.sm.counter.left_history[-6:]]
            rh = [rec.text() for rec in self.sm.counter.right_history[-6:]]

        for rank in DISPLAY_ORDER:
            cnt = rem.get(rank, 0)
            cell = self.rank_frames[rank]
            t = self.rank_titles[rank]
            c = self.rank_counts[rank]
            c.configure(text=str(cnt))

            is_joker = rank in (Rank.BIG_JOKER, Rank.SMALL_JOKER)
            if cnt == 0:
                bg, border, cfg_t, cfg_c = "#171A20", "#222730", FG_MUTED, FG_MUTED
            elif is_joker and rocket:
                bg, border = BG_CELL_ROCKET, FG_RED
                cfg_t = FG_RED if rank == Rank.BIG_JOKER else FG_ACCENT
                cfg_c = FG_RED
            elif not is_joker and cnt == 4:
                bg, border, cfg_t, cfg_c = BG_CELL_BOMB, FG_ACCENT, FG_ACCENT, FG_ACCENT
            else:
                bg, border = BG_CELL, BORDER_SUBTLE
                cfg_t = FG_RED if rank == Rank.BIG_JOKER else (FG_ACCENT if rank == Rank.R2 else FG_TEXT)
                cfg_c = FG_TEXT

            cell.configure(bg=bg, highlightbackground=border)
            t.configure(bg=bg, fg=cfg_t)
            c.configure(bg=bg, fg=cfg_c)

        self.hist_left_lbl.configure(text=f"上家：{'  |  '.join(rh) if rh else '—'}")
        self.hist_right_lbl.configure(text=f"下家：{'  |  '.join(lh) if lh else '—'}")


def main() -> None:
    if "--admin" in sys.argv and not is_admin():
        if relaunch_as_admin():
            return
    app = CardCounterApp()
    app.mainloop()


if __name__ == "__main__":
    main()
