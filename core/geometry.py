# -*- coding: utf-8 -*-
"""界面几何坐标（基准 2560×1440，支持 16:9 等比缩放）。

延续 bqyw/geometry.py 的设计：
所有区域以 2560×1440 实测为基准，调用 `use_resolution(w, h)` 后按比例重算。
仅接受 16:9（允许 0.02 容差），避免不同宽高比重新排布导致误识别。
"""
from __future__ import annotations

from dataclasses import dataclass

BASE_W, BASE_H = 2560, 1440
ASPECT_TOL = 0.02


class UnsupportedResolution(ValueError):
    """非 16:9 分辨率未标定。"""


@dataclass(frozen=True)
class Box:
    x1: int
    y1: int
    x2: int
    y2: int

    @property
    def w(self) -> int:
        return self.x2 - self.x1

    @property
    def h(self) -> int:
        return self.y2 - self.y1

    @property
    def center(self) -> tuple[int, int]:
        return (self.x1 + self.x2) // 2, (self.y1 + self.y2) // 2

    def scaled(self, fx: float, fy: float) -> "Box":
        return Box(round(self.x1 * fx), round(self.y1 * fy),
                   round(self.x2 * fx), round(self.y2 * fy))

    def crop(self, img):
        return img[self.y1:self.y2, self.x1:self.x2]

    def offset_by(self, ox: int, oy: int) -> "Box":
        return Box(self.x1 - ox, self.y1 - oy, self.x2 - ox, self.y2 - oy)


@dataclass(frozen=True)
class Layout:
    """一组在某个分辨率下生效的完整 ROI 坐标。"""
    width: int
    height: int
    scale: float

    # 顶部 3 张军阀牌（底牌）整条与单张
    top_cards_band: Box
    top_card_boxes: tuple[Box, Box, Box]

    # 底部己方手牌整条（白底范围 y=915..1133, x=645..1926）
    hand_band: Box
    # 己方手牌点数文字纵向区（相对于整帧）
    hand_rank_y1: int
    hand_rank_y2: int

    # 中央圆桌左/右出牌区（刻意避开下方中央倒计时表盘 y=728..855）
    played_left: Box
    played_right: Box
    # 中央下侧（己方出牌区域）仅做备用排查
    played_bottom: Box

    # 三家角色徽章（绿=军阀，黄锤子=拓荒者，夺权期均为空/黄旗）
    role_left: Box
    role_right: Box
    role_bottom: Box

    # 三家剩余张数数字区域（白字深底）
    badge_left: Box
    badge_right: Box
    badge_bottom: Box

    # 中央圆桌左/右「放弃」胶囊文字搜索区域（基于右侧实测 1626..1723 镜像对称）
    pass_left: Box
    pass_right: Box

    # 夺权阶段底部按钮 / 结算黄条 / 匹配成功 / 大厅主页面 / 准备页面 / 房间页面检测区
    calling_flag: Box
    settlement_bar: Box
    settlement_body: Box
    matching_left_panel: Box
    matching_right_bg: Box
    lobby_cyan_btn: Box
    lobby_yellow_btn: Box
    ready_bottom_bar: Box
    ready_top_dark: Box
    room_light_body: Box
    room_top_green: Box

    # 抓屏优化：对局中只需抓这张紧凑包围盒（包含顶牌/出牌/徽章/手牌）
    active_union: Box

    def px(self, v: float) -> int:
        return int(round(v * self.scale)) if v else 0

    def area(self, v: float) -> int:
        return max(1, int(round(v * self.scale * self.scale)))


_BASE_TOP = Box(1148, 88, 1554, 270)
_BASE_TOP_SLOTS = (
    Box(1152, 92, 1277, 268),
    Box(1288, 92, 1413, 268),
    Box(1424, 92, 1549, 268),
)
_BASE_HAND = Box(636, 908, 1934, 1138)
_BASE_HAND_RANK_Y1 = 918
_BASE_HAND_RANK_Y2 = 988

# 左/右出牌区避开 y=720+ 倒计时圆表，同时留足长顺子/飞机宽度
_BASE_PLAYED_LEFT = Box(720, 440, 1275, 650)
_BASE_PLAYED_RIGHT = Box(1285, 440, 1840, 650)
_BASE_PLAYED_BOTTOM = Box(960, 660, 1600, 880)

_BASE_ROLE_LEFT = Box(430, 770, 560, 900)
_BASE_ROLE_RIGHT = Box(1990, 770, 2120, 900)
_BASE_ROLE_BOTTOM = Box(1150, 1130, 1280, 1240)

_BASE_BADGE_LEFT = Box(228, 838, 274, 874)
_BASE_BADGE_RIGHT = Box(2290, 836, 2336, 872)
_BASE_BADGE_BOTTOM = Box(1328, 1152, 1384, 1196)

_BASE_PASS_LEFT = Box(790, 480, 980, 570)
_BASE_PASS_RIGHT = Box(1580, 480, 1770, 570)

_BASE_CALLING_FLAG = Box(1158, 1138, 1255, 1222)
# 结算页顶部荧光黄横条：实拍 2560x1440 位于 y=134..154，留出余量兼容裁剪教程图
_BASE_SETTLEMENT_BAR = Box(0, 90, 2560, 170)
_BASE_SETTLEMENT_BODY = Box(200, 180, 2360, 1200)
# 匹配成功页：左侧大面积亮青绿面板 + 右侧暗色模糊背景
_BASE_MATCHING_LEFT = Box(40, 120, 800, 400)
_BASE_MATCHING_RIGHT = Box(1400, 120, 2400, 480)
# 主页面（蓝/绿双主题通用）：右下「组队参与」青色按钮 +「开始匹配」黄色按钮
_BASE_LOBBY_CYAN = Box(1500, 1190, 1970, 1360)
_BASE_LOBBY_YELLOW = Box(2010, 1190, 2480, 1360)
# 准备页面（快速匹配）：底边通栏黄条 + 左上大面积深黑底
_BASE_READY_BAR = Box(200, 1412, 2360, 1438)
_BASE_READY_DARK = Box(60, 120, 650, 420)
# 房间页面（游乐房间）：中右大面积浅灰白底 + 左上绿色渐变标题区
_BASE_ROOM_LIGHT = Box(1300, 700, 2400, 1100)
_BASE_ROOM_GREEN = Box(40, 120, 600, 300)


def build_layout(width: int = BASE_W, height: int = BASE_H) -> Layout:
    """按给定画面宽高构建缩放后的 Layout；非 16:9 抛 UnsupportedResolution。"""
    if width <= 0 or height <= 0:
        raise UnsupportedResolution(f"分辨率不合法：{width}×{height}")
    ratio = width / height
    base_ratio = BASE_W / BASE_H
    if abs(ratio - base_ratio) > ASPECT_TOL:
        raise UnsupportedResolution(
            f"当前仅支持 16:9，实际为 {width}×{height}（{ratio:.3f}:1）。"
        )
    fx, fy = width / BASE_W, height / BASE_H
    sc = fy

    def s(b: Box) -> Box:
        return b.scaled(fx, fy)

    top_slots = (s(_BASE_TOP_SLOTS[0]), s(_BASE_TOP_SLOTS[1]), s(_BASE_TOP_SLOTS[2]))
    return Layout(
        width=width,
        height=height,
        scale=sc,
        top_cards_band=s(_BASE_TOP),
        top_card_boxes=top_slots,
        hand_band=s(_BASE_HAND),
        hand_rank_y1=round(_BASE_HAND_RANK_Y1 * fy),
        hand_rank_y2=round(_BASE_HAND_RANK_Y2 * fy),
        played_left=s(_BASE_PLAYED_LEFT),
        played_right=s(_BASE_PLAYED_RIGHT),
        played_bottom=s(_BASE_PLAYED_BOTTOM),
        role_left=s(_BASE_ROLE_LEFT),
        role_right=s(_BASE_ROLE_RIGHT),
        role_bottom=s(_BASE_ROLE_BOTTOM),
        badge_left=s(_BASE_BADGE_LEFT),
        badge_right=s(_BASE_BADGE_RIGHT),
        badge_bottom=s(_BASE_BADGE_BOTTOM),
        pass_left=s(_BASE_PASS_LEFT),
        pass_right=s(_BASE_PASS_RIGHT),
        calling_flag=s(_BASE_CALLING_FLAG),
        settlement_bar=s(_BASE_SETTLEMENT_BAR),
        settlement_body=s(_BASE_SETTLEMENT_BODY),
        matching_left_panel=s(_BASE_MATCHING_LEFT),
        matching_right_bg=s(_BASE_MATCHING_RIGHT),
        lobby_cyan_btn=s(_BASE_LOBBY_CYAN),
        lobby_yellow_btn=s(_BASE_LOBBY_YELLOW),
        ready_bottom_bar=s(_BASE_READY_BAR),
        ready_top_dark=s(_BASE_READY_DARK),
        room_light_body=s(_BASE_ROOM_LIGHT),
        room_top_green=s(_BASE_ROOM_GREEN),
        active_union=Box(0, 0, width, height),
    )


DEFAULT_LAYOUT = build_layout(BASE_W, BASE_H)
