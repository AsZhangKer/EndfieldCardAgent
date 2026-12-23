# -*- coding: utf-8 -*-
"""模板加载、归一化与相似度度量（纯 OpenCV/NumPy，无平台依赖）。

延续 bqyw/vision.py 的设计：
- 归一化到统一画布尺寸，混合墨迹 IoU 与灰度差作为相似度。
- 为保持窄字形（如 J）与宽字形（如 10 / 8）的天然区分度，使用保持宽高比的居中缩放。
- 所有路径支持中文目录（通过 numpy.fromfile + cv2.imdecode）。
"""
from __future__ import annotations

import glob
import os

import cv2
import numpy as np

from .cards import KEY_RANK, RANK_KEY, Rank

RANK_CANON = (48, 56)      # (w, h)
BADGE_CANON = (24, 32)     # (w, h)
INK_BINARY_THR = 128


def imread_gray_unicode(path: str) -> np.ndarray | None:
    if not os.path.isfile(path):
        return None
    data = np.fromfile(path, dtype=np.uint8)
    if data.size == 0:
        return None
    return cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)


def imwrite_unicode(path: str, img: np.ndarray) -> bool:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ext = os.path.splitext(path)[1] or ".png"
    ok, buf = cv2.imencode(ext, img)
    if not ok:
        return False
    buf.tofile(path)
    return True


def normalize_mask(mask: np.ndarray | None, canvas_size: tuple[int, int] = RANK_CANON) -> np.ndarray | None:
    """将二值墨迹掩码（前景=255, 背景=0）等比居中缩放至固定画布。"""
    if mask is None or mask.size == 0:
        return None
    ys, xs = np.where(mask > 0)
    if xs.size == 0:
        return None
    crop = mask[int(ys.min()):int(ys.max()) + 1, int(xs.min()):int(xs.max()) + 1]
    ch, cw = crop.shape[:2]
    tw, th = canvas_size
    if ch <= 0 or cw <= 0:
        return None
    scale = min(tw / cw, th / ch)
    nw = max(1, min(tw, int(round(cw * scale))))
    nh = max(1, min(th, int(round(ch * scale))))
    interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
    resized = cv2.resize(crop.astype(np.uint8), (nw, nh), interpolation=interp)
    out = np.zeros((th, tw), dtype=np.uint8)
    oy = (th - nh) // 2
    ox = (tw - nw) // 2
    out[oy:oy + nh, ox:ox + nw] = resized
    return out


def mask_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """容忍 1px 透视/缩放抖动的松弛 F1（类似 Chamfer IoU）与软灰度差加权，范围 0..1。"""
    ba = (a >= INK_BINARY_THR).astype(np.uint8)
    bb = (b >= INK_BINARY_THR).astype(np.uint8)
    sa = int(ba.sum())
    sb = int(bb.sum())
    if sa == 0 or sb == 0:
        return 0.0
    k = np.ones((3, 3), dtype=np.uint8)
    dba = cv2.dilate(ba, k)
    dbb = cv2.dilate(bb, k)
    prec = float((ba & dbb).sum()) / float(sa)
    rec = float((bb & dba).sum()) / float(sb)
    f1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
    diff = 1.0 - float(np.abs(a.astype(np.float32) - b.astype(np.float32)).mean()) / 255.0
    return 0.72 * f1 + 0.28 * diff


def rank_aspect(mask: np.ndarray) -> float:
    ys, xs = np.where(mask > 0)
    if ys.size == 0:
        return 0.0
    return float(xs.max() - xs.min() + 1) / float(ys.max() - ys.min() + 1)


def score_match(sample: np.ndarray, tpl: np.ndarray,
                sample_ar: float | None = None, tpl_ar: float | None = None) -> float:
    """结合归一化掩码相似度与轻微宽高比一致性惩罚。"""
    sim = mask_similarity(sample, tpl)
    if sample_ar is not None and tpl_ar is not None and max(sample_ar, tpl_ar) > 0:
        ar_ratio = min(sample_ar, tpl_ar) / max(sample_ar, tpl_ar)
        sim = 0.88 * sim + 0.12 * ar_ratio
    return sim


class TemplateSet:
    """管理手牌字形、出牌区字形与座位剩余张数徽章数字模板。"""

    def __init__(self, root_dir: str):
        self.root_dir = root_dir
        self.ranks: dict[Rank, list[tuple[np.ndarray, float]]] = {}
        self.played_ranks: dict[Rank, list[tuple[np.ndarray, float]]] = {}
        self.badge_digits: dict[int, list[tuple[np.ndarray, float]]] = {}
        self.pass_text: np.ndarray | None = None
        self._load()

    def _load_rank_dir(self, subdir: str, target: dict[Rank, list[tuple[np.ndarray, float]]]) -> None:
        folder = os.path.join(self.root_dir, subdir)
        if not os.path.isdir(folder):
            return
        for p in sorted(glob.glob(os.path.join(folder, "*.png"))):
            stem = os.path.splitext(os.path.basename(p))[0]
            # 支持 "A.png" / "A_2.png" / "10_played.png" 多变体
            key = stem.split("_", 1)[0]
            rank = KEY_RANK.get(key)
            if rank is None:
                continue
            raw = imread_gray_unicode(p)
            if raw is None or raw.size == 0:
                continue
            norm = normalize_mask(raw, RANK_CANON)
            if norm is not None:
                target.setdefault(rank, []).append((norm, rank_aspect(raw)))

    def _load_badge_dir(self, subdir: str) -> None:
        folder = os.path.join(self.root_dir, subdir)
        if not os.path.isdir(folder):
            return
        for p in sorted(glob.glob(os.path.join(folder, "*.png"))):
            stem = os.path.splitext(os.path.basename(p))[0]
            key = stem.split("_", 1)[0]
            if not key.isdigit() or len(key) != 1:
                continue
            raw = imread_gray_unicode(p)
            if raw is None or raw.size == 0:
                continue
            norm = normalize_mask(raw, BADGE_CANON)
            if norm is not None:
                self.badge_digits.setdefault(int(key), []).append((norm, rank_aspect(raw)))

    def _load(self) -> None:
        self._load_rank_dir("ranks", self.ranks)
        self._load_rank_dir("played_ranks", self.played_ranks)
        self._load_badge_dir("badge_digits")
        pass_path = os.path.join(self.root_dir, "pass_text.png")
        self.pass_text = imread_gray_unicode(pass_path)

    def missing(self) -> dict[str, list[str]]:
        """返回缺失模板列表（用于自检和设置界面提示）。"""
        std_ranks = [r for r in Rank if r not in (Rank.BIG_JOKER, Rank.SMALL_JOKER)]
        return {
            "ranks": [RANK_KEY[r] for r in std_ranks if r not in self.ranks],
            "played_ranks": [RANK_KEY[r] for r in std_ranks if r not in self.played_ranks],
            "badge_digits": [str(d) for d in range(10) if d not in self.badge_digits],
        }

    def match_rank(self, mask: np.ndarray, *, prefer_played: bool = False,
                   min_score: float = 0.62) -> tuple[Rank | None, float]:
        norm = normalize_mask(mask, RANK_CANON)
        if norm is None:
            return None, 0.0
        sar = rank_aspect(mask)

        # 组装候选池：出牌区存在该点数专属透视模板时优先用专属模板，缺失点数才回退到手牌模板
        candidates: dict[Rank, list[tuple[np.ndarray, float]]] = {}
        if prefer_played:
            for r in set(self.ranks) | set(self.played_ranks):
                if r in self.played_ranks:
                    candidates[r] = list(self.played_ranks[r])
                else:
                    candidates[r] = list(self.ranks[r])
        else:
            candidates = {r: list(items) for r, items in self.ranks.items()}
        if not candidates:
            return None, 0.0

        best_rank: Rank | None = None
        best_score = -1.0
        for r, items in candidates.items():
            # JOKER 通过竖排几何与颜色判定，不与普通字形抢匹配
            if r in (Rank.BIG_JOKER, Rank.SMALL_JOKER):
                continue
            for tpl, tar in items:
                sc = score_match(norm, tpl, sar, tar)
                if sc > best_score:
                    best_score = sc
                    best_rank = r
        if best_rank is None or best_score < min_score:
            return None, max(0.0, best_score)
        return best_rank, best_score

    def match_badge_digit(self, mask: np.ndarray, min_score: float = 0.58) -> tuple[int | None, float]:
        norm = normalize_mask(mask, BADGE_CANON)
        if norm is None or not self.badge_digits:
            return None, 0.0
        sar = rank_aspect(mask)
        best_d: int | None = None
        best_score = -1.0
        for d, items in self.badge_digits.items():
            for tpl, tar in items:
                sc = score_match(norm, tpl, sar, tar)
                if sc > best_score:
                    best_score = sc
                    best_d = d
        if best_d is None or best_score < min_score:
            return None, max(0.0, best_score)
        return best_d, best_score

    def match_pass_text(self, roi_bgr: np.ndarray, scale: float = 1.0,
                        min_score: float = 0.72) -> tuple[bool, float]:
        """用归一化互相关检测对手「放弃」胶囊中的高亮白字（过滤淡出残留动画）。"""
        if self.pass_text is None or roi_bgr is None or roi_bgr.size == 0:
            return False, 0.0
        gray = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2GRAY) if roi_bgr.ndim == 3 else roi_bgr
        # 淡出动画时最高亮度仅 ~134，真实激活时达到 255
        if int(gray.max()) < 200:
            return False, 0.0
        tpl = self.pass_text
        if abs(scale - 1.0) > 0.01:
            tw = max(8, int(round(tpl.shape[1] * scale)))
            th = max(6, int(round(tpl.shape[0] * scale)))
            tpl = cv2.resize(tpl, (tw, th), interpolation=cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR)
        if gray.shape[0] < tpl.shape[0] or gray.shape[1] < tpl.shape[1]:
            return False, 0.0
        res = cv2.matchTemplate(gray, tpl, cv2.TM_CCOEFF_NORMED)
        score = float(res.max())
        return (score >= min_score), score
