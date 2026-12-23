# -*- coding: utf-8 -*-
"""卡牌点数与牌堆定义（纯逻辑，零平台依赖）。

《环带斗牌》使用完整 54 张扑克牌（不分花色）：
大王 > 小王 > 2 > A > K > Q > J > 10 > 9 > 8 > 7 > 6 > 5 > 4 > 3
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum


class Rank(IntEnum):
    R3 = 3
    R4 = 4
    R5 = 5
    R6 = 6
    R7 = 7
    R8 = 8
    R9 = 9
    R10 = 10
    J = 11
    Q = 12
    K = 13
    A = 14
    R2 = 15
    SMALL_JOKER = 16
    BIG_JOKER = 17


# 记牌器界面展示顺序（从大到小，与游戏内牌型表一致）
DISPLAY_ORDER: tuple[Rank, ...] = (
    Rank.BIG_JOKER,
    Rank.SMALL_JOKER,
    Rank.R2,
    Rank.A,
    Rank.K,
    Rank.Q,
    Rank.J,
    Rank.R10,
    Rank.R9,
    Rank.R8,
    Rank.R7,
    Rank.R6,
    Rank.R5,
    Rank.R4,
    Rank.R3,
)

# 紧凑显示标签
RANK_LABEL: dict[Rank, str] = {
    Rank.BIG_JOKER: "大",
    Rank.SMALL_JOKER: "小",
    Rank.R2: "2",
    Rank.A: "A",
    Rank.K: "K",
    Rank.Q: "Q",
    Rank.J: "J",
    Rank.R10: "10",
    Rank.R9: "9",
    Rank.R8: "8",
    Rank.R7: "7",
    Rank.R6: "6",
    Rank.R5: "5",
    Rank.R4: "4",
    Rank.R3: "3",
}

# 模板文件 ASCII 键名
RANK_KEY: dict[Rank, str] = {
    Rank.BIG_JOKER: "bj",
    Rank.SMALL_JOKER: "sj",
    Rank.R2: "2",
    Rank.A: "A",
    Rank.K: "K",
    Rank.Q: "Q",
    Rank.J: "J",
    Rank.R10: "10",
    Rank.R9: "9",
    Rank.R8: "8",
    Rank.R7: "7",
    Rank.R6: "6",
    Rank.R5: "5",
    Rank.R4: "4",
    Rank.R3: "3",
}

KEY_RANK: dict[str, Rank] = {v: k for k, v in RANK_KEY.items()}
LABEL_RANK: dict[str, Rank] = {v: k for k, v in RANK_LABEL.items()}
# 兼容中文全名解析
LABEL_RANK.update({"大王": Rank.BIG_JOKER, "小王": Rank.SMALL_JOKER})


def full_deck_counts() -> dict[Rank, int]:
    """完整 54 张牌的初始各点数数量。"""
    counts = {r: 4 for r in DISPLAY_ORDER}
    counts[Rank.BIG_JOKER] = 1
    counts[Rank.SMALL_JOKER] = 1
    return counts


def max_count_for(rank: Rank) -> int:
    return 1 if rank in (Rank.BIG_JOKER, Rank.SMALL_JOKER) else 4


def format_ranks(ranks: list[Rank] | tuple[Rank, ...]) -> str:
    """按从大到小格式化一组牌（如 ['K','K','3'] -> 'K K 3'）。"""
    ordered = sorted(ranks, reverse=True)
    return " ".join(RANK_LABEL[r] for r in ordered)


@dataclass(frozen=True)
class PlayRecord:
    """一手出牌记录（含「放弃/不出」）。"""
    seat: str                # "left" | "right" | "bottom"
    ranks: tuple[Rank, ...]
    turn_seq: int
    is_pass: bool = False

    def text(self) -> str:
        if self.is_pass:
            return "放弃"
        return format_ranks(self.ranks)
