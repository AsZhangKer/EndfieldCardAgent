# -*- coding: utf-8 -*-
"""Windows 抓屏、游戏窗口定位与权限检测（参考 bqyw/screen.py）。"""
from __future__ import annotations

import ctypes
import sys

import mss
import numpy as np

from core.geometry import ASPECT_TOL, BASE_H, BASE_W, Layout, build_layout

try:
    import win32gui
    import win32process
    HAS_WIN32 = True
except Exception:  # pragma: no cover
    HAS_WIN32 = False

DEFAULT_TITLES = ("Endfield", "终末地")
_SELF_BLACKLIST = ("环带斗牌记牌器", "hddp-card-counter")
_BROWSER_BLACKLIST = (
    "chrome", "edge", "firefox", "brave", "opera", "vivaldi",
    "visual studio", "code", "notepad", "记事本",
    "文件资源管理器", "explorer", "program manager", "任务管理器",
) + _SELF_BLACKLIST


def enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin() -> bool:
    """以管理员权限重启自身（仅在用户主动点击时调用）。"""
    try:
        if getattr(sys, "frozen", False):
            exe = sys.executable
            params = " ".join(f'"{a}"' for a in sys.argv[1:])
        else:
            exe = sys.executable
            params = " ".join(f'"{a}"' for a in sys.argv)
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1)
        return rc > 32
    except Exception:
        return False


def is_hwnd_elevated(hwnd: int | None) -> bool | None:
    """检测目标游戏窗口进程是否处于管理员提权状态（无法确定返回 None）。"""
    if not hwnd or not HAS_WIN32:
        return None
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    TOKEN_QUERY = 0x0008
    TokenElevation = 20
    try:
        _tid, pid = win32process.GetWindowThreadProcessId(hwnd)
        hp = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not hp:
            return True  # 无权限打开通常是提权进程
        try:
            ht = ctypes.c_void_p()
            if not ctypes.windll.advapi32.OpenProcessToken(hp, TOKEN_QUERY, ctypes.byref(ht)):
                return None
            try:
                elev = ctypes.c_ulong(0)
                ret_len = ctypes.c_ulong(0)
                ok = ctypes.windll.advapi32.GetTokenInformation(
                    ht, TokenElevation, ctypes.byref(elev), ctypes.sizeof(elev), ctypes.byref(ret_len)
                )
                return bool(elev.value) if ok else None
            finally:
                ctypes.windll.kernel32.CloseHandle(ht)
        finally:
            ctypes.windll.kernel32.CloseHandle(hp)
    except Exception:
        return None


def window_client_box(hwnd: int) -> dict[str, int]:
    left, top, right, bottom = win32gui.GetClientRect(hwnd)
    px, py = win32gui.ClientToScreen(hwnd, (0, 0))
    return {"left": px, "top": py, "width": right - left, "height": bottom - top}


def is_aspect_16_9(width: int, height: int) -> bool:
    if width <= 0 or height <= 0:
        return False
    return abs(width / height - BASE_W / BASE_H) <= ASPECT_TOL


def list_candidate_windows(min_w: int = 640, min_h: int = 360) -> list[tuple[int, str, dict[str, int], bool]]:
    """枚举当前所有可见窗口（含浏览器窗口，供云游戏自定义选择）。

    返回 [(hwnd, title, client_box, is_16_9), ...]，优先排：游戏标题 > 16:9 > 面积大。
    """
    if not HAS_WIN32:
        return []
    q = [t.lower() for t in DEFAULT_TITLES]
    items = []

    def cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
            return
        title = win32gui.GetWindowText(hwnd).strip()
        if not title:
            return
        low = title.lower()
        if any(b in low for b in _SELF_BLACKLIST):
            return
        if low in ("program manager", "settings", "microsoft text input application"):
            return
        try:
            box = window_client_box(hwnd)
        except Exception:
            return
        if box["width"] < min_w or box["height"] < min_h:
            return
        ok169 = is_aspect_16_9(box["width"], box["height"])
        native_hit = any(t in low for t in q) and not any(
            b in low for b in ("chrome", "edge", "firefox", "brave", "opera", "vivaldi")
        )
        items.append((0 if native_hit else 1, 0 if ok169 else 1, -box["width"] * box["height"], hwnd, title, box, ok169))

    win32gui.EnumWindows(cb, None)
    items.sort()
    return [(hwnd, title, box, ok169) for _n, _a, _s, hwnd, title, box, ok169 in items]


def find_game_window(
    titles=DEFAULT_TITLES,
    *,
    allow_browsers: bool = False,
) -> tuple[int, str, dict[str, int]] | None:
    if not HAS_WIN32:
        return None
    q = [t.lower() for t in titles if t]
    if not q:
        return None
    bl = _SELF_BLACKLIST if allow_browsers else _BROWSER_BLACKLIST
    hits = []

    def cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        title = win32gui.GetWindowText(hwnd)
        if not title:
            return
        low = title.lower()
        if any(b in low for b in bl):
            return
        try:
            box = window_client_box(hwnd)
        except Exception:
            return
        if box["width"] < 640 or box["height"] < 360:
            return
        rank = 99
        for i, t in enumerate(q):
            if low == t:
                rank = min(rank, i)
            elif low.startswith(t):
                rank = min(rank, i + 10)
            elif t in low:
                rank = min(rank, i + 20)
        if rank == 99:
            return
        hits.append((rank, -box["width"] * box["height"], hwnd, title, box))

    win32gui.EnumWindows(cb, None)
    if not hits:
        return None
    hits.sort()
    _r, _s, hwnd, title, box = hits[0]
    return hwnd, title, box


class ScreenCapture:
    """线程本地安全抓屏封装：支持自动匹配客户端或自定义指定任意窗口（含云游戏浏览器）。"""

    def __init__(self, titles=DEFAULT_TITLES):
        self.titles = titles
        self.sct: mss.MSS | None = None
        self.hwnd: int | None = None
        self.matched_title: str = "未找到游戏窗口"
        self.last_layout: Layout | None = None
        self.custom_hwnd: int | None = None
        self.custom_keyword: str = ""
        self.using_custom: bool = False

    def set_custom_window(self, hwnd: int | None, keyword: str = "") -> None:
        """设置自定义目标窗口；传 (None, "") 恢复自动匹配原生客户端。"""
        kw = (keyword or "").strip()
        self.custom_hwnd = hwnd
        self.custom_keyword = kw
        self.using_custom = bool(hwnd or kw)
        self.hwnd = None
        self.last_layout = None

    def _ensure_sct(self) -> mss.MSS:
        if self.sct is None:
            self.sct = mss.MSS()
        return self.sct

    def close(self) -> None:
        if self.sct is not None:
            try:
                self.sct.close()
            except Exception:
                pass
            self.sct = None

    def refresh_window(self) -> tuple[int | None, str]:
        if self.using_custom:
            # 1) 优先使用用户精确点选的 HWND
            if self.custom_hwnd and HAS_WIN32 and win32gui.IsWindow(self.custom_hwnd):
                self.hwnd = self.custom_hwnd
                self.matched_title = win32gui.GetWindowText(self.custom_hwnd) or f"窗口#{self.custom_hwnd}"
                return self.hwnd, self.matched_title
            # 2) 若窗口重启导致 HWND 变化，按关键词匹配（允许浏览器窗口）
            if self.custom_keyword:
                hit = find_game_window((self.custom_keyword,), allow_browsers=True)
                if hit:
                    self.hwnd, self.matched_title, _ = hit
                    self.custom_hwnd = self.hwnd
                    return self.hwnd, self.matched_title
            self.hwnd = None
            self.matched_title = f"未找到自定义窗口：{self.custom_keyword or '已关闭'}（回退主屏）"
            return None, self.matched_title

        hit = find_game_window(self.titles, allow_browsers=False)
        if hit:
            self.hwnd, self.matched_title, _ = hit
        else:
            self.hwnd = None
            self.matched_title = "未找到游戏窗口（回退主屏）"
        return self.hwnd, self.matched_title

    def _current_box(self) -> dict[str, int]:
        if self.hwnd and HAS_WIN32 and win32gui.IsWindow(self.hwnd) and not win32gui.IsIconic(self.hwnd):
            try:
                box = window_client_box(self.hwnd)
                if box["width"] > 0 and box["height"] > 0:
                    return box
            except Exception:
                pass
        sct = self._ensure_sct()
        return sct.monitors[1]

    def grab_frame(self) -> tuple[np.ndarray, Layout]:
        if not self.hwnd or (HAS_WIN32 and not win32gui.IsWindow(self.hwnd)):
            self.refresh_window()
        box = self._current_box()
        shot = self._ensure_sct().grab(box)
        bgr = np.asarray(shot, dtype=np.uint8)[:, :, :3]
        w, h = int(box["width"]), int(box["height"])
        if self.last_layout is None or self.last_layout.width != w or self.last_layout.height != h:
            self.last_layout = build_layout(w, h)
        return bgr, self.last_layout
