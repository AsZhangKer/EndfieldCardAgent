# -*- coding: utf-8 -*-
"""Windows 自带 OCR 的常驻桥（Windows.Media.Ocr）。

- 启动一次 PowerShell 进程，脚本进入循环：从 stdin 读图片路径，识别后输出
  `x,y,w,h<TAB>文本` 若干行，最后一行 `<<<END>>>` 结束本次识别。
- 服务进程中可反复调用，省掉每次拉起 PowerShell 与加载 WinRT 的开销。
- 输入为 BGR numpy 帧（或路径），自动放大 scale 倍提高小字识别率，
  返回坐标已换算回原始帧像素。
"""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass

import cv2
import numpy as np

from . import paths

HERE = os.path.dirname(os.path.abspath(__file__))
WORKER_PS1 = paths.resource_path("mcp_server", "ocr_worker.ps1")
SENTINEL = "<<<END>>>"


@dataclass
class OcrLine:
    x: int
    y: int
    w: int
    h: int
    text: str

    @property
    def cx(self) -> int:
        return self.x + self.w // 2

    @property
    def cy(self) -> int:
        return self.y + self.h // 2

    def as_dict(self) -> dict:
        return {"x": self.x, "y": self.y, "w": self.w, "h": self.h,
                "cx": self.cx, "cy": self.cy, "text": self.text}


class OcrBridge:
    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None
        self._q: queue.Queue[str] = queue.Queue()
        self._lock = threading.Lock()
        self._tmp_seq = 0
        self._pid = 0

    def _start(self) -> None:
        flags = 0
        if sys.platform == "win32":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._proc = subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", WORKER_PS1],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
            errors="replace", creationflags=flags,
        )
        self._pid = self._proc.pid

        def _reader() -> None:
            proc = self._proc
            if proc is None or proc.stdout is None:
                return
            try:
                for line in proc.stdout:
                    self._q.put(line.rstrip("\r\n"))
            except Exception:
                pass
            self._q.put(SENTINEL)

        threading.Thread(target=_reader, daemon=True).start()
        # wait for READY
        deadline = time.time() + 20.0
        while time.time() < deadline:
            try:
                line = self._q.get(timeout=0.5)
            except queue.Empty:
                continue
            if line.strip() == "READY":
                return
            if line.strip() == "NO_OCR_ENGINE":
                raise RuntimeError("系统没有可用的 Windows OCR 引擎")
        raise RuntimeError("OCR 进程启动超时")

    def _ensure(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            return
        self._proc = None
        self._q = queue.Queue()
        self._start()

    def stop(self) -> None:
        p = self._proc
        self._proc = None
        if p is None:
            return
        try:
            if p.stdin:
                p.stdin.write("QUIT\n")
                p.stdin.flush()
            p.wait(timeout=2)
        except Exception:
            try:
                p.kill()
            except Exception:
                pass

    def ocr(self, img: np.ndarray | str, scale: float = 1.0, timeout: float = 20.0) -> list[OcrLine]:
        """识别一张图（BGR ndarray 或图片路径），返回带像素 bbox 的行。"""
        with self._lock:
            self._ensure()
            tmp_path = ""
            if isinstance(img, str):
                path = img
                sx = sy = 1.0
            else:
                h, w = img.shape[:2]
                if scale != 1.0:
                    img2 = cv2.resize(img, (int(w * scale), int(h * scale)),
                                      interpolation=cv2.INTER_CUBIC)
                else:
                    img2 = img
                ok, buf = cv2.imencode(".png", img2)
                if not ok:
                    return []
                self._tmp_seq += 1
                tmp_path = os.path.join(
                    tempfile.gettempdir(),
                    f"hddp_ocr_{os.getpid()}_{self._tmp_seq}.png")
                with open(tmp_path, "wb") as fp:
                    fp.write(buf.tobytes())
                path = tmp_path
                sx = 1.0 / scale
                sy = 1.0 / scale
            # drain stale
            try:
                while True:
                    self._q.get_nowait()
            except queue.Empty:
                pass
            proc = self._proc
            assert proc is not None and proc.stdin is not None
            proc.stdin.write(path + "\n")
            proc.stdin.flush()
            lines: list[OcrLine] = []
            deadline = time.time() + timeout
            while True:
                remain = max(0.05, deadline - time.time())
                try:
                    raw = self._q.get(timeout=remain)
                except queue.Empty:
                    try:
                        if self._proc is not None:
                            self._proc.kill()
                    except Exception:
                        pass
                    self._proc = None
                    raise RuntimeError("OCR 超时（进程已重启）")
                if raw == SENTINEL:
                    break
                if raw.startswith("ERR ") or raw == "<<<END>>>":
                    continue
                if "\t" not in raw:
                    continue
                box, text = raw.split("\t", 1)
                try:
                    x, y, w0, h0 = (int(v) for v in box.split(","))
                except ValueError:
                    continue
                if not isinstance(img, str):
                    x, y, w0, h0 = int(x * sx), int(y * sy), max(1, int(w0 * sx)), max(1, int(h0 * sy))
                lines.append(OcrLine(x, y, w0, h0, text.strip()))
            # 清理较旧的临时图片（PowerShell 侧可能还会短暂持有旧文件句柄）
            try:
                now = time.time()
                tdir = tempfile.gettempdir()
                for name in os.listdir(tdir):
                    if name.startswith(f"hddp_ocr_{os.getpid()}_") and name.endswith(".png"):
                        fp = os.path.join(tdir, name)
                        st = os.stat(fp)
                        if now - st.st_mtime > 20 and fp != tmp_path:
                            try:
                                os.remove(fp)
                            except OSError:
                                pass
            except Exception:
                pass
            return lines

    def find(self, text: str, img: np.ndarray | str | None = None, scale: float = 1.0,
             timeout: float = 20.0) -> list[OcrLine]:
        """在（默认最新帧）中找包含 text 的行。"""
        if img is None:
            img = get_frame()
        lines = self.ocr(img, scale=scale, timeout=timeout)
        key = text.replace(" ", "").lower()
        return [ln for ln in lines if key in ln.text.replace(" ", "").lower()]


_bridge: OcrBridge | None = None


def get_bridge() -> OcrBridge:
    global _bridge
    if _bridge is None:
        _bridge = OcrBridge()
    return _bridge


def get_frame():
    from . import winio
    return winio.capture().frame
