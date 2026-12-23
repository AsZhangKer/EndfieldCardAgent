# -*- coding: utf-8 -*-
"""通用模板切片与提取工具

用法：
    1) 从单张截图或目录批量导出待人工命名的归一化切片：
       python tools/crop_templates.py <截图或目录> --out samples/crops

    2) 使用自定义 JSON 标注清单直接生成模板库（清单内路径相对清单所在目录）：
       python tools/crop_templates.py --labels labels.json --tpl-dir templates

       labels.json 示例：
       [
         {
           "file": "match_01.png",
           "hand": ["bj", "2", "A", "K", "Q", "J", "10", "9", "8", "7", "6", "5", "4", "3"],
           "left_played": ["A"],
           "right_played": ["6"],
           "badges": {"left": "15", "right": "16", "bottom": "18"}
         }
       ]

    3) 从包含高亮「放弃」胶囊的截图提取 pass_text.png：
       python tools/crop_templates.py --pass-image <截图路径> --pass-side right --tpl-dir templates
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.geometry import build_layout  # noqa: E402
from core.templates import BADGE_CANON, RANK_CANON, imwrite_unicode, normalize_mask  # noqa: E402
from core.vision import (  # noqa: E402
    _detect_played_joker,
    _extract_rank_mask_from_slice,
    _find_played_blob,
    _slice_played_cards,
    find_hand_bounds,
    find_hand_seams,
)

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".webp")


def _imread_color(path: str) -> np.ndarray | None:
    if not os.path.isfile(path):
        return None
    data = np.fromfile(path, dtype=np.uint8)
    if data.size == 0:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def _extract_badge_masks(frame: np.ndarray, box, layout) -> list[np.ndarray]:
    roi = box.crop(frame)
    if roi.size == 0:
        return []
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    wm = np.where(gray > 195, 255, 0).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(wm, 8)
    min_h = max(8, layout.px(14))
    max_h = max(18, layout.px(34))
    min_area = layout.area(20)
    comps = []
    for i in range(1, n):
        cx, cy, cw, ch, ca = [int(v) for v in st[i]]
        if min_h <= ch <= max_h and ca >= min_area and cw <= layout.px(26):
            comps.append((cx, cy, cw, ch, i))
    comps.sort(key=lambda c: c[0])
    return [
        np.where(lab[cy:cy + ch, cx:cx + cw] == idx, 255, 0).astype(np.uint8)
        for cx, cy, cw, ch, idx in comps
    ]


def _collect_images(target: str) -> list[str]:
    if os.path.isfile(target):
        return [target]
    if os.path.isdir(target):
        out: list[str] = []
        for ext in IMAGE_EXTS:
            out.extend(glob.glob(os.path.join(target, f"*{ext}")))
        return sorted(out)
    return []


def dump_crops(target: str, out_dir: str) -> int:
    images = _collect_images(target)
    if not images:
        print(f"未找到可用图片：{target}")
        return 1
    os.makedirs(out_dir, exist_ok=True)
    total = 0

    for image_path in images:
        frame = _imread_color(image_path)
        if frame is None:
            print(f"[skip] 无法读取：{image_path}")
            continue
        h, w = frame.shape[:2]
        layout = build_layout(w, h)
        stem = os.path.splitext(os.path.basename(image_path))[0]

        bounds = find_hand_bounds(frame, layout)
        if bounds:
            seams = find_hand_seams(frame, bounds, layout)
            for i in range(len(seams) - 1):
                sl = frame[
                    layout.hand_rank_y1:layout.hand_rank_y2,
                    seams[i] + layout.px(2):min(seams[i + 1] - layout.px(1), seams[i] + layout.px(74)),
                ]
                m, is_j, _r = _extract_rank_mask_from_slice(sl, layout)
                if m is not None and not is_j:
                    norm = normalize_mask(m, RANK_CANON)
                    if norm is not None:
                        imwrite_unicode(os.path.join(out_dir, f"{stem}_hand_{i:02d}.png"), norm)
                        total += 1

        for side, region in (("left", layout.played_left), ("right", layout.played_right)):
            blob = _find_played_blob(frame, region, layout)
            if not blob or blob.y1 < layout.px(486) or blob.y2 < layout.px(602):
                continue
            for idx, (x1, y1, x2, y2) in enumerate(_slice_played_cards(frame, blob, layout)):
                if _detect_played_joker(frame, blob, x1, x2, layout)[0]:
                    continue
                m, is_j, _r = _extract_rank_mask_from_slice(frame[y1:y2, x1:x2], layout, is_played=True)
                if m is not None and not is_j:
                    norm = normalize_mask(m, RANK_CANON)
                    if norm is not None:
                        imwrite_unicode(os.path.join(out_dir, f"{stem}_played_{side}_{idx:02d}.png"), norm)
                        total += 1

        for seat, box in (
            ("left", layout.badge_left),
            ("right", layout.badge_right),
            ("bottom", layout.badge_bottom),
        ):
            for idx, m in enumerate(_extract_badge_masks(frame, box, layout)):
                norm = normalize_mask(m, BADGE_CANON)
                if norm is not None:
                    imwrite_unicode(os.path.join(out_dir, f"{stem}_badge_{seat}_{idx}.png"), norm)
                    total += 1

    print(f"已导出 {total} 个切片到：{out_dir}")
    return 0


def _save_unique(folder: str, key: str, img: np.ndarray, overwrite: bool) -> str:
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{key}.png")
    if overwrite or not os.path.isfile(path):
        imwrite_unicode(path, img)
        return path
    idx = 2
    while True:
        alt = os.path.join(folder, f"{key}_{idx}.png")
        if not os.path.isfile(alt):
            imwrite_unicode(alt, img)
            return alt
        idx += 1


def build_from_labels(labels_path: str, tpl_dir: str, overwrite: bool = False) -> int:
    if not os.path.isfile(labels_path):
        print(f"找不到标注文件：{labels_path}")
        return 1
    base_dir = os.path.dirname(os.path.abspath(labels_path))
    with open(labels_path, "r", encoding="utf-8") as f:
        entries = json.load(f)
    if not isinstance(entries, list):
        print("标注清单格式错误：顶层应为 JSON 数组")
        return 1

    saved_ranks = 0
    saved_played = 0
    saved_digits = 0

    for entry in entries:
        rel = entry.get("file", "")
        img_path = rel if os.path.isabs(rel) else os.path.join(base_dir, rel)
        frame = _imread_color(img_path)
        if frame is None:
            print(f"[skip] 找不到或无法读取：{img_path}")
            continue
        h, w = frame.shape[:2]
        layout = build_layout(w, h)

        expected_hand = entry.get("hand")
        if expected_hand:
            bounds = find_hand_bounds(frame, layout)
            if bounds is None:
                print(f"[warn] 未检测到手牌区域：{rel}")
            else:
                seams = find_hand_seams(frame, bounds, layout)
                if len(seams) - 1 != len(expected_hand):
                    print(f"[warn] {rel} 手牌切分={len(seams) - 1} != 标注={len(expected_hand)}")
                else:
                    for i, key in enumerate(expected_hand):
                        if key in ("bj", "sj"):
                            continue
                        sl = frame[
                            layout.hand_rank_y1:layout.hand_rank_y2,
                            seams[i] + layout.px(2):min(seams[i + 1] - layout.px(1), seams[i] + layout.px(74)),
                        ]
                        mask, is_j, _r = _extract_rank_mask_from_slice(sl, layout)
                        if mask is None or is_j:
                            continue
                        norm = normalize_mask(mask, RANK_CANON)
                        if norm is not None:
                            _save_unique(os.path.join(tpl_dir, "ranks"), str(key), norm, overwrite)
                            saved_ranks += 1

        for side, region in (("left_played", layout.played_left), ("right_played", layout.played_right)):
            exp = entry.get(side)
            if not exp:
                continue
            blob = _find_played_blob(frame, region, layout)
            if blob is None or blob.y1 < layout.px(486) or blob.y2 < layout.px(602):
                print(f"[warn] {rel} 未检测到已落桌 {side}")
                continue
            valid_masks = []
            for (x1, y1, x2, y2) in _slice_played_cards(frame, blob, layout):
                if _detect_played_joker(frame, blob, x1, x2, layout)[0]:
                    valid_masks.append((None, True))
                    continue
                m, is_j, _r = _extract_rank_mask_from_slice(frame[y1:y2, x1:x2], layout, is_played=True)
                if m is not None:
                    valid_masks.append((m, is_j))
            if len(valid_masks) != len(exp):
                print(f"[warn] {rel} {side} 切分={len(valid_masks)} != 标注={len(exp)}")
                continue
            for (m, is_j), key in zip(valid_masks, exp):
                if key in ("bj", "sj") or is_j or m is None:
                    continue
                norm = normalize_mask(m, RANK_CANON)
                if norm is not None:
                    _save_unique(os.path.join(tpl_dir, "played_ranks"), str(key), norm, overwrite)
                    saved_played += 1

        badges = entry.get("badges") or {}
        for seat, box in (
            ("left", layout.badge_left),
            ("right", layout.badge_right),
            ("bottom", layout.badge_bottom),
        ):
            txt = badges.get(seat)
            if txt is None:
                continue
            txt = str(txt)
            masks = _extract_badge_masks(frame, box, layout)
            if len(masks) != len(txt):
                print(f"[warn] {rel} badge_{seat} 切分={len(masks)} != 标注={len(txt)}")
                continue
            for ch, m in zip(txt, masks):
                norm = normalize_mask(m, BADGE_CANON)
                if norm is not None:
                    _save_unique(os.path.join(tpl_dir, "badge_digits"), ch, norm, overwrite)
                    saved_digits += 1

    print(f"写入模板完成：ranks={saved_ranks}, played_ranks={saved_played}, badge_digits={saved_digits}")
    return 0


def extract_pass_text(image_path: str, side: str, tpl_dir: str) -> int:
    frame = _imread_color(image_path)
    if frame is None:
        print(f"无法读取截图：{image_path}")
        return 1
    h, w = frame.shape[:2]
    layout = build_layout(w, h)
    region = layout.pass_right if side == "right" else layout.pass_left
    roi = region.crop(frame)
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    ys, xs = np.where(gray > 175)
    if xs.size == 0:
        print("未在该区域检测到高亮「放弃」文字（请确认截图处于激活状态而非淡出动画）")
        return 1
    pad = max(2, layout.px(4))
    y1 = max(0, int(ys.min()) - pad)
    y2 = min(gray.shape[0], int(ys.max()) + pad + 1)
    x1 = max(0, int(xs.min()) - pad)
    x2 = min(gray.shape[1], int(xs.max()) + pad + 1)
    crop = gray[y1:y2, x1:x2]
    if abs(layout.scale - 1.0) > 0.01:
        bw = max(8, int(round(crop.shape[1] / layout.scale)))
        bh = max(6, int(round(crop.shape[0] / layout.scale)))
        crop = cv2.resize(crop, (bw, bh), interpolation=cv2.INTER_LINEAR)
    out = os.path.join(tpl_dir, "pass_text.png")
    imwrite_unicode(out, crop)
    print(f"已保存「放弃」模板：{out} ({crop.shape[1]}x{crop.shape[0]})")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="通用模板切片与提取工具（无本地硬编码路径）")
    ap.add_argument("input", nargs="?", help="待导出的截图文件或目录路径")
    ap.add_argument("--out", default=os.path.join(ROOT, "samples", "crops"), help="切片输出目录")
    ap.add_argument("--labels", help="JSON 标注清单路径（批量写入模板目录）")
    ap.add_argument("--tpl-dir", default=os.path.join(ROOT, "templates"), help="目标模板目录")
    ap.add_argument("--overwrite", action="store_true", help="标注模式下覆盖同名模板（默认保存为 _2/_3 变体）")
    ap.add_argument("--pass-image", help="包含高亮「放弃」胶囊的截图路径")
    ap.add_argument("--pass-side", choices=("left", "right"), default="right", help="「放弃」胶囊所在侧")
    args = ap.parse_args()

    if args.pass_image:
        return extract_pass_text(args.pass_image, args.pass_side, args.tpl_dir)
    if args.labels:
        return build_from_labels(args.labels, args.tpl_dir, overwrite=args.overwrite)
    if args.input:
        return dump_crops(args.input, args.out)
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
