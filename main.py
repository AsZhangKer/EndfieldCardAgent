# -*- coding: utf-8 -*-
"""命令行入口：自检、离线测试截图识别、模板状态检查。"""
from __future__ import annotations

import argparse
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from core import __version__  # noqa: E402
from core.cards import RANK_LABEL  # noqa: E402
from core.geometry import build_layout  # noqa: E402
from core.templates import TemplateSet  # noqa: E402
from core.vision import analyze_frame  # noqa: E402


def imread_color(path: str) -> np.ndarray:
    return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)


def cmd_selftest(tpl_dir: str) -> int:
    print(f"环带斗牌记牌器 v{__version__}")
    tpl = TemplateSet(tpl_dir)
    miss = tpl.missing()
    print(f"模板目录：{tpl_dir}")
    print(f"  手牌点数模板：{len(tpl.ranks)}/13，缺失：{miss['ranks'] or '无'}")
    print(f"  出牌点数模板：{len(tpl.played_ranks)}/13，缺失：{miss['played_ranks'] or '无'}")
    print(f"  徽章数字模板：{len(tpl.badge_digits)}/10，缺失：{miss['badge_digits'] or '无'}")
    return 0 if not miss["ranks"] else 1


def cmd_inspect(image_path: str, tpl_dir: str) -> int:
    if not os.path.isfile(image_path):
        print(f"找不到图片：{image_path}")
        return 1
    tpl = TemplateSet(tpl_dir)
    img = imread_color(image_path)
    h, w = img.shape[:2]
    layout = build_layout(w, h)
    obs = analyze_frame(img, tpl, layout)
    print(f"图片：{image_path} ({w}x{h})")
    print(f"  阶段：{obs.phase}")
    print(f"  角色：{obs.roles}")
    print(f"  徽章：{obs.badges}")
    print(f"  顶牌：{[RANK_LABEL[r] for r in obs.top_cards]}")
    print(f"  手牌（{len(obs.my_hand)} 张，未认 {obs.hand_unrecognized}）：{' '.join(RANK_LABEL[r] for r in obs.my_hand)}")
    print(f"  上家出牌（未认 {obs.left_unrecognized}）：{'放弃' if obs.left_passed else ' '.join(RANK_LABEL[r] for r in obs.left_played)}")
    print(f"  下家出牌（未认 {obs.right_unrecognized}）：{'放弃' if obs.right_passed else ' '.join(RANK_LABEL[r] for r in obs.right_played)}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="《环带斗牌》记牌器 CLI")
    ap.add_argument("--templates", default=os.path.join(ROOT, "templates"), help="模板目录")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("selftest", help="检查模板完整性")
    p_ins = sub.add_parser("inspect", help="离线识别单张游戏截图")
    p_ins.add_argument("image", help="截图路径")
    args = ap.parse_args()

    if args.cmd == "inspect":
        return cmd_inspect(args.image, args.templates)
    return cmd_selftest(args.templates)


if __name__ == "__main__":
    raise SystemExit(main())
