# -*- coding: utf-8 -*-
"""Win32 全局热键（基于 RegisterHotKey，无钩子、极低开销、退出可干净注销）。"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import threading
from typing import Callable

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
MOD_NOREPEAT = 0x4000

VK_MAP: dict[str, int] = {
    **{f"F{i}": 0x70 + (i - 1) for i in range(1, 13)},
    **{chr(c): c for c in range(ord("A"), ord("Z") + 1)},
    **{str(d): 0x30 + d for d in range(10)},
}


def parse_vk(name: str) -> int | None:
    if not name:
        return None
    return VK_MAP.get(name.strip().upper())


class GlobalHotkeys:
    """后台消息线程监听多个全局热键（如 F9 穿透 / F10 重置 / F8 采图）。"""

    def __init__(self, bindings: dict[str, Callable[[], None]]):
        self.bindings = bindings
        self._thread: threading.Thread | None = None
        self._tid: int | None = None
        self._ready = threading.Event()
        self.failed_keys: list[str] = []

    def start(self) -> list[str]:
        if self._thread and self._thread.is_alive():
            return self.failed_keys
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=1.5)
        return list(self.failed_keys)

    def stop(self) -> None:
        t, tid = self._thread, self._tid
        if tid:
            try:
                u32 = ctypes.windll.user32
                u32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
                u32.PostThreadMessageW.restype = wt.BOOL
                for _ in range(10):
                    u32.PostThreadMessageW(int(tid), WM_QUIT, 0, 0)
                    if t is not None and t.is_alive():
                        t.join(timeout=0.12)
                    if t is None or not t.is_alive():
                        break
            except Exception:
                if t is not None:
                    try:
                        t.join(timeout=0.2)
                    except Exception:
                        pass
        self._thread = None
        self._tid = None

    def _run(self) -> None:
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        u32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
        u32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
        self._tid = int(k32.GetCurrentThreadId())
        msg = wt.MSG()
        try:
            u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        except Exception:
            pass
        id_to_cb: dict[int, Callable[[], None]] = {}
        self.failed_keys = []
        hid = 1
        for key_name, cb in self.bindings.items():
            vk = parse_vk(key_name)
            if vk is None:
                self.failed_keys.append(key_name)
                continue
            ok = u32.RegisterHotKey(None, hid, MOD_NOREPEAT, vk)
            if ok:
                id_to_cb[hid] = cb
                hid += 1
            else:
                self.failed_keys.append(key_name)
        self._ready.set()

        try:
            while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
                if msg.message == WM_HOTKEY:
                    cb = id_to_cb.get(int(msg.wParam))
                    if cb:
                        try:
                            cb()
                        except Exception:
                            pass
        finally:
            for k in id_to_cb:
                try:
                    u32.UnregisterHotKey(None, k)
                except Exception:
                    pass
