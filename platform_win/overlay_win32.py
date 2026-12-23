# -*- coding: utf-8 -*-
"""Win32 悬浮窗扩展能力：
1. SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE) — 防止记牌器悬浮窗被 mss 截屏抓进去干扰识别
2. WS_EX_TRANSPARENT | WS_EX_LAYERED — 一键切换鼠标穿透
"""
from __future__ import annotations

import ctypes

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WDA_EXCLUDEFROMCAPTURE = 0x00000011


def _hwnd_of(tk_window) -> int:
    tk_window.update_idletasks()
    wid = int(tk_window.winfo_id())
    # Tkinter Toplevel/Tk 的 winfo_id 是客户区子句柄，取顶层 HWND
    parent = ctypes.windll.user32.GetParent(wid)
    return int(parent) if parent else wid


def set_exclude_from_capture(tk_window, enable: bool = True) -> bool:
    """Windows 10 2004+ / 11：让本窗口对截屏 API（含 mss）完全隐身。"""
    try:
        hwnd = _hwnd_of(tk_window)
        flag = WDA_EXCLUDEFROMCAPTURE if enable else 0
        ok = ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, flag)
        return bool(ok)
    except Exception:
        return False


def set_toolwindow(tk_window) -> None:
    """从任务栏 Alt-Tab 列表中弱化/隐藏悬浮窗。"""
    try:
        hwnd = _hwnd_of(tk_window)
        style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_TOOLWINDOW)
    except Exception:
        pass


def set_click_through(tk_window, enable: bool) -> bool:
    """开关鼠标穿透（WS_EX_TRANSPARENT）。"""
    try:
        hwnd = _hwnd_of(tk_window)
        style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if enable:
            new_style = style | WS_EX_LAYERED | WS_EX_TRANSPARENT
        else:
            new_style = (style | WS_EX_LAYERED) & ~WS_EX_TRANSPARENT
        ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)
        return True
    except Exception:
        return False
