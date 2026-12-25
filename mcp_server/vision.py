# -*- coding: utf-8 -*-
"""像素级实时监视 + 牌面识别（1600×900 客户区，实测标定）。

设计：不靠 AI 看大图。每个回合只对若干「固定小区域」做颜色/白像素统计，
得到阶段、轮次、可点按钮、手牌槽位与点数；全部毫秒级完成。

固定监视点（1600×900 坐标，窗口尺寸变化时按比例缩放）：
  BL 区 (150..470, 808..862)   左下「不出/放弃」按钮：深灰=可出牌；橙色=无牌可出(放弃)
  BR 区 (1180..1595,795..865)  右下按钮：橄榄黄=出牌；绿色=夺权
  中央提示 (650..950,675..698) 黄色下划线 = 「无牌可出」提示条
  黄标左 (507..597,313..341)   「抢夺上位」=左边/起始玩家已亮标
  黄标右 (1003..1093,313..341) 「夺权」=右边玩家已亮标
  起始高亮 L/R/M 名牌区       黄色像素 >8000 = 起始夺权玩家
  顶牌区 (600..1100,35..185)  白像素 >3000 = 已发牌；>17000 = 底牌已翻开进入出牌
  说明横幅 (100..1500,230..430) 亮白占比 >0.22 = 夺权说明条
  身份徽章 L(281..333,495..548) R(1267..1319,495..548) M(730..782,705..758)
"""
from __future__ import annotations

import os

import cv2
import numpy as np

from . import paths, rules  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = paths.app_dir()
TEMPLATE_DIR = paths.resource_path("templates")

BASE_W, BASE_H = 1600, 900

_tpl_set = None


def get_tpl():
    global _tpl_set
    if _tpl_set is None:
        from core.templates import TemplateSet
        _tpl_set = TemplateSet(TEMPLATE_DIR)
    return _tpl_set


# --------------------------------------------------------------------------
# 小区域工具
# --------------------------------------------------------------------------
def _roi(img: np.ndarray, box, w: int, h: int) -> np.ndarray:
    x1, y1, x2, y2 = box
    sx, sy = w / BASE_W, h / BASE_H
    return img[int(y1 * sy):int(y2 * sy), int(x1 * sx):int(x2 * sx)]


def _hsv_mask_frac(roi_bgr: np.ndarray, lo_h: int, hi_h: int, min_s: int,
                   v_lo: int = 0, v_hi: int = 256) -> float:
    if roi_bgr.size == 0:
        return 0.0
    hsv = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2HSV)
    h = hsv[:, :, 0].astype(np.int16)
    s = hsv[:, :, 1]
    v = hsv[:, :, 2]
    m = (h >= lo_h) & (h <= hi_h) & (s > min_s) & (v >= v_lo) & (v < v_hi)
    return float(m.mean())


def _yellow_count(roi_bgr: np.ndarray) -> int:
    if roi_bgr.size == 0:
        return 0
    hsv = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2HSV)
    h = hsv[:, :, 0].astype(np.int16)
    m = (h >= 18) & (h <= 35) & (hsv[:, :, 1] > 140) & (hsv[:, :, 2] > 140)
    return int(m.sum())


def _white_count(roi_bgr: np.ndarray, thr: int = 205) -> int:
    if roi_bgr.size == 0:
        return 0
    return int((roi_bgr.min(axis=2) > thr).sum())


# --------------------------------------------------------------------------
# 固定像素探针
# --------------------------------------------------------------------------
def probe(frame: np.ndarray) -> dict:
    h, w = frame.shape[:2]
    f: dict = {"w": w, "h": h}

    bl = _roi(frame, (60, 790, 470, 865), w, h)
    br = _roi(frame, (1180, 795, 1595, 865), w, h)
    f["dark_bl"] = _hsv_mask_frac(bl, 0, 180, 0, 35, 76) if False else 0.0
    # 深灰无饱和：直接看 BGR 三通道接近且 35..75
    if bl.size:
        v = bl.max(axis=2)
        mn = bl.min(axis=2)
        m = (v >= 35) & (v <= 80) & ((v - int(1) * mn) < 18)
        f["dark_bl"] = float(m.mean())
    f["orange_bl"] = _hsv_mask_frac(bl, 3, 17, 150, 150, 256)
    f["green_br"] = _hsv_mask_frac(br, 40, 85, 60, 60, 256)
    f["olive_br"] = _hsv_mask_frac(br, 18, 40, 70, 60, 190)

    f["prompt_y"] = _yellow_count(_roi(frame, (650, 675, 950, 698), w, h))
    f["pill_l"] = _yellow_count(_roi(frame, (507, 313, 597, 341), w, h))
    f["pill_r"] = _yellow_count(_roi(frame, (1003, 313, 1093, 341), w, h))
    f["hi_l"] = _yellow_count(_roi(frame, (150, 380, 620, 550), w, h))
    f["hi_r"] = _yellow_count(_roi(frame, (1000, 380, 1500, 550), w, h))
    f["hi_m"] = _yellow_count(_roi(frame, (580, 600, 1020, 780), w, h))

    # 说明横幅：亮白低饱和占比
    bn = _roi(frame, (100, 230, 1500, 430), w, h)
    if bn.size:
        hsv = cv2.cvtColor(bn, cv2.COLOR_BGR2HSV)
        m = (hsv[:, :, 2] > 170) & (hsv[:, :, 1] < 80)
        f["banner"] = float(m.mean())
    else:
        f["banner"] = 0.0

    f["top_w"] = _white_count(_roi(frame, (600, 35, 1100, 185), w, h))
    # 场景暗度：牌桌/夺权/结算都是暗场景（V 均值 30~100），活动/匹配/确认等彩色页 >120
    f["v_mean"] = float(frame.max(axis=2).mean())

    # 身份徽章颜色（绿=军阀，黄锤=拓荒者）
    for key, box in (("badge_l", (281, 495, 333, 548)),
                     ("badge_r", (1267, 495, 1319, 548)),
                     ("badge_m", (730, 705, 782, 758))):
        roi = _roi(frame, box, w, h)
        g = _hsv_mask_frac(roi, 45, 85, 90, 70, 256)
        y = _hsv_mask_frac(roi, 18, 32, 140, 140, 256)
        f[key] = "warlord" if g > 0.35 else ("pioneer" if y > 0.35 else None)

    return f


# --------------------------------------------------------------------------
# 手牌槽位、选中、点数识别
# --------------------------------------------------------------------------
def hand_slots(frame: np.ndarray, prompt: bool = False) -> list[dict]:
    """检测底部手牌槽位（适配张数变化居中、选中上移、提示条遮挡、末牌整张露出）。

    用 y=660..700 的底部空白带做列白占比：这段没有点数字形/花色，只有牌底白与
    牌间暗缝，因此缝隙稳定可切；选中上移的牌底边约 y=687，仍保留约 70% 白列。
    """
    h, w = frame.shape[:2]
    sy = h / BASE_H
    sx = w / BASE_W
    y0, y1 = int(552 * sy), int(745 * sy)
    x0, x1 = int(250 * sx), int(1400 * sx)
    band = frame[y0:y1, x0:x1]
    white = band.min(axis=2) > 205
    col_a = white[int(132 * sy):int(148 * sy)].mean(axis=0) > 0.5   # 底部空白带 y≈684..700
    col_b = white[int(4 * sy):int(16 * sy)].mean(axis=0) > 0.5       # 选中抬升带 y≈556..568
    mask = col_a | col_b
    runs = []
    s = None
    for x in range(mask.shape[0]):
        if mask[x] and s is None:
            s = x
        elif not mask[x] and s is not None:
            runs.append([s, x - 1])
            s = None
    if s is not None:
        runs.append([s, mask.shape[0] - 1])
    merged = []
    for a, b in runs:
        if merged and a - merged[-1][1] <= max(2, int(2 * sx)):
            merged[-1][1] = b
        else:
            merged.append([a, b])
    # 末牌右侧整张露出的插画/花色会把白列撕开，把宽度很小的碎块并回旁边
    out = []
    narrow = max(20, int(28 * sx))
    for a, b in merged:
        if (b - a + 1) < narrow and out and a - out[-1][1] <= int(26 * sx):
            out[-1][1] = b
        else:
            out.append([a, b])
    if len(out) > 1 and (out[0][1] - out[0][0] + 1) < narrow:
        out[1][0] = out[0][0]
        out.pop(0)
    # 过滤远离手牌主体的窄白块（右侧提示条/界面图标，如 x≈1376 w=23）
    filtered = []
    for a, b in out:
        ww = b - a + 1
        near = any((a - fb <= int(24 * sx) and a >= fa) or (fa - b <= int(24 * sx) and b <= fb)
                   for fa, fb in out if (fa, fb) != (a, b))
        if ww < int(30 * sx) and not near:
            continue
        filtered.append([a, b])
    out = filtered
    slots = []
    for a, b in out:
        if b - a + 1 < int(20 * sx):
            continue
        ga, gb = a + x0, b + x0
        # 卡顶 y：要求横向整段白占比高（过滤计时器白色数字）
        xa = ga + max(2, int(3 * sx))
        xb = min(ga + max(8, int(14 * sx)), gb)
        strip = frame[int(548 * sy):int(660 * sy), xa:xb]
        wm = strip.min(axis=2) > 205
        row_frac = wm.mean(axis=1) if wm.size else np.zeros(1)
        top_idx = np.where(row_frac >= 0.85)[0]
        top = int(top_idx[0] + int(548 * sy)) if len(top_idx) else -1
        slots.append({"x1": int(ga), "x2": int(gb), "top": top,
                      "selected": bool(top > 0 and top < int(566 * sy))})
    # 残局 1~2 张：整卡露出，底部空白带会被大花色切割；改用全高列投影分卡
    if len(slots) <= 2:
        col = white.mean(axis=0)
        broad = col > 0.25
        rr = []
        stt = None
        for x in range(len(broad)):
            if broad[x] and stt is None:
                stt = x
            elif not broad[x] and stt is not None:
                rr.append([stt, x - 1])
                stt = None
        if stt is not None:
            rr.append([stt, len(broad) - 1])
        mg = []
        for a, b in rr:
            if mg and a - mg[-1][1] <= max(4, int(5 * sx)):
                mg[-1][1] = b
            else:
                mg.append([a, b])
        full = []
        for a, b in mg:
            ga, gb = a + x0, b + x0
            ww = gb - ga + 1
            if int(45 * sx) <= ww <= int(105 * sx):
                full.append((ga, gb))
            elif int(105 * sx) < ww <= int(190 * sx):
                # 两张完整卡连成一块：在中心 ±12px 找列白占比最低处（卡缝）切成两张
                mid = (ga + gb) // 2
                lo = max(ga + int(30 * sx), mid - int(12 * sx))
                hi = min(gb - int(30 * sx), mid + int(12 * sx))
                cut = mid
                bestv = 999.0
                for xx in range(lo, hi + 1):
                    v = float(col[max(0, xx - x0)])
                    if v < bestv:
                        bestv, cut = v, xx
                full.append((ga, cut + int(2 * sx)))
                full.append((cut - int(12 * sx), gb))
        if full and (len(slots) < len(full) or any(s["x2"] - s["x1"] < int(45 * sx) for s in slots)):
            fs = []
            for ga, gb in full:
                xa = ga + max(2, int(3 * sx))
                xb = min(ga + max(8, int(14 * sx)), gb)
                strip = frame[int(548 * sy):int(660 * sy), xa:xb]
                wm = strip.min(axis=2) > 205
                row_frac = wm.mean(axis=1) if wm.size else np.zeros(1)
                ti = np.where(row_frac >= 0.85)[0]
                top = int(ti[0] + int(548 * sy)) if len(ti) else -1
                fs.append({"x1": int(ga), "x2": int(gb), "top": top,
                           "selected": bool(top > 0 and top < int(566 * sy))})
            slots = fs
    return slots


def _match_glyph(frame, slot: dict, sy: float, max_w: int | None = None):
    """从手牌槽左上露出区域提取字形并识别点数。返回 (rank|None, score)。"""
    tpl = get_tpl()
    top = slot["top"]
    if top < 0:
        return None, 0.0
    sx = frame.shape[1] / BASE_W
    x1 = slot["x1"]
    wlim = int(max_w) if max_w else int(44 * sx)
    x2 = min(frame.shape[1], x1 + max(int(24 * sx), wlim))
    y1 = top + int(4 * sy)
    y2 = top + int(44 * sy)
    crop = frame[y1:y2, x1:x2]
    if crop.size == 0:
        return None, 0.0
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    ink = np.where(gray < 200, 255, 0).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(ink, 8)
    cw, ch = ink.shape[1], ink.shape[0]
    keep = np.zeros_like(ink)
    comps = []
    for j in range(1, n):
        x, y, c_w, c_h, area = (int(stats[j, 0]), int(stats[j, 1]),
                                int(stats[j, 2]), int(stats[j, 3]), int(stats[j, 4]))
        if area < 12 or c_w < 4 or c_h < 8:
            continue  # 细碎边线/噪点
        if (x <= 0 or x + c_w >= cw - 1) and c_w <= 6:
            continue  # 邻牌/边框的贴边细线（王字母宽 9~15 不受影响）
        keep[lab == j] = 255
        comps.append((x, y, c_w, c_h, area))
    if not comps:
        return None, 0.0

    # 竖排 JOKER：整卡高左侧字母串（J/O/K/E/R 等 >=4 个纵叠小字母，高 7~26 滤掉边框碎条）
    tall_w = min(int(40 * sx), max(int(24 * sx), wlim))
    tall = frame[top + int(1 * sy):min(frame.shape[0], top + int(112 * sy)), x1:x1 + tall_w]
    if tall.size:
        inkT, labT, csT = _comp_boxes(tall)
        letters = [c for c in csT if c[4] >= 25 and 4 <= c[2] <= 22 and 7 <= c[3] <= 26
                   and c[0] >= 2 and c[1] >= 1]
        if len(letters) >= 4:
            letters.sort(key=lambda c: c[1])
            stacked = sum(1 for a, b in zip(letters, letters[1:])
                          if b[1] <= a[1] + a[3] + int(9 * sy))
            span_w = max(c[0] + c[2] for c in letters) - min(c[0] for c in letters)
            vspan = letters[-1][1] + letters[-1][3] - letters[0][1]
            if stacked >= len(letters) - 1 and span_w <= int(30 * sx) and vspan >= int(68 * sy):
                b = tall[:, :, 0].astype(int)
                r_ = tall[:, :, 2].astype(int)
                is_red = float((r_ - b)[inkT > 0].mean()) > 15
                return (rules.BJ if is_red else rules.SJ), 0.9
    # 备用：牌顶 40px 内出现上下叠放的 >=2 个窄连通域（J + O）
    if len(comps) >= 2:
        comps_y = sorted(comps, key=lambda c: c[1])
        c0, c1 = comps_y[0], comps_y[1]
        stacked2 = c1[1] >= c0[1] + c0[3] - 2
        span_w2 = max(c[0] + c[2] for c in comps) - min(c[0] for c in comps)
        if stacked2 and span_w2 <= int(26 * sx):
            b = crop[:, :, 0].astype(int)
            r_ = crop[:, :, 2].astype(int)
            is_red = float((r_ - b)[keep > 0].mean()) > 15
            return (rules.BJ if is_red else rules.SJ), 0.9

    ys, xs = np.where(keep > 0)
    bw, bh = int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)
    mask = keep[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    rank, score = tpl.match_rank(mask)
    if rank is not None and bh <= int(40 * sy):
        # 残局 1~2 张整卡字样更大（字形高 ~37px），模板比例略变，阈值放宽
        need = 0.72 if bh >= int(30 * sy) else 0.82
        if score >= need:
            return int(rank), float(score)
    return None, float(score)


def recognize_hand(frame: np.ndarray, slots: list[dict] | None = None) -> tuple[list[int | None], list[dict]]:
    h, w = frame.shape[:2]
    sy = h / BASE_H
    if slots is None:
        slots = hand_slots(frame)
    ranks: list[int | None] = []
    out = []
    sx = w / BASE_W
    for idx, s in enumerate(slots):
        # 用槽位自身可见宽度裁切：用槽间距(如44)会把下一张牌的竖边框吃进来，污染字形
        own_w = s["x2"] - s["x1"] + 1
        mw = max(int(24 * sx), min(int(44 * sx), own_w))
        r, sc = _match_glyph(frame, s, sy, max_w=mw)
        s2 = dict(s)
        s2["rank"] = r
        s2["score"] = round(sc, 3)
        ranks.append(r)
        out.append(s2)
    return ranks, out


# --------------------------------------------------------------------------
# 阶段判定
# --------------------------------------------------------------------------
def classify(f: dict, n_slots: int) -> dict:
    """由像素特征 + 手牌槽数判定阶段与轮次。"""
    phase = "menu"
    my_turn = False
    can_play = None
    claim = {"my_turn": False, "pill_left": bool(f["pill_l"] > 800),
             "pill_right": bool(f["pill_r"] > 800), "explain": bool(f["banner"] > 0.22)}

    table_like = f.get("v_mean", 255.0) < 115.0
    hi_vals = {"left": f["hi_l"], "right": f["hi_r"], "me": f["hi_m"]}
    hi_max_seat = max(hi_vals, key=lambda k: hi_vals[k])
    hi_others = [v for k, v in hi_vals.items() if k != hi_max_seat]
    start_ok = (hi_vals[hi_max_seat] > 9000 and max(hi_others) < 4500)
    start_highlight = hi_max_seat if (table_like and start_ok) else None

    if table_like and f["top_w"] > 3000:
        if f["top_w"] > 17000:
            # 关键：playing 不限手牌槽位数——剩 1~2 张时槽位少，之前会误判成 menu
            phase = "playing"
            if f["olive_br"] > 0.30:
                my_turn = True
                can_play = not (f["orange_bl"] > 0.30 or f["prompt_y"] > 500)
            else:
                my_turn = False
        else:
            # 夺权阶段（顶牌尚未翻开）
            phase = "claim"
            if f["green_br"] > 0.10 or (f["dark_bl"] > 0.30 and f["olive_br"] < 0.30):
                my_turn = True
                claim["my_turn"] = True
            if claim["explain"]:
                phase = "claim_explain"
            elif not my_turn and (claim["pill_left"] or claim["pill_right"]):
                phase = "claim_wait"
    elif table_like and f["top_w"] <= 3000 and start_highlight and n_slots <= 2:
        # 选起始夺权玩家：高亮大名牌可能在手牌带边缘切出 1 个伪槽，不能要求 n_slots==0
        phase = "start_select"
    elif table_like and n_slots >= 3 and f["top_w"] <= 3000:
        phase = "dealing"
    else:
        phase = "menu"
        # 结算/过渡画面
        if f["top_w"] == 0 and f["olive_br"] < 0.10:
            phase = "transition"

    return {
        "phase": phase,
        "my_turn": my_turn,
        "can_play": can_play,
        "claim": claim,
        "start_highlight": start_highlight,
        "roles": {"left": f["badge_l"], "right": f["badge_r"], "me": f["badge_m"]},
    }


def _comp_boxes(crop: np.ndarray, thr: int = 190):
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    ink = np.where(gray < thr, 255, 0).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink, 8)
    cs = []
    for j in range(1, n):
        x, y, w, h, a = (int(st[j, 0]), int(st[j, 1]), int(st[j, 2]),
                         int(st[j, 3]), int(st[j, 4]))
        cs.append((x, y, w, h, a, j))
    return ink, lab, cs


def _read_zone_slot(img: np.ndarray, xl: int, xr: int, ytop: int, band_h: int):
    """读一张已打出的牌（左上点数 / 竖排 JOKER）。返回 rank int 或 None。"""
    tpl = get_tpl()
    sx = img.shape[1] / BASE_W
    # 1) 竖排 JOKER：窄条内多枚小字母纵叠（点数块+花色只有 1~2 块且花色宽大）
    wfull = min(24, xr - xl)
    cropf = img[max(0, ytop):min(img.shape[0], ytop + 74), xl:xl + wfull]
    inkf, labf, cf = _comp_boxes(cropf)
    letters = [c for c in cf if 5 <= c[2] <= 16 and 8 <= c[3] <= 18 and c[4] >= 25
               and c[0] >= 2 and c[1] >= 1]
    if len(letters) >= 3:
        letters.sort(key=lambda c: c[1])
        stacked = all(b[1] >= a[1] + a[3] - 4 for a, b in zip(letters, letters[1:]))
        span_w = max(c[0] + c[2] for c in letters) - min(c[0] for c in letters)
        vspan = letters[-1][1] + letters[-1][3] - letters[0][1]
        if stacked and span_w <= 22 * sx and vspan >= 40:
            b = cropf[:, :, 0].astype(int)
            r_ = cropf[:, :, 2].astype(int)
            red = float((r_ - b)[inkf > 0].mean()) > 15
            return rules.BJ if red else rules.SJ
    # 2) 普通点数：卡顶 27px 高字形带；过滤边框/花色大块/贴边碎条
    cw = min(32, xr - xl)
    crop = img[max(0, ytop - 1):min(img.shape[0], ytop + 27), xl:xl + cw]
    if crop.size == 0:
        return None
    ink, lab, cc = _comp_boxes(crop)
    keep = np.zeros_like(ink)
    cw_ = ink.shape[1]
    kept = []
    for x, y, w, h, a, j in cc:
        if a < 25 or w < 4 or w > 24 or h < 10 or h > 28:
            continue
        if (x <= 1 or x + w >= cw_ - 1) and w <= 6:
            continue  # 卡边竖线（左/右贴边窄条）
        keep[lab == j] = 255
        kept.append((a, x, y, w, h, j))
    ys, xs = np.where(keep > 0)
    if len(xs) == 0:
        return None
    m = keep[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    r, sc = tpl.match_rank(m, prefer_played=True, min_score=0.30)
    if r is not None and sc >= 0.80:
        return int(r)
    # 合并框被相邻卡竖边/杂块撑坏时，用面积最大的单个字形块再匹配（如红色 7）
    if len(kept) > 1:
        kept.sort(key=lambda c: c[0], reverse=True)
        for a, x, y, w, h, j in kept[:3]:
            if a < 70 or w < 6:
                continue
            mc = (lab[y:y + h, x:x + w] == j).astype(np.uint8) * 255
            r2, sc2 = tpl.match_rank(mc, prefer_played=True, min_score=0.30)
            if r2 is not None and sc2 >= 0.66:
                return int(r2)
    return None


def read_zones(frame: np.ndarray) -> dict:
    """识别牌桌左右出牌区（多行/不规则）：{'left':{'cards':[..],'pass':bool}, 'right':{...}}。

    在中央大区域里按“横白行带 → 行内列段 → 按段中心分左右座位”切牌；
    每张牌用左上点数（或竖排王）识别。放弃胶囊用白字/亮像素占比判定。
    """
    h, w = frame.shape[:2]
    sx, sy = w / BASE_W, h / BASE_H
    x0, y0 = int(430 * sx), int(180 * sy)
    x1, y1 = int(1240 * sx), int(470 * sy)
    reg = frame[y0:y1, x0:x1]
    white = reg.min(axis=2) > 205
    res = {"left": {"cards": [], "pass": False},
           "right": {"cards": [], "pass": False}}
    # 放弃胶囊（左右分区统计白字）
    def side_stats(ax1, ax2):
        sub = white[:, int((ax1 - 430) * sx):int((ax2 - 430) * sx)]
        subc = reg[:, int((ax1 - 430) * sx):int((ax2 - 430) * sx)]
        wc = int(sub.sum())
        bc = int(((subc.max(axis=2) > 170) & (subc.min(axis=2) > 120)).sum())
        return wc, bc
    for seat, (ax1, ax2) in (("left", (430, 800)), ("right", (800, 1240))):
        wc, bc = side_stats(ax1, ax2)
        if 80 <= wc < 700 and bc >= 250:
            res[seat]["pass"] = True

    rowcnt = white.sum(axis=1)
    row_thr = max(10, int(18 * sx))
    bands = []
    s = None
    for y in range(len(rowcnt)):
        on = rowcnt[y] > row_thr
        if on and s is None:
            s = y
        elif not on and s is not None:
            bands.append((s, y - 1))
            s = None
    if s is not None:
        bands.append((s, len(rowcnt) - 1))
    # 纵向小缝合并（同一行带被图案打断）
    merged_b = []
    for a, b in bands:
        if merged_b and a - merged_b[-1][1] <= max(2, int(3 * sy)):
            merged_b[-1][1] = b
        else:
            merged_b.append([a, b])
    for by1, by2 in merged_b:
        bh = by2 - by1 + 1
        # 真实出牌行带高度≈73px（含多行换行）；过滤界面白块（<55 或 >95）
        if bh < int(55 * sy) or bh > int(95 * sy):
            continue
        col = white[by1:by2 + 1].mean(axis=0)
        thr = 0.15
        runs = []
        s = None
        for x in range(len(col)):
            if col[x] > thr and s is None:
                s = x
            elif col[x] <= thr and s is not None:
                runs.append([s, x - 1])
                s = None
        if s is not None:
            runs.append([s, len(col) - 1])
        merged = []
        for a, b in runs:
            if merged and a - merged[-1][1] <= max(5, int(6 * sx)):
                merged[-1][1] = b
            else:
                merged.append([a, b])
        for a, b in merged:
            rw = b - a + 1
            if rw < int(52 * sx):
                continue
            ax1, ax2 = a + x0, b + x0
            seat = "left" if (ax1 + ax2) / 2 < 800 * sx else "right"
            n = max(1, int(round((rw - 72 * sx) / (29.6 * sx))) + 1)
            # 防止缝隙噪声把张数估多：每张至少 20px 步进
            while n > 1 and (rw - 72 * sx) / (n - 1) < 22 * sx:
                n -= 1
            p = (rw - 72 * sx) / (n - 1) if n > 1 else 72 * sx
            ytop = by1 + y0

            def read_row(off):
                out = []
                for k in range(n):
                    xl = int(round(ax1 + k * p)) + off
                    xr = int(round(xl + (72 * sx if k == n - 1 else p)))
                    rk = _read_zone_slot(frame, xl, xr, ytop, bh)
                    if rk is None:
                        for d2 in (-4, 4, -8, 8):
                            rk = _read_zone_slot(frame, max(0, xl + d2), xr + d2, ytop, bh)
                            if rk is not None:
                                break
                    out.append(rk)
                return out

            cards_row = read_row(0)
            # 整行微移重读：取“全识别且构成合法牌型”的版本（治 10 被读成 Q / 对子出 ?）
            if any(c is None for c in cards_row) or rules.classify(cards_row) is None:
                best = cards_row
                best_score = (sum(c is not None for c in cards_row),
                             1 if (all(c is not None for c in cards_row) and
                                   rules.classify(cards_row) is not None) else 0)
                for off in (-6, -4, -2, 2, 4, 6, -8, 8):
                    cand = read_row(off)
                    ok_combo = (all(c is not None for c in cand) and rules.classify(cand) is not None)
                    sc = (sum(c is not None for c in cand), 1 if ok_combo else 0)
                    if sc > best_score:
                        best, best_score = cand, sc
                    if ok_combo:
                        break
                cards_row = best
            res[seat]["cards"].extend(cards_row)
    return res


def analyze_fast(frame: np.ndarray) -> dict:
    """快速单帧分析（≈几毫秒）：阶段、按钮、手牌槽位与点数。

    只在暗场景牌桌阶段才做手牌切槽与点数识别；首页/活动页/亮色菜单一律不读手牌。
    """
    f = probe(frame)
    table_like = f.get("v_mean", 255.0) < 115.0
    slots = hand_slots(frame, prompt=f["prompt_y"] > 500) if table_like else []
    st = classify(f, len(slots))
    if st["phase"] in ("menu", "transition", "start_select"):
        ranks, slots_out = [], []   # 非牌桌手牌阶段：不做手牌识别
    else:
        ranks, slots_out = recognize_hand(frame, slots) if slots else ([], [])
    st["features"] = {k: (round(v, 3) if isinstance(v, float) else v) for k, v in f.items()}
    st["hand"] = [rules.LABEL[r] if r else "?" for r in ranks]
    st["hand_ranks"] = ranks
    st["slots"] = slots_out
    st["n_hand"] = len(slots_out)
    if st["phase"] in ("playing", "claim", "claim_wait", "claim_explain"):
        # 仅牌桌阶段读中央出牌区（多行/不规则）
        try:
            z = read_zones(frame)
        except Exception:
            z = None
        if z is not None:
            st["zones"] = {
                seat: {"cards": [rules.LABEL.get(r, "?") if r else "?" for r in v["cards"]],
                       "pass": bool(v["pass"])}
                for seat, v in z.items()}
            st["zone_ranks"] = {seat: v["cards"] for seat, v in z.items()}
            cur = None
            if st["phase"] == "playing" and st["my_turn"]:
                # 轮次：我 → 左 → 右 → 我；我行动前最近一手：先看右家，再看左家
                for seat in ("right", "left"):
                    if z[seat]["cards"]:
                        cur = {"by": seat, "cards": z[seat]["cards"],
                               "labels": [rules.LABEL.get(r, "?") if r else "?" for r in z[seat]["cards"]]}
                        break
            st["current"] = cur
    return st


# --------------------------------------------------------------------------
# 夺权判定（含顺序与全放弃重发逻辑）
# --------------------------------------------------------------------------
def claim_decision(hand: list[int], start_seat: str | None, pill_left: bool,
                   pill_right: bool) -> dict:
    """发牌结束后的夺权建议。

    规则依据实测：起始玩家的「抢夺上位」优先于后面人的「夺权」；
    不是起始时，若前面已有人亮标则夺权基本不会成功；
    全员放弃会重新发牌（返回 action=pass，理由写明）。
    """
    adv = rules.claim_advice(hand)
    want = adv["recommend"] == "warlord"
    earlier_claimed = bool(pill_left or pill_right)
    if start_seat == "me":
        if want:
            action, reason = "warlord", f"我是起始夺权玩家且手牌够强（{adv['score']}分），直接抢"
        else:
            action, reason = "pass", f"我是起始，但手牌偏弱（{adv['score']}分），放弃"
    elif want:
        if earlier_claimed:
            action, reason = "warlord", f"手牌强（{adv['score']}分）就抢！前面已有人亮标，顺位靠后可能被压，仍尝试夺权"
        else:
            action, reason = "warlord", f"牌强（{adv['score']}分）且前面无人亮标，尝试夺权"
    else:
        action, reason = "pass", f"手牌偏弱（{adv['score']}分），放弃（若全员放弃会重新发牌）"
    out = dict(adv)
    out.update({"action": action, "reason": reason,
                "start_seat": start_seat, "earlier_claimed": earlier_claimed})
    return out


# --------------------------------------------------------------------------
# 兼容旧接口占位（出牌阶段目标区识别 / 动作执行在后续里程碑补齐）
# --------------------------------------------------------------------------
def save_debug(frame: np.ndarray, an: dict, out_dir: str, name: str = "state") -> str:
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{name}.png")
    cv2.imencode(".png", frame)[1].tofile(path)
    return path
