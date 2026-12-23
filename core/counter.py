# -*- coding: utf-8 -*-
"""纯逻辑记牌器模型（不含抓屏与 UI，便于单测及移植 Android）。

核心口径：
- 初始未知牌 = 完整 54 张 - 己方初始手牌（农民 17 张 / 军阀 20 张）
- 对局过程中只扣除「下家(left)」和「上家(right)」打出的牌，彻底避免重复扣除自己出牌。
- 支持手动 +/- 微调单个点数（同时夹紧在 0..牌堆上限）。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .cards import (
    DISPLAY_ORDER,
    PlayRecord,
    Rank,
    full_deck_counts,
    max_count_for,
)


@dataclass
class CardCounter:
    remaining: dict[Rank, int] = field(default_factory=full_deck_counts)
    my_initial_hand: list[Rank] = field(default_factory=list)
    left_history: list[PlayRecord] = field(default_factory=list)
    right_history: list[PlayRecord] = field(default_factory=list)
    turn_seq: int = 0
    hand_locked: bool = False
    manual_offsets: dict[Rank, int] = field(default_factory=lambda: {r: 0 for r in DISPLAY_ORDER})

    def reset(self) -> None:
        self.remaining = full_deck_counts()
        self.my_initial_hand = []
        self.left_history = []
        self.right_history = []
        self.turn_seq = 0
        self.hand_locked = False
        self.manual_offsets = {r: 0 for r in DISPLAY_ORDER}

    def preview_my_hand(self, ranks: list[Rank]) -> None:
        """夺权阶段尚未锁定时，按实时手牌预览剩余未知牌数。"""
        if self.hand_locked:
            return
        self.my_initial_hand = list(ranks)
        self._recompute()

    def lock_my_hand(self, ranks: list[Rank]) -> None:
        """开局确定身份后锁定己方初始手牌（17 或 20 张）。"""
        self.my_initial_hand = list(ranks)
        self.hand_locked = True
        self._recompute()

    def record_opponent_play(self, seat: str, ranks: list[Rank]) -> PlayRecord:
        """记录上/下家出的一手牌并从剩余未知数中扣除。"""
        if seat not in ("left", "right"):
            raise ValueError(f"非法对手座位：{seat}")
        self.turn_seq += 1
        rec = PlayRecord(seat=seat, ranks=tuple(sorted(ranks, reverse=True)), turn_seq=self.turn_seq)
        if seat == "left":
            self.left_history.append(rec)
        else:
            self.right_history.append(rec)
        self._recompute()
        return rec

    def record_opponent_pass(self, seat: str) -> PlayRecord:
        """记录上/下家放弃（不出），不影响剩余牌数。"""
        if seat not in ("left", "right"):
            raise ValueError(f"非法对手座位：{seat}")
        self.turn_seq += 1
        rec = PlayRecord(seat=seat, ranks=(), turn_seq=self.turn_seq, is_pass=True)
        if seat == "left":
            self.left_history.append(rec)
        else:
            self.right_history.append(rec)
        return rec

    def adjust(self, rank: Rank, delta: int) -> int:
        """手动微调某个点数的剩余未知张数（支持滚轮/点击 +/-）。"""
        cur = self.remaining.get(rank, 0)
        hi = max_count_for(rank)
        new_val = max(0, min(hi, cur + delta))
        actual_delta = new_val - cur
        self.manual_offsets[rank] = self.manual_offsets.get(rank, 0) + actual_delta
        self.remaining[rank] = new_val
        return new_val

    def _recompute(self) -> None:
        counts = full_deck_counts()
        for r in self.my_initial_hand:
            counts[r] = max(0, counts[r] - 1)
        for rec in self.left_history:
            for r in rec.ranks:
                counts[r] = max(0, counts[r] - 1)
        for rec in self.right_history:
            for r in rec.ranks:
                counts[r] = max(0, counts[r] - 1)
        for r in DISPLAY_ORDER:
            off = self.manual_offsets.get(r, 0)
            counts[r] = max(0, min(max_count_for(r), counts[r] + off))
        self.remaining = counts

    def is_bomb_rank(self, rank: Rank) -> bool:
        """判断该点数是否仍可能构成炸弹（普通牌 4 张都在未知区，或王炸双王均在未知区）。"""
        if rank in (Rank.BIG_JOKER, Rank.SMALL_JOKER):
            return (
                self.remaining.get(Rank.BIG_JOKER, 0) == 1
                and self.remaining.get(Rank.SMALL_JOKER, 0) == 1
            )
        return self.remaining.get(rank, 0) == 4

    @property
    def total_remaining(self) -> int:
        return sum(self.remaining.values())

    @property
    def has_rocket_threat(self) -> bool:
        return (
            self.remaining.get(Rank.BIG_JOKER, 0) == 1
            and self.remaining.get(Rank.SMALL_JOKER, 0) == 1
        )
