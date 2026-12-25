# -*- coding: utf-8 -*-
"""HD 环带斗牌 AI 控制台（Tkinter GUI）。

功能：
- 编辑并保存系统提示词（写入 llm.local.json 的 system_prompt，空/默认则用内置）
- 模型信息设置：Base URL / API Key / Model ID / Thinking Level / 超时 / max_tokens / temperature
- 录入全局紧急停止快捷键（Win32 RegisterHotKey，窗口失焦也可用）
- 开始运行 / 立即停止 / 下一轮停止
- 下方左侧：本次运行实时日志；下方右侧：上一轮 / 历史记录（auto_play_stats.jsonl）
- 自动对局进程：python -u tools/auto_play.py <局数> <单局最长秒> <pvp|train>

启动：
    pythonw tools/ai_console.py     （或双击项目根目录 启动AI助手.bat）
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from mcp_server import llm as llm_mod, paths  # noqa: E402

ROOT = paths.app_dir()
APP_ENTRY = os.path.join(ROOT, "app_entry.py")
AUTO_PLAY = os.path.join(ROOT, "tools", "auto_play.py")
LLM_CONF = os.path.join(ROOT, "llm.local.json")
UI_CONF = os.path.join(ROOT, "ui_settings.json")
STATS_FILE = os.path.join(ROOT, "logs", "auto_play_stats.jsonl")
STOP_NEXT_FILE = os.path.join(ROOT, "logs", ".stop_after_round")

# 配色：中性灰阶 + 单一主色（黄铜），语义色只用于小字状态
BG = "#101011"
PANEL = "#18181a"
PANEL2 = "#212124"
ENTRY_BG = "#0c0c0d"
LOG_BG = "#0c0c0d"
FG = "#e8e8ea"
DIM = "#96969c"
BORDER = "#2b2b2e"
ACCENT = "#c2a15f"
BTN_BG = "#252528"
BTN_ACTIVE = "#303034"
GREEN = "#8fb59a"
RED = "#c58c8c"
ORANGE = "#c5a36e"
BLUE = "#93a8b8"

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)


def _child_cmd(*args: str) -> list[str]:
    """拉起自动对局/离场子进程：打包后调用同一个 exe，源码运行时调用 app_entry.py。"""
    if getattr(sys, "frozen", False):
        return [sys.executable, *args]
    return [sys.executable, "-u", APP_ENTRY, *args]

FONT_UI = ("Microsoft YaHei UI", 9)
FONT_UI_B = ("Microsoft YaHei UI", 9, "bold")
FONT_TITLE = ("Microsoft YaHei UI", 10, "bold")
FONT_BIG = ("Microsoft YaHei UI", 9, "bold")
FONT_SMALL = ("Microsoft YaHei UI", 8)
FONT_MONO = ("Consolas", 9)

THINK_LEVELS = ["关闭思考", "minimal", "low", "medium", "high"]
MODE_CHOICES = ["真人匹配", "训练模式"]


def _read_json(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as fp:
            obj = json.load(fp)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _write_json(path: str, obj: dict) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fp:
        json.dump(obj, fp, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _label(parent, text, *, fg=FG, bg=BG, font=FONT_UI, **kw):
    return tk.Label(parent, text=text, fg=fg, bg=bg, font=font, **kw)


def _entry(parent, var: tk.StringVar | None = None, *, width=24, show=None):
    return tk.Entry(parent, textvariable=var, width=width, bg=ENTRY_BG, fg=FG,
                    insertbackground=FG, relief="flat", highlightthickness=1,
                    highlightbackground=BORDER, highlightcolor=ACCENT,
                    disabledbackground=ENTRY_BG, disabledforeground=DIM,
                    readonlybackground=ENTRY_BG, font=FONT_UI, show=show)


def _button(parent, text, command, *, bg=BTN_BG, fg=FG, font=FONT_UI_B,
            padx=16, pady=8, **kw):
    return tk.Button(parent, text=text, command=command, bg=bg, fg=fg,
                     activebackground=BTN_ACTIVE, activeforeground=FG,
                     disabledforeground=DIM, relief="flat", bd=0,
                     highlightthickness=0, padx=padx, pady=pady,
                     font=font, cursor="hand2", **kw)


def _scrollbar(parent, command):
    return tk.Scrollbar(parent, command=command, bg="#353538", activebackground=DIM,
                        troughcolor=PANEL, highlightthickness=0, bd=0, width=12,
                        relief="flat")


# ---------------------------------------------------------------------------
# 全局热键（Win32 RegisterHotKey，在独立线程消息循环）
# ---------------------------------------------------------------------------
class GlobalHotkey:
    HOTKEY_ID = 0x4B48  # 'KH'
    WM_HOTKEY = 0x0312
    WM_QUIT = 0x0012
    MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000

    def __init__(self):
        self.thread: threading.Thread | None = None
        self.tid = 0
        self.ok = False
        self.error = ""

    @staticmethod
    def parse(hotkey: str) -> tuple[int, int]:
        parts = [p.strip() for p in str(hotkey).replace("＋", "+").split("+") if p.strip()]
        if not parts:
            raise ValueError("快捷键为空")
        mods, vk = 0, None
        for p in parts:
            pl = p.lower()
            if pl in ("ctrl", "control"):
                mods |= 0x2
            elif pl == "alt":
                mods |= 0x1
            elif pl == "shift":
                mods |= 0x4
            elif pl in ("win", "super", "meta"):
                mods |= 0x8
            else:
                vk = GlobalHotkey._vk(p)
                if vk is None:
                    raise ValueError(f"不支持的按键：{p}")
        if vk is None:
            raise ValueError("快捷键缺少主键（例如 F9 或 S）")
        return mods, vk

    @staticmethod
    def _vk(key: str) -> int | None:
        k = key.strip()
        ku = k.upper()
        if len(ku) == 1 and (ku.isalpha() or ku.isdigit()):
            return ord(ku)
        if ku.startswith("F") and ku[1:].isdigit() and 1 <= int(ku[1:]) <= 24:
            return 0x70 + int(ku[1:]) - 1
        table = {
            "SPACE": 0x20, "ENTER": 0x0D, "RETURN": 0x0D, "TAB": 0x09,
            "ESC": 0x1B, "ESCAPE": 0x1B, "BACKSPACE": 0x08, "INSERT": 0x2D,
            "DELETE": 0x2E, "HOME": 0x24, "END": 0x23, "PAGEUP": 0x21,
            "PAGEDOWN": 0x22, "UP": 0x26, "DOWN": 0x28, "LEFT": 0x25,
            "RIGHT": 0x27, "PRINTSCREEN": 0x2C, "PAUSE": 0x13,
        }
        return table.get(ku)

    def start(self, hotkey: str, on_trigger) -> bool:
        self.stop()
        try:
            mods, vk = self.parse(hotkey)
        except Exception as e:
            self.ok, self.error = False, str(e)
            return False
        ready = threading.Event()

        def run():
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int,
                                              wintypes.UINT, wintypes.UINT]
            user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
            self.tid = int(kernel32.GetCurrentThreadId())
            # 先取一次消息，确保本线程的消息队列已建立，stop() 的 WM_QUIT 才不会被丢掉
            peek = wintypes.MSG()
            try:
                user32.PeekMessageW(ctypes.byref(peek), None, 0, 0, 0)
            except Exception:
                pass
            if not user32.RegisterHotKey(None, self.HOTKEY_ID,
                                         mods | self.MOD_NOREPEAT, vk):
                self.ok, self.error = False, "注册失败（快捷键可能被其他程序占用）"
                ready.set()
                return
            self.ok, self.error = True, ""
            ready.set()
            msg = wintypes.MSG()
            try:
                while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                    if msg.message == self.WM_HOTKEY and int(msg.wParam) == self.HOTKEY_ID:
                        try:
                            on_trigger()
                        except Exception:
                            pass
            finally:
                try:
                    user32.UnregisterHotKey(None, self.HOTKEY_ID)
                except Exception:
                    pass

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        ready.wait(2.0)
        return self.ok

    def stop(self) -> None:
        t, tid = self.thread, self.tid
        if t is not None and t.is_alive() and tid:
            try:
                u32 = ctypes.windll.user32
                u32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT,
                                                   wintypes.WPARAM, wintypes.LPARAM]
                u32.PostThreadMessageW.restype = wintypes.BOOL
                for _ in range(10):
                    u32.PostThreadMessageW(int(tid), self.WM_QUIT, 0, 0)
                    t.join(timeout=0.12)
                    if not t.is_alive():
                        break
            except Exception:
                try:
                    t.join(timeout=0.2)
                except Exception:
                    pass
        self.thread = None
        self.tid = 0
        self.ok = False


class HotkeyRecorder:
    """用 Win32 GetAsyncKeyState 轮询真实键盘，抓取任意组合键。
    不依赖 Tk 焦点，按钮点完/窗口失焦/输入框被别的控件抢焦点都能录入。"""

    MODS = [(0x11, "Ctrl"), (0x12, "Alt"), (0x10, "Shift"), (0x5B, "Win"), (0x5C, "Win")]
    MOD_VKS = {vk for vk, _ in MODS}
    IGNORE = set(range(0x01, 0x07)) | {0x14, 0x90, 0x91, 0xFF, 0x00}

    def __init__(self):
        self._stop_evt: threading.Event | None = None
        self._thread: threading.Thread | None = None

    @staticmethod
    def vk_name(vk: int) -> str | None:
        if 0x70 <= vk <= 0x87:
            return f"F{vk - 0x6F}"
        if 0x30 <= vk <= 0x39:
            return chr(vk)
        if 0x41 <= vk <= 0x5A:
            return chr(vk)
        table = {
            0x20: "Space", 0x0D: "Enter", 0x09: "Tab", 0x1B: "Esc",
            0x08: "Backspace", 0x2D: "Insert", 0x2E: "Delete",
            0x24: "Home", 0x23: "End", 0x21: "PageUp", 0x22: "PageDown",
            0x26: "Up", 0x28: "Down", 0x25: "Left", 0x27: "Right",
            0x2C: "PrintScreen", 0x13: "Pause",
        }
        return table.get(vk)

    def start(self, on_done, on_cancel, timeout: float = 25.0) -> None:
        self.stop()
        self._stop_evt = threading.Event()
        evt = self._stop_evt

        def run():
            user32 = ctypes.windll.user32
            t0 = time.time()
            try:
                while not evt.wait(0.025):
                    if time.time() - t0 > timeout:
                        on_cancel(True)
                        return
                    ctrl = any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in (0x11, 0xA2, 0xA3))
                    alt = any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in (0x12, 0xA4, 0xA5))
                    shift = any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in (0x10, 0xA0, 0xA1))
                    win = bool(user32.GetAsyncKeyState(0x5B) & 0x8000) or \
                          bool(user32.GetAsyncKeyState(0x5C) & 0x8000)
                    hit_vk = hit_name = None
                    for vk in range(0x08, 0xFE):
                        if vk in self.MOD_VKS or vk in self.IGNORE:
                            continue
                        name = self.vk_name(vk)
                        if name is None:
                            continue
                        if user32.GetAsyncKeyState(vk) & 0x8000:
                            hit_vk, hit_name = vk, name
                            break
                    if hit_vk is None:
                        continue
                    mods = []
                    if ctrl:
                        mods.append("Ctrl")
                    if alt:
                        mods.append("Alt")
                    if shift:
                        mods.append("Shift")
                    if win:
                        mods.append("Win")
                    if hit_vk == 0x1B and not mods:
                        on_cancel(False)
                        return
                    on_done("+".join(mods + [hit_name]))
                    return
            except Exception:
                try:
                    on_cancel(False)
                except Exception:
                    pass

        self._thread = threading.Thread(target=run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._stop_evt is not None:
            self._stop_evt.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=0.4)
        self._thread = None
        self._stop_evt = None


# ---------------------------------------------------------------------------
# 主窗口
# ---------------------------------------------------------------------------
class AIConsole:
    def __init__(self, selftest: bool = False) -> None:
        self._selftest = selftest
        self.root = tk.Tk()
        self.root.title("环带斗牌 AI 控制台")
        self.root.configure(bg=BG)
        self.root.geometry("1400x880")
        self.root.minsize(1120, 720)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self.proc: subprocess.Popen | None = None
        self.proc_started_at = 0.0
        self.msg_queue: queue.Queue = queue.Queue()
        self.hotkey = GlobalHotkey()
        self.hotkey_recorder = HotkeyRecorder()
        self.capturing_hotkey = False
        self._closing = False

        self._build_styles()
        self._build_ui()
        self._load_all_settings()
        if not selftest:
            self._register_hotkey()
            self.root.after(80, self._poll_queue)
            self.root.after(500, self._tick)
            self._refresh_history()

    # ---------------------------- 样式 / 布局 ----------------------------
    def _build_styles(self) -> None:
        st = ttk.Style(self.root)
        try:
            st.theme_use("clam")
        except Exception:
            pass
        st.configure("Dark.TCombobox", fieldbackground=ENTRY_BG, background=BTN_BG,
                     foreground=FG, arrowcolor=DIM, bordercolor=BORDER,
                     lightcolor=ENTRY_BG, darkcolor=ENTRY_BG,
                     selectbackground=ENTRY_BG, selectforeground=FG)
        st.map("Dark.TCombobox", fieldbackground=[("readonly", ENTRY_BG)],
               foreground=[("readonly", FG)], background=[("active", BTN_ACTIVE)])

    def _build_ui(self) -> None:
        root = self.root
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=0)
        root.rowconfigure(1, weight=1)

        top = tk.Frame(root, bg=BG)
        top.grid(row=0, column=0, sticky="nsew", padx=16, pady=(16, 8))
        top.columnconfigure(0, weight=1, uniform="top")
        top.columnconfigure(1, weight=1, uniform="top")
        left_col = tk.Frame(top, bg=BG)
        left_col.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        left_col.columnconfigure(0, weight=1)
        right_col = tk.Frame(top, bg=BG)
        right_col.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        right_col.columnconfigure(0, weight=1)

        self._build_left_top(left_col)
        self._build_right_top(right_col)
        self._build_bottom_logs(root)
        self._build_statusbar(root)

    def _panel(self, parent, title: str):
        return tk.LabelFrame(parent, text=title, fg=FG, bg=PANEL, font=FONT_TITLE,
                             labelanchor="nw", bd=0, relief="flat", highlightthickness=0,
                             padx=16, pady=16)

    def _build_left_top(self, parent) -> None:
        p = self._panel(parent, "系统提示词")
        p.grid(row=0, column=0, sticky="nsew", pady=(0, 8))
        p.columnconfigure(0, weight=1)
        p.rowconfigure(0, weight=1)

        self.prompt_txt = tk.Text(p, height=11, wrap="word", bg=ENTRY_BG, fg=FG,
                                  insertbackground=FG, relief="flat", font=FONT_UI,
                                  highlightthickness=1, highlightbackground=BORDER,
                                  highlightcolor=ACCENT, padx=8, pady=8)
        self.prompt_txt.grid(row=0, column=0, sticky="nsew")
        sb1 = _scrollbar(p, self.prompt_txt.yview)
        sb1.grid(row=0, column=1, sticky="ns")
        self.prompt_txt.configure(yscrollcommand=sb1.set)

        row = tk.Frame(p, bg=PANEL)
        row.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        _button(row, "使用默认提示词", self._restore_default_prompt).pack(side="left")
        _label(row, "留空使用默认提示词；保存后下一手生效", fg=DIM, bg=PANEL,
               font=FONT_SMALL).pack(side="left", padx=8)

        hk = self._panel(parent, "紧急停止快捷键")
        hk.grid(row=1, column=0, sticky="ew")
        hk.columnconfigure(1, weight=1)
        _label(hk, "当前快捷键", bg=PANEL).grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.var_hotkey = tk.StringVar()
        self.ent_hotkey = tk.Entry(hk, textvariable=self.var_hotkey, state="readonly",
                                   readonlybackground=ENTRY_BG, fg=FG, font=FONT_UI_B,
                                   relief="flat", highlightthickness=1,
                                   highlightbackground=BORDER, highlightcolor=ACCENT,
                                   width=16)
        self.ent_hotkey.grid(row=0, column=1, sticky="w", padx=(0, 8))
        _button(hk, "录入", self._begin_capture_hotkey).grid(row=0, column=2, padx=(0, 8))
        _button(hk, "清除", self._clear_hotkey).grid(row=0, column=3)
        self.lbl_hotkey_state = _label(hk, "", fg=DIM, bg=PANEL, font=FONT_SMALL, anchor="w")
        self.lbl_hotkey_state.grid(row=1, column=0, columnspan=4, sticky="w", pady=(8, 0))

    def _build_right_top(self, parent) -> None:
        p = self._panel(parent, "模型配置")
        p.grid(row=0, column=0, sticky="nsew", pady=(0, 8))
        p.columnconfigure(1, weight=1)
        p.columnconfigure(3, weight=1)

        self.var_base_url = tk.StringVar()
        self.var_api_key = tk.StringVar()
        self.var_model = tk.StringVar()
        self.var_think = tk.StringVar()
        self.var_timeout = tk.StringVar()
        self.var_max_tokens = tk.StringVar()
        self.var_temp = tk.StringVar()

        def add_field(r, c, label, var, show=None, width=22):
            _label(p, label, bg=PANEL).grid(
                row=r, column=c * 2, sticky="w",
                padx=(0 if c == 0 else 16, 8), pady=4)
            e = _entry(p, var, width=width, show=show)
            e.grid(row=r, column=c * 2 + 1, sticky="ew", pady=4)
            return e

        add_field(0, 0, "接口地址 Base URL", self.var_base_url)
        self.ent_api_key = add_field(0, 1, "API Key", self.var_api_key, show="•")
        add_field(1, 0, "模型 ID", self.var_model)
        _label(p, "思考级别", bg=PANEL).grid(row=1, column=2, sticky="w",
                                         padx=(16, 8), pady=4)
        self.cmb_think = ttk.Combobox(p, textvariable=self.var_think, values=THINK_LEVELS,
                                      state="readonly", style="Dark.TCombobox", font=FONT_UI)
        self.cmb_think.grid(row=1, column=3, sticky="ew", pady=4)
        add_field(2, 0, "超时（秒）", self.var_timeout)
        add_field(2, 1, "最大 tokens", self.var_max_tokens)
        _label(p, "温度", bg=PANEL).grid(row=3, column=0, sticky="w", padx=(0, 8), pady=4)
        _entry(p, self.var_temp).grid(row=3, column=1, sticky="ew", pady=4)

        self.var_show_key = tk.BooleanVar(value=False)
        tk.Checkbutton(p, text="显示密钥", variable=self.var_show_key,
                       command=self._toggle_key_visible, bg=PANEL, fg=DIM,
                       selectcolor=ENTRY_BG, activebackground=PANEL, activeforeground=FG,
                       highlightthickness=0, font=FONT_SMALL).grid(
            row=3, column=2, columnspan=2, sticky="w", padx=(16, 0))

        btns = tk.Frame(p, bg=PANEL)
        btns.grid(row=4, column=0, columnspan=4, sticky="ew", pady=(16, 0))
        _button(btns, "保存", self._save_all_clicked).pack(side="left")
        _button(btns, "测试连接", self._test_model).pack(side="left", padx=8)
        _label(btns, "保存后下一手生效", fg=DIM, bg=PANEL, font=FONT_SMALL).pack(
            side="left", padx=8)

        c = self._panel(parent, "运行")
        c.grid(row=1, column=0, sticky="ew")

        self.var_rounds = tk.StringVar()
        self.var_mode = tk.StringVar()
        self.var_max_play = tk.StringVar()
        self.var_leave_estop = tk.BooleanVar(value=True)

        _label(c, "局数（0 为不限）", bg=PANEL).grid(row=0, column=0, sticky="w", padx=(0, 8))
        _entry(c, self.var_rounds, width=4).grid(row=0, column=1, padx=(0, 16))
        _label(c, "模式", bg=PANEL).grid(row=0, column=2, sticky="w", padx=(0, 8))
        self.cmb_mode = ttk.Combobox(c, textvariable=self.var_mode, values=MODE_CHOICES,
                                     state="readonly", style="Dark.TCombobox",
                                     width=10, font=FONT_UI)
        self.cmb_mode.grid(row=0, column=3, padx=(0, 16))
        _label(c, "单局时限（秒）", bg=PANEL).grid(row=0, column=4, sticky="w", padx=(0, 8))
        _entry(c, self.var_max_play, width=5).grid(row=0, column=5, sticky="w")

        tk.Checkbutton(c, text="停止或急停时尝试离场（真人局会退出牌桌）",
                       variable=self.var_leave_estop, bg=PANEL, fg=DIM,
                       selectcolor=ENTRY_BG, activebackground=PANEL,
                       activeforeground=FG, highlightthickness=0,
                       font=FONT_SMALL).grid(row=1, column=0, columnspan=6,
                                             sticky="w", pady=(8, 12))
        row = tk.Frame(c, bg=PANEL)
        row.grid(row=2, column=0, columnspan=6, sticky="ew")
        self.btn_start = _button(row, "开始运行", self._start_run, bg=ACCENT,
                                 fg="#18140b", padx=24, pady=8)
        self.btn_start.pack(side="left")
        self.btn_stop = _button(row, "停止", self._stop_clicked, fg=RED)
        self.btn_stop.pack(side="left", padx=8)
        self.btn_next = _button(row, "下一轮停止", self._next_round_stop)
        self.btn_next.pack(side="left")
        _label(c, "停止：立即结束。下一轮停止：打完当前局，结算后回大厅再结束。",
               fg=DIM, bg=PANEL, font=FONT_SMALL).grid(
            row=3, column=0, columnspan=6, sticky="w", pady=(8, 0))

    def _build_bottom_logs(self, root) -> None:
        wrap = tk.Frame(root, bg=BG)
        wrap.grid(row=1, column=0, sticky="nsew", padx=16, pady=(8, 8))
        wrap.rowconfigure(0, weight=1)
        wrap.columnconfigure(0, weight=1)

        paned = tk.PanedWindow(wrap, orient="horizontal", sashwidth=8, bg=BG,
                               bd=0, relief="flat", showhandle=False)
        paned.grid(row=0, column=0, sticky="nsew")

        left = self._panel(paned, "实时日志")
        left.rowconfigure(0, weight=1)
        left.columnconfigure(0, weight=1)
        self.live_txt = tk.Text(left, bg=LOG_BG, fg=FG, font=FONT_MONO, relief="flat",
                                wrap="word", state="disabled", padx=8, pady=8,
                                insertbackground=FG, selectbackground="#3a3a3e")
        sb = _scrollbar(left, self.live_txt.yview)
        self.live_txt.configure(yscrollcommand=sb.set)
        self.live_txt.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        paned.add(left, minsize=400, stretch="always")

        right = self._panel(paned, "历史对局")
        right.rowconfigure(1, weight=1)
        right.columnconfigure(0, weight=1)
        bar = tk.Frame(right, bg=PANEL)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        _button(bar, "刷新", self._refresh_history, padx=8, pady=4).pack(side="left")
        _label(bar, "最近 3 局", fg=DIM, bg=PANEL, font=FONT_SMALL).pack(side="left", padx=8)
        self.hist_txt = tk.Text(right, bg=LOG_BG, fg=FG, font=FONT_MONO, relief="flat",
                                wrap="word", state="disabled", padx=8, pady=8,
                                selectbackground="#3a3a3e")
        sb2 = _scrollbar(right, self.hist_txt.yview)
        self.hist_txt.configure(yscrollcommand=sb2.set)
        self.hist_txt.grid(row=1, column=0, sticky="nsew")
        sb2.grid(row=1, column=1, sticky="ns")
        paned.add(right, minsize=400, stretch="always")

    def _build_statusbar(self, root) -> None:
        bar = tk.Frame(root, bg=PANEL)
        bar.grid(row=2, column=0, sticky="ew")
        self.var_status = tk.StringVar(value="就绪")
        tk.Label(bar, textvariable=self.var_status, fg=DIM, bg=PANEL, font=FONT_SMALL,
                 anchor="w", padx=16, pady=8).pack(side="left", fill="x", expand=True)
        self.lbl_pid = tk.Label(bar, text="", fg=DIM, bg=PANEL, font=FONT_MONO,
                                padx=16, pady=8)
        self.lbl_pid.pack(side="right")

    # ---------------------------- 设置读写 ----------------------------
    def _load_all_settings(self) -> None:
        raw = _read_json(LLM_CONF)
        conf = llm_mod.load_conf()
        self.var_base_url.set(str(conf.get("base_url", "")))
        self.var_api_key.set(str(conf.get("api_key", "")))
        self.var_model.set(str(conf.get("model", "deepseek-chat")))
        self.var_timeout.set(str(conf.get("timeout_s", 5)))
        self.var_max_tokens.set(str(conf.get("max_tokens", 500)))
        self.var_temp.set(str(conf.get("temperature", 0.2)))

        thinking = conf.get("thinking")
        if isinstance(thinking, dict) and thinking.get("type") == "disabled":
            self.var_think.set(THINK_LEVELS[0])
        elif conf.get("reasoning_effort"):
            lv = str(conf.get("reasoning_effort"))
            self.var_think.set(lv if lv in THINK_LEVELS else THINK_LEVELS[0])
        else:
            self.var_think.set(THINK_LEVELS[0])

        prompt = raw.get("system_prompt")
        default_p = llm_mod.SYSTEM_PROMPT
        self.prompt_txt.delete("1.0", "end")
        self.prompt_txt.insert("1.0", prompt if isinstance(prompt, str) and prompt.strip() else default_p)

        ui = _read_json(UI_CONF)
        self.var_hotkey.set(str(ui.get("hotkey", "F9")) or "")
        self.var_rounds.set(str(ui.get("rounds", 3)))
        mode = str(ui.get("mode", "pvp"))
        self.var_mode.set("真人匹配" if mode == "pvp" else "训练模式")
        self.var_max_play.set(str(ui.get("max_play", 260)))
        self.var_leave_estop.set(bool(ui.get("leave_on_estop", True)))
        self._set_running_ui(False)

    def _save_ui_settings(self) -> None:
        _write_json(UI_CONF, {
            "hotkey": self.var_hotkey.get().strip(),
            "rounds": self.var_rounds.get().strip(),
            "mode": self._current_mode(),
            "max_play": self.var_max_play.get().strip(),
            "leave_on_estop": bool(self.var_leave_estop.get()),
        })

    def _current_mode(self) -> str:
        return "pvp" if str(self.var_mode.get()) == "真人匹配" else "train"

    def _toggle_key_visible(self) -> None:
        self.ent_api_key.configure(show="" if self.var_show_key.get() else "•")

    def _restore_default_prompt(self) -> None:
        self.prompt_txt.delete("1.0", "end")
        self.prompt_txt.insert("1.0", llm_mod.SYSTEM_PROMPT)
        self.var_status.set("已填入默认提示词，保存后生效")

    def _save_settings(self, show_dialog: bool = True) -> bool:
        try:
            timeout_s = float(self.var_timeout.get().strip())
            max_tokens = int(self.var_max_tokens.get().strip())
            temperature = float(self.var_temp.get().strip())
            if timeout_s <= 0 or not (1 <= max_tokens <= 32768) or not (0 <= temperature <= 2):
                raise ValueError("超时>0，max_tokens 1~32768，temperature 0~2")
        except Exception as e:
            msg = f"模型参数不合法：{e}"
            if show_dialog:
                messagebox.showerror("参数错误", msg, parent=self.root)
            self.var_status.set(msg)
            return False

        raw = _read_json(LLM_CONF)
        raw.update({
            "base_url": self.var_base_url.get().strip(),
            "api_key": self.var_api_key.get().strip(),
            "model": self.var_model.get().strip() or "deepseek-chat",
            "timeout_s": timeout_s,
            "max_tokens": max_tokens,
            "temperature": temperature,
        })
        level = self.var_think.get()
        if level == THINK_LEVELS[0]:
            raw["thinking"] = {"type": "disabled"}
            raw.pop("reasoning_effort", None)
        else:
            raw["thinking"] = None
            raw["reasoning_effort"] = level
        prompt = self.prompt_txt.get("1.0", "end-1c").strip()
        if not prompt or prompt == llm_mod.SYSTEM_PROMPT.strip():
            raw.pop("system_prompt", None)
        else:
            raw["system_prompt"] = prompt
        try:
            _write_json(LLM_CONF, raw)
        except Exception as e:
            msg = f"无法写入 llm.local.json：{e}"
            if show_dialog:
                messagebox.showerror("保存失败", msg, parent=self.root)
            self.var_status.set(msg)
            return False
        self._save_ui_settings()
        self.var_status.set("已保存")
        if show_dialog:
            messagebox.showinfo("已保存", "模型配置、系统提示词和运行选项已写入本地配置。", parent=self.root)
        return True

    def _save_all_clicked(self) -> None:
        if self._save_settings(show_dialog=True):
            self._register_hotkey(quiet=True)

    # ---------------------------- 热键录入 / 注册 ----------------------------
    def _begin_capture_hotkey(self) -> None:
        if self.capturing_hotkey:
            return
        self.capturing_hotkey = True
        try:
            self.hotkey.stop()  # 录入期间暂停旧热键，避免按到旧组合键直接急停
        except Exception:
            pass
        self.root.focus_force()
        self.lbl_hotkey_state.configure(text="录入中：按下组合键，Esc 取消", fg=ORANGE)
        self.var_status.set("正在录入快捷键，Esc 取消")

        def done(combo: str) -> None:
            self.msg_queue.put(("hotkey_recorded", combo))

        def cancel(timed_out: bool) -> None:
            self.msg_queue.put(("hotkey_capture_cancel", bool(timed_out)))

        self.hotkey_recorder.start(done, cancel, timeout=25.0)

    def _clear_hotkey(self) -> None:
        self.hotkey_recorder.stop()
        self.capturing_hotkey = False
        self.var_hotkey.set("")
        self.hotkey.stop()
        self.lbl_hotkey_state.configure(text="未设置快捷键", fg=DIM)
        self._save_ui_settings()
        self.var_status.set("已清除快捷键")

    def _register_hotkey(self, quiet: bool = False) -> None:
        if self.capturing_hotkey:
            return
        hk = self.var_hotkey.get().strip()
        if not hk:
            self.hotkey.stop()
            self.lbl_hotkey_state.configure(text="未设置快捷键", fg=DIM)
            return
        ok = self.hotkey.start(hk, lambda: self.msg_queue.put(("hotkey", hk)))
        if ok:
            self.lbl_hotkey_state.configure(text=f"全局急停：{hk}", fg=DIM)
            if not quiet:
                self.var_status.set(f"已注册全局急停：{hk}")
        else:
            self.lbl_hotkey_state.configure(text=f"注册失败：{self.hotkey.error}", fg=RED)
            if not quiet:
                self.var_status.set(f"快捷键注册失败：{self.hotkey.error}")

    # ---------------------------- 进程管理 ----------------------------
    def _log_live(self, line: str) -> None:
        self.live_txt.configure(state="normal")
        self.live_txt.insert("end", line.rstrip("\n") + "\n")
        # 控制内存：行数太多裁剪前部
        try:
            n = int(self.live_txt.index("end-1c").split(".")[0])
            if n > 3000:
                self.live_txt.delete("1.0", f"{n - 2200}.0")
        except Exception:
            pass
        self.live_txt.see("end")
        self.live_txt.configure(state="disabled")

    def _set_running_ui(self, running: bool) -> None:
        self.btn_start.configure(state="disabled" if running else "normal")
        self.btn_stop.configure(state="normal" if running else "disabled")
        self.btn_next.configure(state="normal" if running else "disabled")

    def _start_run(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            messagebox.showinfo("运行中", "自动对局已在运行。", parent=self.root)
            return
        if not self._save_settings(show_dialog=False):
            return
        try:
            rounds = int(self.var_rounds.get().strip())
            max_play = float(self.var_max_play.get().strip())
            if not (0 <= rounds <= 999) or not (30 <= max_play <= 1200):
                raise ValueError("局数范围为 0~999（0 为不限），单局时限为 30~1200 秒")
        except Exception as e:
            messagebox.showerror("参数有误", str(e), parent=self.root)
            return
        try:
            if os.path.exists(STOP_NEXT_FILE):
                os.remove(STOP_NEXT_FILE)
        except OSError:
            pass
        mode = self._current_mode()
        cmd = _child_cmd("--auto-play", str(rounds), str(int(max_play)), mode)
        self._save_ui_settings()
        try:
            self.proc = subprocess.Popen(
                cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
            )
        except Exception as e:
            messagebox.showerror("启动失败", f"无法启动自动对局：{e}", parent=self.root)
            self.var_status.set(f"启动失败：{e}")
            return
        self.proc_started_at = time.time()
        self._set_running_ui(True)
        round_txt = "不限局数" if rounds == 0 else f"{rounds} 局"
        mode_label = "真人匹配" if mode == "pvp" else "训练模式"
        self.var_status.set(f"运行中 · {round_txt} · {mode_label}")
        self._log_live(f"[{time.strftime('%H:%M:%S')}] 开始运行：{round_txt}，{mode_label}，单局时限 {int(max_play)} 秒")
        self._log_live(f"[{time.strftime('%H:%M:%S')}] 进程 PID {self.proc.pid}")
        threading.Thread(target=self._reader_loop, args=(self.proc,), daemon=True).start()

    def _reader_loop(self, proc: subprocess.Popen) -> None:
        try:
            if proc.stdout is not None:
                for line in proc.stdout:
                    self.msg_queue.put(("log", line))
            rc = proc.wait()
        except Exception as e:
            self.msg_queue.put(("log", f"[{time.strftime('%H:%M:%S')}] 读取进程输出失败：{e}\n"))
            rc = -1
        self.msg_queue.put(("exit", proc, rc))

    def _poll_queue(self) -> None:
        if self._closing:
            return
        try:
            while True:
                item = self.msg_queue.get_nowait()
                kind = item[0]
                if kind == "log":
                    self._log_live(item[1])
                elif kind == "hotkey_recorded":
                    self.capturing_hotkey = False
                    try:
                        self.hotkey_recorder.stop()
                    except Exception:
                        pass
                    combo = str(item[1]).strip()
                    if combo:
                        self.var_hotkey.set(combo)
                        self._save_ui_settings()
                        self._log_live(f"[{time.strftime('%H:%M:%S')}] 快捷键已录入：{combo}\n")
                        self._register_hotkey()
                    else:
                        self._register_hotkey(quiet=True)
                elif kind == "hotkey_capture_cancel":
                    self.capturing_hotkey = False
                    try:
                        self.hotkey_recorder.stop()
                    except Exception:
                        pass
                    timed_out = bool(item[1])
                    self.lbl_hotkey_state.configure(
                        text="录入超时，已取消" if timed_out else "已取消录入", fg=ORANGE if timed_out else DIM)
                    self.var_status.set("已取消录入")
                    self._register_hotkey(quiet=True)
                elif kind == "hotkey":
                    self._emergency_stop(item[1])
                elif kind == "exit":
                    proc, rc = item[1], item[2]
                    if self.proc is proc:
                        self.proc = None
                        self._set_running_ui(False)
                        self._log_live(f"[{time.strftime('%H:%M:%S')}] 自动对局结束，退出码 {rc}")
                        self.var_status.set(f"已结束 · 退出码 {rc}")
                        self._refresh_history()
        except queue.Empty:
            pass
        self.root.after(100, self._poll_queue)

    def _kill_proc(self) -> None:
        p = self.proc
        if p is None:
            return
        if p.poll() is None:
            try:
                subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"],
                               capture_output=True, timeout=10,
                               creationflags=CREATE_NO_WINDOW)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        try:
            p.wait(timeout=3)
        except Exception:
            pass

    def _stop_process(self, *, leave: bool, reason: str, sound: bool = False) -> None:
        was_running = self.proc is not None and (self.proc.poll() is None)
        self._kill_proc()
        self.proc = None
        try:
            if os.path.exists(STOP_NEXT_FILE):
                os.remove(STOP_NEXT_FILE)
        except OSError:
            pass
        self._set_running_ui(False)
        if was_running:
            self._log_live(f"[{time.strftime('%H:%M:%S')}] {reason}：已终止自动对局")
        else:
            self._log_live(f"[{time.strftime('%H:%M:%S')}] {reason}：当前没有运行中的进程")
        self.var_status.set(f"{reason} · 已停止" + (" · 正在离场" if leave else ""))
        if leave:
            self._leave_game_async()
        if sound:
            try:
                import winsound
                winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            except Exception:
                pass
        self._save_ui_settings()

    def _leave_game_async(self) -> None:
        def run():
            try:
                subprocess.run(_child_cmd("--leave-game", "12"), cwd=ROOT,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                               encoding="utf-8", errors="replace", timeout=25,
                               creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP)
                self.msg_queue.put(("log", f"[{time.strftime('%H:%M:%S')}] 自动离场已执行\n"))
            except Exception as e:
                self.msg_queue.put(("log", f"[{time.strftime('%H:%M:%S')}] 自动离场失败：{e}\n"))
        threading.Thread(target=run, daemon=True).start()

    def _stop_clicked(self) -> None:
        self._stop_process(leave=bool(self.var_leave_estop.get()), reason="手动停止")

    def _emergency_stop(self, hotkey: str) -> None:
        try:
            self.root.deiconify()
            self.root.lift()
        except Exception:
            pass
        self._stop_process(leave=bool(self.var_leave_estop.get()),
                           reason=f"紧急停止 {hotkey}", sound=True)

    def _next_round_stop(self) -> None:
        if self.proc is None or self.proc.poll() is not None:
            messagebox.showinfo("未运行", "没有正在运行的自动对局。", parent=self.root)
            return
        try:
            os.makedirs(os.path.dirname(STOP_NEXT_FILE), exist_ok=True)
            with open(STOP_NEXT_FILE, "w", encoding="utf-8") as fp:
                fp.write(str(time.time()))
        except Exception as e:
            messagebox.showerror("设置失败", f"无法写入停止标记：{e}", parent=self.root)
            return
        self._log_live(f"[{time.strftime('%H:%M:%S')}] 已设置下一轮停止：当前局打完后结束")
        self.var_status.set("已设置下一轮停止")

    # ---------------------------- 模型测试 / 历史 ----------------------------
    def _test_model(self) -> None:
        if not self._save_settings(show_dialog=False):
            return
        self._append_live_safe(f"[{time.strftime('%H:%M:%S')}] 模型测试：请求中")
        self.var_status.set("正在测试模型连接")

        def run():
            try:
                from mcp_server import llm as lm
                conf = lm.load_conf()
                t0 = time.time()
                resp = lm.chat([{"role": "user", "content": "只回复 ok"}], conf, use_tools=False)
                ms = int((time.time() - t0) * 1000)
                txt = (resp.get("content") or resp.get("reasoning") or "").strip()[:120]
                self.msg_queue.put(("log", f"[{time.strftime('%H:%M:%S')}] 模型测试通过：{ms} ms · {conf.get('model')} · 回复：{txt}\n"))
            except Exception as e:
                self.msg_queue.put(("log", f"[{time.strftime('%H:%M:%S')}] 模型测试失败：{type(e).__name__}: {e}\n"))

        threading.Thread(target=run, daemon=True).start()

    def _append_live_safe(self, line: str) -> None:
        self.msg_queue.put(("log", line + "\n"))

    def _refresh_history(self) -> None:
        try:
            lines = []
            if os.path.exists(STATS_FILE):
                with open(STATS_FILE, "r", encoding="utf-8") as fp:
                    lines = [ln for ln in fp if ln.strip()]
            rows = []
            for ln in lines[-3:]:
                try:
                    rows.append(json.loads(ln))
                except Exception:
                    pass
            role_cn = {"warlord": "军阀", "pioneer": "拓荒者"}
            src_cn = {"llm": "模型", "rules_fallback": "规则"}
            kind_cn = {"play": "出牌", "pass": "过牌", "unknown_target": "目标未识别",
                       "lead_fallback": "领牌"}
            out = []
            if not rows:
                out.append("暂无历史记录")
            for idx, r in enumerate(rows):
                if idx:
                    out.append("")
                mode = "真人匹配" if (r.get("mode") or "train") == "pvp" else "训练模式"
                result = "胜" if r.get("win") is True else ("负" if r.get("win") is False else "结果未记录")
                role = role_cn.get(r.get("my_role"), "未知")
                winner = role_cn.get(r.get("winner"))
                if r.get("self_out"):
                    finish = "自己先出完"
                elif r.get("team_carry"):
                    finish = "队友先出完"
                elif winner:
                    finish = f"{winner}先出完"
                else:
                    finish = "结算未记录"
                claim = {"warlord": "夺权", "pass": "放弃"}.get(r.get("claim_action"), "未记录")
                out.append(f"第 {r.get('round', '?')} 局 · {mode}")
                out.append(f"{result} · 身份 {role} · {finish}")
                out.append(f"{r.get('n_actions', 0)} 手 · {r.get('elapsed', '-')} 秒 · 开局 {claim}")
                if r.get("errors"):
                    errs = []
                    for x in r.get("errors"):
                        t = str(x)
                        t = t.replace("play timeout / 未见结算", "对局超时，未见结算")
                        t = t.replace("claim fail:", "夺权失败：")
                        errs.append(t)
                    out.append("异常：" + "；".join(errs))
                evs = r.get("events") or []
                show = evs[-12:] if len(evs) > 12 else evs
                if len(evs) > len(show):
                    out.append(f"前面还有 {len(evs) - len(show)} 手")
                for e in show:
                    src = src_cn.get(e.get("src"), e.get("src") or "未知")
                    act = kind_cn.get(e.get("kind"), e.get("kind") or "动作")
                    payload = e.get("payload")
                    if isinstance(payload, list):
                        pay = " ".join(str(x) for x in payload)
                    elif payload is None:
                        pay = ""
                    else:
                        pay = str(payload)
                    why = e.get("reason") or e.get("err") or e.get("llm_err") or ""
                    for a, b in (
                        ("接口失败: TimeoutError: timed out", "模型超时，改用规则"),
                        ("接口失败:", "模型接口失败："),
                        ("LLM 工具调用无效:", "模型输出无效，改用规则："),
                        ("ValueError:", ""),
                    ):
                        why = why.replace(a, b)
                    why = why.strip()
                    ms = e.get("llm_ms")
                    fail = " · 失败" if e.get("ok") is False else ""
                    line = f"  {e.get('t', 0):>5}s  {src}  {act}"
                    if pay:
                        line += f" {pay}"
                    line += fail
                    if why:
                        line += f" · {why}"
                    if ms:
                        line += f" · {ms} ms"
                    out.append(line)
            text = "\n".join(out)
            self.hist_txt.configure(state="normal")
            self.hist_txt.delete("1.0", "end")
            self.hist_txt.insert("1.0", text)
            self.hist_txt.configure(state="disabled")
        except Exception:
            pass

    # ---------------------------- 定时刷新状态 ----------------------------
    def _tick(self) -> None:
        if self._closing:
            return
        if self.proc is not None and self.proc.poll() is None:
            el = int(time.time() - self.proc_started_at)
            mm, ss = divmod(el, 60)
            extra = " · 本轮后停止" if os.path.exists(STOP_NEXT_FILE) else ""
            self.lbl_pid.configure(text=f"PID {self.proc.pid} · 已运行 {mm:02d}:{ss:02d}{extra}", fg=GREEN)
        else:
            self.lbl_pid.configure(text="")
        self.root.after(500, self._tick)

    def _on_close(self) -> None:
        try:
            self.hotkey_recorder.stop()
        except Exception:
            pass
        if self.proc is not None and self.proc.poll() is None:
            if not messagebox.askyesno("退出", "自动对局正在运行。退出会立即停止，并按设置尝试离场。",
                                       parent=self.root):
                return
            self._closing = True
            self._stop_process(leave=bool(self.var_leave_estop.get()), reason="关闭窗口")
        else:
            self._closing = True
        self.hotkey.stop()
        self._save_ui_settings()
        try:
            self.root.destroy()
        except Exception:
            pass

    # ---------------------------- 自检 ----------------------------
    def run_selftest(self) -> None:
        self._refresh_history()
        self.root.update_idletasks()
        self.root.update()
        info = {
            "title": self.root.title(),
            "geometry": self.root.geometry(),
            "hotkey": self.var_hotkey.get(),
            "prompt_chars": len(self.prompt_txt.get("1.0", "end-1c")),
            "model": self.var_model.get(),
            "think": self.var_think.get(),
            "mode": self.var_mode.get(),
            "buttons": [self.btn_start.cget("text"), self.btn_stop.cget("text"), self.btn_next.cget("text")],
            "widgets": len(self.root.winfo_children()),
        }
        print(json.dumps(info, ensure_ascii=False))
        self.hotkey.stop()
        self.root.destroy()


def _is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _ensure_admin() -> bool:
    """点击高权限游戏窗口需要管理员权限；非管理员时自动以 UAC 提权重启自身。

    返回 True 表示当前进程已是管理员、可以继续；返回 False 表示已拉起提权实例
    （当前进程应退出）或用户取消了 UAC（已弹窗说明）。
    """
    if os.name != "nt" or _is_admin():
        return True
    if os.environ.get("HD_CC_NO_ELEVATE") == "1":
        return True
    if os.environ.get("HD_CC_ELEVATED_TRY") == "1":
        how = ("请右键「EndfieldCardAgent.exe」选择“以管理员身份运行”。"
               if getattr(sys, "frozen", False)
               else "请右键「启动AI助手.bat」选择“以管理员身份运行”。")
        ctypes.windll.user32.MessageBoxW(
            0, "启动失败：当前仍不是管理员权限。\n" + how,
            "环带斗牌 AI 控制台", 0x10)
        return False
    os.environ["HD_CC_ELEVATED_TRY"] = "1"
    if getattr(sys, "frozen", False):
        params = subprocess.list2cmdline(sys.argv[1:])
    else:
        script = os.path.abspath(__file__)
        params = subprocess.list2cmdline([script, *sys.argv[1:]])
    try:
        r = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, params, ROOT, 1)
    except Exception:
        r = 0
    if r > 32:
        return False  # 已启动管理员实例，原进程退出
    if getattr(sys, "frozen", False):
        how = ("请右键「EndfieldCardAgent.exe」选择“以管理员身份运行”，\n"
               "或在系统权限提示中点“是”。")
    else:
        how = ("请双击「启动AI助手.bat」并在 UAC 提示中点“是”，\n"
               "或右键「启动AI助手.bat」选择“以管理员身份运行”。")
    ctypes.windll.user32.MessageBoxW(
        0, "启动失败：点击游戏窗口需要管理员权限。\n" + how,
        "环带斗牌 AI 控制台", 0x10)
    return False


def main() -> int:
    if "--selftest" in sys.argv:
        app = AIConsole(selftest=True)
        app.run_selftest()
        return 0
    if not _ensure_admin():
        return 0
    app = AIConsole(selftest=False)
    app.root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
