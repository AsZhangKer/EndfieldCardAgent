# -*- coding: utf-8 -*-
"""《环带斗牌》对局状态机（纯逻辑，零平台依赖）。

状态流转：
IDLE -> CALLING（夺权阶段，实时预览手牌）
     -> PLAYING（军阀确定、顶牌翻开；锁定己方初始手牌 17 或 20 张）
     -> SETTLEMENT（结算界面，保持展示结果；进入下一局 CALLING 时自动重置）

防重复计数 & 动画稳定性：
- 仅在己方手牌被完整无误识别且张数 == 预期（军阀 20 / 拓荒者 17）时锁定。
- 对手上/下家出牌提交采用连续稳定确认 + 座位剩余张数徽章变化量校验（若徽章可读取）。
  当徽章不可读（例如缺失 3/4/9 模板）时，退回到「连续 2 帧稳定且无未识别牌 + 与上次已提交牌面不同」提交。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .cards import Rank
from .counter import CardCounter
from .vision import (
    PHASE_CALLING,
    PHASE_LOBBY,
    PHASE_MATCHING,
    PHASE_PLAYING,
    PHASE_READY,
    PHASE_ROOM,
    PHASE_SETTLEMENT,
    ROLE_LANDLORD,
    FrameObservation,
)

_MENU_NOTES = {
    PHASE_LOBBY: "主页面（等待开局）",
    PHASE_READY: "准备页面（等待匹配）",
    PHASE_ROOM: "房间页面（等待开局）",
}


@dataclass
class GameStateMachine:
    counter: CardCounter = field(default_factory=CardCounter)
    phase: str = "idle"
    status_note: str = "等待进入牌局"
    confirm_frames: int = 2
    # 离开牌桌（PHASE_UNKNOWN）连续多少帧后自动重置（约 4.5s @ 220ms 轮询，避开短暂切屏）
    exit_reset_frames: int = 20

    # 跟踪对手已提交状态，避免同一手牌或同一次「放弃」被重复记录
    _last_badge: dict[str, int | None] = field(default_factory=lambda: {"left": None, "right": None})
    _pending_play: dict[str, tuple[tuple[Rank, ...], int] | None] = field(
        default_factory=lambda: {"left": None, "right": None}
    )
    _pending_pass: dict[str, int] = field(default_factory=lambda: {"left": 0, "right": 0})
    _last_committed_sig: dict[str, tuple[Rank, ...] | str | None] = field(
        default_factory=lambda: {"left": None, "right": None}
    )
    _settlement_streak: int = 0
    _unknown_streak: int = 0
    _lock_streak: int = 0
    _lock_candidate: tuple[Rank, ...] | None = None

    def reset(self, note: str = "已重置，等待新对局") -> None:
        self.counter.reset()
        self.phase = "idle"
        self.status_note = note
        self._last_badge = {"left": None, "right": None}
        self._pending_play = {"left": None, "right": None}
        self._pending_pass = {"left": 0, "right": 0}
        self._last_committed_sig = {"left": None, "right": None}
        self._settlement_streak = 0
        self._unknown_streak = 0
        self._lock_streak = 0
        self._lock_candidate = None

    def update(self, obs: FrameObservation) -> list[str]:
        """消费一帧观察结果，返回本帧触发的事件描述列表。"""
        events: list[str] = []

        if obs.phase == PHASE_SETTLEMENT:
            self._unknown_streak = 0
            self._settlement_streak += 1
            if self.phase != "settlement" and self._settlement_streak >= self.confirm_frames:
                had_data = bool(
                    self.counter.hand_locked
                    or self.counter.my_initial_hand
                    or self.counter.left_history
                    or self.counter.right_history
                )
                self.reset(note="对局已结算（已自动重置）")
                self.phase = "settlement"
                events.append("settlement_reset" if had_data else "settlement")
            return events

        self._settlement_streak = 0

        if obs.phase in _MENU_NOTES:
            self._unknown_streak = 0
            note = _MENU_NOTES[obs.phase]
            if self.phase != obs.phase:
                had_data = bool(
                    self.counter.hand_locked
                    or self.counter.my_initial_hand
                    or self.counter.left_history
                    or self.counter.right_history
                )
                if had_data:
                    self.reset(note=note)
                    events.append(f"{obs.phase}_reset")
                else:
                    self.status_note = note
                    events.append(obs.phase)
                self.phase = obs.phase
            return events

        if obs.phase == PHASE_MATCHING:
            self._unknown_streak = 0
            if self.phase != "matching":
                if self.counter.hand_locked or self.counter.left_history or self.counter.right_history:
                    self.reset(note="匹配成功，即将开局...")
                    events.append("matching_reset")
                else:
                    self.status_note = "匹配成功，即将开局..."
                    events.append("matching")
                self.phase = "matching"
            return events

        if obs.phase == PHASE_CALLING:
            self._unknown_streak = 0
            if self.phase in ("playing", "settlement"):
                self.reset(note="进入新对局（已自动重置）")
                events.append("auto_reset")
            self.phase = "calling"
            self.status_note = f"夺权阶段（预览手牌 {len(obs.my_hand)} 张）"
            if obs.hand_unrecognized == 0 and 14 <= len(obs.my_hand) <= 17:
                self.counter.preview_my_hand(obs.my_hand)
            return events

        if obs.phase == PHASE_PLAYING:
            self._unknown_streak = 0
            if self.phase == "settlement":
                self.reset(note="进入新对局（已自动重置）")
                events.append("auto_reset")
            self.phase = "playing"

            # 1) 尝试锁定己方初始手牌
            if not self.counter.hand_locked:
                expected = 20 if obs.roles.get("bottom") == ROLE_LANDLORD else 17
                cand = tuple(obs.my_hand)
                if obs.hand_unrecognized == 0 and len(cand) == expected:
                    if cand == self._lock_candidate:
                        self._lock_streak += 1
                    else:
                        self._lock_candidate = cand
                        self._lock_streak = 1
                    if self._lock_streak >= self.confirm_frames:
                        self.counter.lock_my_hand(list(cand))
                        role_cn = "军阀" if expected == 20 else "拓荒者"
                        self.status_note = f"已锁定手牌（{role_cn} {expected} 张）"
                        events.append(f"hand_locked:{expected}")
                        # 初始化对手初始张数
                        for seat in ("left", "right"):
                            exp_opp = 20 if obs.roles.get(seat) == ROLE_LANDLORD else 17
                            self._last_badge[seat] = obs.badges.get(seat) or exp_opp
                else:
                    # 还没凑齐初始完整手牌前也做软提示（例如中途启动）
                    self.status_note = (
                        f"对局中，等待完整手牌（识别 {len(cand)}/{expected}，"
                        f"未认 {obs.hand_unrecognized}）"
                    )
                return events

            # 2) 己方手牌已锁定，跟踪上/下家新出牌与「放弃」
            for seat, played, unrec, passed in (
                ("left", obs.left_played, obs.left_unrecognized, obs.left_passed),
                ("right", obs.right_played, obs.right_unrecognized, obs.right_passed),
            ):
                cur_badge = obs.badges.get(seat)
                prev_badge = self._last_badge.get(seat)
                seat_cn = "下家" if seat == "left" else "上家"

                # 对手「放弃」
                if passed and not played and unrec == 0:
                    self._pending_play[seat] = None
                    if self._last_committed_sig[seat] == "PASS":
                        continue
                    self._pending_pass[seat] += 1
                    if self._pending_pass[seat] >= self.confirm_frames:
                        self.counter.record_opponent_pass(seat)
                        self._last_committed_sig[seat] = "PASS"
                        self._pending_pass[seat] = 0
                        self.status_note = f"{seat_cn}：放弃"
                        events.append(f"pass:{seat}")
                    continue

                self._pending_pass[seat] = 0

                # 出牌区清空（新一轮等待；若该对手已出完牌=0 则本局不再重置其锁）
                # 关键：不在此处更新 _last_badge，保持它始终等于「上一次已提交出牌后的张数」，
                # 否则牌还在半空飞行、徽章已先减时，落地后会误判 badge_delta == 0 而漏记。
                if not played and unrec == 0:
                    self._pending_play[seat] = None
                    if self._last_badge.get(seat) != 0:
                        self._last_committed_sig[seat] = None
                    continue

                if unrec > 0 or not played:
                    self._pending_play[seat] = None
                    continue

                sig = tuple(sorted(played, reverse=True))
                badge_delta = (prev_badge - cur_badge) if (prev_badge is not None and cur_badge is not None) else None
                # 同一手牌已提交且徽章未继续下降（含已出完 0 张）：彻底禁止重复/抖动提交
                if self._last_committed_sig[seat] not in (None, "PASS"):
                    if badge_delta is not None and badge_delta <= 0:
                        continue
                    if sig == self._last_committed_sig[seat] and not (badge_delta is not None and badge_delta == len(sig)):
                        continue
                # 徽章校验：若两帧徽章都可读且变化量不等于本次识别张数，视为动画/误读暂不提交
                if badge_delta is not None and badge_delta > 0 and badge_delta != len(sig):
                    self._pending_play[seat] = None
                    continue
                if badge_delta is not None and badge_delta == 0:
                    continue

                pending = self._pending_play[seat]
                if pending is not None and pending[0] == sig:
                    cnt = pending[1] + 1
                else:
                    cnt = 1
                self._pending_play[seat] = (sig, cnt)

                if cnt >= self.confirm_frames:
                    rec = self.counter.record_opponent_play(seat, list(sig))
                    self._last_committed_sig[seat] = sig
                    self._pending_play[seat] = None
                    if cur_badge is not None:
                        self._last_badge[seat] = cur_badge
                    elif prev_badge is not None:
                        self._last_badge[seat] = max(0, prev_badge - len(sig))
                    self.status_note = f"{seat_cn}出：{rec.text()}"
                    events.append(f"play:{seat}:{rec.text()}")
            return events

        # PHASE_UNKNOWN：连续退出牌桌足够久后自动重置（防止离开对局返回大厅时仍保留旧数据）
        if self.phase in ("calling", "playing"):
            self._unknown_streak += 1
            if self._unknown_streak >= self.exit_reset_frames:
                self.reset(note="已退出对局（已自动重置）")
                events.append("exit_reset")

        return events
