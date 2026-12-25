# -*- coding: utf-8 -*-
"""窗口抓屏与输入注入（服务内部直接调用，避免走 MaaEnd MCP 往返 / 落盘 PNG）。

- 抓屏：GDI BitBlt(WindowRect) -> numpy BGR 数组，毫秒级，不写磁盘。
- 输入：优先转发到 MaaEnd 的提权助手 http://127.0.0.1:47811（Endfield 以高完整性运行，
  普通权限 SendInput 会被 UIPI 丢弃）；助手不可用时退回本进程 SendInput / SetCursorPos。
- 坐标约定：对外统一使用「截图内坐标」（原点 = 窗口左上角，与抓到的帧一致）；
  真正点击前再按最新窗口位置换算成屏幕像素，窗口移动也不会点错。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import time
import urllib.request
from dataclasses import dataclass

import numpy as np

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor DPI aware
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

HELPER_URL = "http://127.0.0.1:47811"


def is_admin() -> bool:
    """当前进程是否拥有管理员（高完整性）权限。"""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False

# ---- ctypes signatures ----
user32.GetDC.restype = ctypes.c_void_p
user32.GetDC.argtypes = [ctypes.c_void_p]
user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
gdi32.CreateCompatibleBitmap.restype = ctypes.c_void_p
gdi32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
gdi32.SelectObject.restype = ctypes.c_void_p
gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
gdi32.BitBlt.restype = ctypes.c_int
gdi32.BitBlt.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, wt.DWORD]
gdi32.GetDIBits.restype = ctypes.c_int
gdi32.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.UINT, wt.UINT,
                            ctypes.c_void_p, ctypes.c_void_p, wt.UINT]
gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
gdi32.DeleteDC.argtypes = [ctypes.c_void_p]

user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.RECT)]
user32.IsIconic.argtypes = [ctypes.c_void_p]
user32.IsIconic.restype = wt.BOOL
user32.GetClientRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.RECT)]
user32.ClientToScreen.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.POINT)]
user32.GetForegroundWindow.restype = ctypes.c_void_p
user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
user32.BringWindowToTop.argtypes = [ctypes.c_void_p]
user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.SwitchToThisWindow.argtypes = [ctypes.c_void_p, wt.BOOL]
user32.keybd_event.argtypes = [wt.BYTE, wt.BYTE, wt.DWORD, ctypes.c_size_t]

SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000

ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP = 0x0008, 0x0010
MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP = 0x0020, 0x0040
KEYEVENTF_KEYUP = 0x0002

BUTTON_FLAGS = {
    "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
    "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
}


@dataclass
class WindowFrame:
    frame: np.ndarray        # BGR, shape (h, w, 3)
    left: int
    top: int
    width: int
    height: int
    hwnd: int
    is_foreground: bool

    def to_screen(self, x: float, y: float) -> tuple[int, int]:
        """截图内坐标 -> 屏幕物理像素。"""
        return int(round(self.left + x)), int(round(self.top + y))


# --------------------------------------------------------------------------
# Helper bridge
# --------------------------------------------------------------------------
def helper_alive() -> bool:
    try:
        req = urllib.request.Request(HELPER_URL + "/ping", data=b"{}",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=1.0) as r:
            return bool(json.loads(r.read().decode("utf-8")).get("ok"))
    except Exception:
        return False


def _helper(path: str, payload: dict | None = None, timeout: float = 4.0) -> dict:
    try:
        data = json.dumps(payload or {}).encode("utf-8")
        req = urllib.request.Request(HELPER_URL + path, data=data,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:
        return {"ok": False, "error": f"helper unreachable: {e}"}


# --------------------------------------------------------------------------
# Window lookup / focus
# --------------------------------------------------------------------------
def find_endfield() -> int | None:
    hwnd = user32.FindWindowW("UnityWndClass", None)
    if hwnd:
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, buf, 256)
        if "endfield" in buf.value.lower():
            return int(hwnd)
    hits: list[tuple[int, str]] = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def _cb(h, lparam):
        cls = ctypes.create_unicode_buffer(256)
        ttl = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(h, cls, 256)
        user32.GetWindowTextW(h, ttl, 256)
        if cls.value == "UnityWndClass":
            hits.append((int(h), ttl.value))
        return True

    try:
        user32.EnumWindows(WNDENUMPROC(_cb), 0)
    except Exception:
        pass
    for h, t in hits:
        if "endfield" in t.lower():
            return h
    return hits[0][0] if hits else None


def window_rects(hwnd: int) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
    wr = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(wr))
    cr = wt.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(cr))
    p = wt.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(p))
    return (wr.left, wr.top, wr.right, wr.bottom), (p.x, p.y, p.x + cr.right, p.y + cr.bottom)


def client_rect_screen(hwnd: int) -> tuple[int, int, int, int]:
    """客户区在屏幕上的矩形（不含标题栏与边框），1600×900 游戏区。"""
    cr = wt.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(cr))
    p = wt.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(p))
    return p.x, p.y, p.x + cr.right, p.y + cr.bottom


def is_foreground(hwnd: int | None = None) -> bool:
    hwnd = hwnd or find_endfield()
    return bool(hwnd and int(user32.GetForegroundWindow() or 0) == hwnd)


def focus_window(hwnd: int | None = None) -> bool:
    hwnd = hwnd or find_endfield()
    if not hwnd:
        return False
    if int(user32.GetForegroundWindow() or 0) == hwnd:
        return True
    h = _helper("/focus", {"hwnd": hwnd})
    if h.get("ok"):
        time.sleep(0.06)
        if int(user32.GetForegroundWindow() or 0) == hwnd:
            return True
    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    fg = user32.GetForegroundWindow()
    t_fg = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    t_me = kernel32.GetCurrentThreadId()
    if t_fg:
        user32.AttachThreadInput(t_me, t_fg, True)
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    if t_fg:
        user32.AttachThreadInput(t_me, t_fg, False)
    if int(user32.GetForegroundWindow() or 0) != hwnd:
        # Windows 的前台锁可能拒绝 SetForegroundWindow；模拟一次 ALT 按键后再切，
        # 仍失败则用 SwitchToThisWindow 兜底。
        try:
            user32.keybd_event(0x12, 0, 0, 0)   # ALT down
            user32.keybd_event(0x12, 0, 2, 0)   # ALT up
            user32.SetForegroundWindow(hwnd)
            if int(user32.GetForegroundWindow() or 0) != hwnd:
                user32.SwitchToThisWindow(hwnd, True)
        except Exception:
            pass
    time.sleep(0.08)
    return int(user32.GetForegroundWindow() or 0) == hwnd


# --------------------------------------------------------------------------
# Screen capture (GDI BitBlt)
# --------------------------------------------------------------------------
def grab_rect(left: int, top: int, right: int, bottom: int) -> np.ndarray:
    w, h = right - left, bottom - top
    if w <= 0 or h <= 0:
        raise ValueError(f"bad rect {(left, top, right, bottom)}")
    hdc_screen = user32.GetDC(None)
    if not hdc_screen:
        raise OSError("GetDC failed")
    hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
    hbmp = gdi32.CreateCompatibleBitmap(hdc_screen, w, h)
    old = gdi32.SelectObject(hdc_mem, hbmp)
    try:
        ok = gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc_screen, left, top, SRCCOPY | CAPTUREBLT)
        if not ok:
            raise OSError("BitBlt failed")
        bi = ctypes.create_string_buffer(40)
        ctypes.c_uint32.from_buffer(bi, 0).value = 40
        ctypes.c_int32.from_buffer(bi, 4).value = w
        ctypes.c_int32.from_buffer(bi, 8).value = -h   # top-down
        ctypes.c_uint16.from_buffer(bi, 12).value = 1
        ctypes.c_uint16.from_buffer(bi, 14).value = 32
        ctypes.c_uint32.from_buffer(bi, 16).value = 0  # BI_RGB
        buf = ctypes.create_string_buffer(w * h * 4)
        got = gdi32.GetDIBits(hdc_mem, hbmp, 0, h, buf, bi, 0)
        if got == 0:
            raise OSError("GetDIBits failed")
        bgra = np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 4)
        return bgra[:, :, :3].copy()
    finally:
        gdi32.SelectObject(hdc_mem, old)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(None, hdc_screen)


def capture(require_foreground: bool = False) -> WindowFrame:
    """抓取游戏窗口当前画面。窗口不在前台时（可选）自动拉回前台。"""
    hwnd = find_endfield()
    if not hwnd:
        raise RuntimeError("Endfield 窗口未找到（游戏没开？）")
    fg = int(user32.GetForegroundWindow() or 0) == hwnd
    if require_foreground and not fg:
        focus_window(hwnd)
        time.sleep(0.12)
        fg = int(user32.GetForegroundWindow() or 0) == hwnd
    l, t, r, b = client_rect_screen(hwnd)
    if user32.IsIconic(hwnd) or l < -10000 or t < -10000 or r - l <= 0 or b - t <= 0:
        # 窗口被最小化（GetWindowRect 返回 -32000）：恢复后再抓
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        time.sleep(0.2)
        l, t, r, b = client_rect_screen(hwnd)
        if user32.IsIconic(hwnd) or l < -10000 or r - l <= 0:
            raise RuntimeError("游戏窗口处于最小化/不可见状态，无法抓屏")
    frame = grab_rect(l, t, r, b)
    return WindowFrame(frame=frame, left=l, top=t, width=r - l, height=b - t,
                       hwnd=hwnd, is_foreground=fg)


# --------------------------------------------------------------------------
# Input injection
# --------------------------------------------------------------------------
def _send_inputs(inputs):
    n = len(inputs)
    arr = (INPUT * n)(*inputs)
    sent = user32.SendInput(n, arr, ctypes.sizeof(INPUT))
    if sent != n:
        raise OSError(f"SendInput sent {sent}/{n} (err={ctypes.get_last_error()})")


def _mouse_input(flags):
    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.mi = MOUSEINPUT(0, 0, 0, flags, 0, 0)
    return inp


def move_to(screen_x: int, screen_y: int) -> None:
    h = _helper("/move", {"x": int(screen_x), "y": int(screen_y)})
    if not h.get("ok"):
        user32.SetCursorPos(int(screen_x), int(screen_y))


def click_screen(screen_x: int, screen_y: int, button: str = "left", clicks: int = 1,
                 hold_ms: int = 35, ensure_foreground: bool = True) -> dict:
    payload = {"x": int(screen_x), "y": int(screen_y), "button": button,
               "clicks": int(clicks), "hold_ms": int(hold_ms),
               "ensure_foreground": bool(ensure_foreground)}
    h = _helper("/click", payload)
    if h.get("ok"):
        return {"ok": True, "via": "helper", "screen": [int(screen_x), int(screen_y)],
                "foreground": is_foreground()}
    if not is_admin():
        # 终末地通常以管理员（高完整性）运行；普通权限的 SendInput 会被 UIPI 静默丢弃，
        # 这里必须明确报错，否则调用方会以为点击成功而无限重试。
        return {"ok": False, "via": "local", "screen": [int(screen_x), int(screen_y)],
                "error": "点击需要管理员权限：请关闭后双击「启动AI助手.bat」并在 UAC 提示中点“是”，"
                         "或以管理员身份运行终端/控制台"}
    hwnd = find_endfield()
    if ensure_foreground:
        if hwnd and not is_foreground(hwnd):
            focus_window(hwnd)
        if hwnd and not is_foreground(hwnd):
            return {"ok": False, "via": "local", "screen": [int(screen_x), int(screen_y)],
                    "error": f"无法把游戏窗口切到前台，已取消点击 (hwnd={hwnd})；请确认游戏未最小化且未被遮挡"}
    down, up = BUTTON_FLAGS.get(button, BUTTON_FLAGS["left"])
    user32.SetCursorPos(int(screen_x), int(screen_y))
    time.sleep(0.03)
    try:
        for i in range(max(1, int(clicks))):
            _send_inputs([_mouse_input(down)])
            time.sleep(max(1, int(hold_ms)) / 1000.0)
            _send_inputs([_mouse_input(up)])
            if i + 1 < int(clicks):
                time.sleep(0.06)
    except Exception as e:
        return {"ok": False, "via": "local", "screen": [int(screen_x), int(screen_y)],
                "error": f"发送鼠标输入失败：{e}"}
    return {"ok": True, "via": "local", "screen": [int(screen_x), int(screen_y)],
            "foreground": is_foreground()}


def click_frame(frame: WindowFrame, x: float, y: float, button: str = "left",
                clicks: int = 1, ensure_foreground: bool = True) -> dict:
    """按「截图内坐标」点击，使用该帧自带的窗口位置换算。"""
    sx, sy = frame.to_screen(x, y)
    return click_screen(sx, sy, button=button, clicks=clicks,
                        ensure_foreground=ensure_foreground)


def info() -> dict:
    hwnd = find_endfield()
    if not hwnd:
        return {"ok": False, "error": "Endfield 窗口未找到"}
    wr, cr = window_rects(hwnd)
    cur = wt.POINT()
    user32.GetCursorPos(ctypes.byref(cur))
    return {
        "ok": True, "hwnd": hwnd,
        "window_rect": list(wr), "client_rect": list(cr),
        "frame_size": [cr[2] - cr[0], cr[3] - cr[1]],
        "is_foreground": is_foreground(hwnd),
        "cursor": [cur.x, cur.y],
        "screen": [user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)],
        "helper": helper_alive(),
        "admin": is_admin(),
    }
