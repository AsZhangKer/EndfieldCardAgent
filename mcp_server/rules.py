# -*- coding: utf-8 -*-
"""环带斗牌规则引擎与出牌建议（纯逻辑，无平台依赖）。

牌张：54 张，不分花色。大小顺序 3<4<...<10<J<Q<K<A<2<小王<大王。
牌型（按实测规则）：单张、对子、三张、三带一、三带一对、顺子(>=5, 不含 2/王)、
连对(>=3 对, 不含 2/王)、炸弹(4 张同点)、王炸(大小王)。
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from enum import Enum

R3, R4, R5, R6, R7, R8, R9, R10 = 3, 4, 5, 6, 7, 8, 9, 10
J, Q, K, A, R2 = 11, 12, 13, 14, 15
SJ, BJ = 16, 17
MAX_STRAIGHT_RANK = A  # 2 和王不能进顺子 / 连对

LABEL = {
    3: "3", 4: "4", 5: "5", 6: "6", 7: "7", 8: "8", 9: "9", 10: "10",
    11: "J", 12: "Q", 13: "K", 14: "A", 15: "2", 16: "小王", 17: "大王",
}
LABEL_SHORT = {k: ("SJ" if k == 16 else "BJ" if k == 17 else v) for k, v in LABEL.items()}

_ALIASES = {
    "3": 3, "4": 4, "5": 5, "6": 6, "7": 7, "8": 8, "9": 9, "10": 10,
    "j": 11, "q": 12, "k": 13, "a": 14, "2": 15,
    "sj": 16, "bj": 17, "smalljoker": 16, "bigjoker": 17,
    "小王": 16, "大王": 17, "小": 16, "大": 17,
}

# 权值：用于评估出牌代价（3 最便宜）
CARD_VALUE = {
    3: 1, 4: 1.5, 5: 2, 6: 2.5, 7: 3, 8: 3.5, 9: 4, 10: 4.5,
    11: 5.5, 12: 6.5, 13: 8, 14: 10, 15: 14, 16: 24, 17: 28,
}

TOTAL_DECK = {r: 4 for r in range(3, 16)}
TOTAL_DECK[SJ] = 1
TOTAL_DECK[BJ] = 1
TOTAL_CARDS = 54


def parse_rank(s) -> int:
    if isinstance(s, int):
        if 3 <= s <= 17:
            return s
        raise ValueError(f"非法点数：{s}")
    key = str(s).strip().lower()
    if key in _ALIASES:
        return _ALIASES[key]
    raise ValueError(f"无法识别的牌面：{s!r}")


def label(rank: int) -> str:
    return LABEL[rank]


def labels(cards) -> list[str]:
    return [LABEL[c] for c in sorted(cards)]


class Kind(str, Enum):
    SINGLE = "single"
    PAIR = "pair"
    TRIPLE = "triple"
    TRIPLE_ONE = "triple+1"
    TRIPLE_PAIR = "triple+pair"
    STRAIGHT = "straight"
    PAIR_STRAIGHT = "pairs"
    BOMB = "bomb"
    ROCKET = "rocket"


@dataclass(frozen=True)
class Combo:
    cards: tuple[int, ...]     # 已排序
    kind: Kind
    main: int                  # 比较用主点数（顺子/连对为最大那张）
    seq_len: int = 0           # 顺子张数 / 连对对数

    @property
    def n(self) -> int:
        return len(self.cards)

    def desc(self) -> str:
        return f"{self.kind.value}[{ ' '.join(labels(self.cards)) }]"


def _is_consecutive(ranks: list[int]) -> bool:
    return all(b - a == 1 for a, b in zip(ranks, ranks[1:]))


def classify(cards) -> Combo | None:
    """把一组牌识别为合法牌型；不合法返回 None。"""
    cs = tuple(sorted(parse_rank(c) for c in cards))
    n = len(cs)
    if n == 0:
        return None
    cnt = Counter(cs)
    ranks = sorted(cnt)
    if n == 1:
        return Combo(cs, Kind.SINGLE, cs[0])
    if n == 2:
        if len(cnt) == 1:
            return Combo(cs, Kind.PAIR, cs[0])
        if set(cs) == {SJ, BJ}:
            return Combo(cs, Kind.ROCKET, BJ)
        return None
    if n == 3:
        if len(cnt) == 1:
            return Combo(cs, Kind.TRIPLE, cs[0])
        return None
    if n == 4:
        if len(cnt) == 1:
            return Combo(cs, Kind.BOMB, cs[0])
        if len(cnt) == 2 and 3 in cnt.values():
            trip = next(r for r, c in cnt.items() if c == 3)
            return Combo(cs, Kind.TRIPLE_ONE, trip)
        return None
    if n == 5:
        if len(cnt) == 2 and sorted(cnt.values()) == [2, 3]:
            trip = next(r for r, c in cnt.items() if c == 3)
            return Combo(cs, Kind.TRIPLE_PAIR, trip)
        # 顺子
    if n >= 5 and len(cnt) == n and ranks[-1] <= MAX_STRAIGHT_RANK and _is_consecutive(ranks):
        return Combo(cs, Kind.STRAIGHT, ranks[-1], seq_len=n)
    if n >= 6 and n % 2 == 0 and all(c == 2 for c in cnt.values()) \
            and ranks[-1] <= MAX_STRAIGHT_RANK and _is_consecutive(ranks):
        return Combo(cs, Kind.PAIR_STRAIGHT, ranks[-1], seq_len=n // 2)
    return None


def beats(a: Combo, b: Combo | None) -> bool:
    """a 能否压过 b（b=None 表示自由出牌）。"""
    if b is None:
        return True
    if b.kind == Kind.ROCKET:
        return False
    if a.kind == Kind.ROCKET:
        return True
    if a.kind == Kind.BOMB and b.kind != Kind.BOMB:
        return True
    if b.kind == Kind.BOMB and a.kind != Kind.BOMB:
        return False
    if a.kind != b.kind or a.n != b.n:
        return False
    return a.main > b.main


def all_combos(hand) -> list[Combo]:
    """生成手牌里所有可能打出的牌型（已去重）。"""
    cards = sorted(parse_rank(c) for c in hand)
    cnt = Counter(cards)
    ranks = sorted(cnt)
    out: dict[tuple, Combo] = {}

    def add(cs: list[int]) -> None:
        combo = classify(cs)
        if combo is not None:
            out.setdefault(combo.cards, combo)

    for r in ranks:
        add([r])
    for r in ranks:
        if cnt[r] >= 2:
            add([r, r])
        if cnt[r] >= 3:
            add([r, r, r])
        if cnt[r] >= 4:
            add([r] * 4)
    if cnt.get(SJ) and cnt.get(BJ):
        add([SJ, BJ])

    # 三带一 / 三带一对（带牌从其他点数里取；只保留带较低牌的选择，但每个不同点数都生成）
    for t in ranks:
        if cnt[t] < 3:
            continue
        for s in ranks:
            if s == t:
                continue
            if cnt[s] >= 1:
                add([t, t, t, s])
            if cnt[s] >= 2:
                add([t, t, t, s, s])

    # 顺子
    seq_ranks = [r for r in ranks if r <= MAX_STRAIGHT_RANK]
    i = 0
    while i < len(seq_ranks):
        j = i
        while j + 1 < len(seq_ranks) and seq_ranks[j + 1] == seq_ranks[j] + 1:
            j += 1
        run = seq_ranks[i:j + 1]
        if len(run) >= 5:
            for a in range(len(run)):
                for b in range(a + 4, len(run)):
                    add(run[a:b + 1])
        i = j + 1

    # 连对（>=3 对）
    pair_ranks = [r for r in ranks if r <= MAX_STRAIGHT_RANK and cnt[r] >= 2]
    i = 0
    while i < len(pair_ranks):
        j = i
        while j + 1 < len(pair_ranks) and pair_ranks[j + 1] == pair_ranks[j] + 1:
            j += 1
        run = pair_ranks[i:j + 1]
        if len(run) >= 3:
            for a in range(len(run)):
                for b in range(a + 2, len(run)):
                    add([x for r in run[a:b + 1] for x in (r, r)])
        i = j + 1

    return sorted(out.values(), key=lambda c: (c.n, c.main, c.kind.value))


# --------------------------------------------------------------------------
# 评估
# --------------------------------------------------------------------------
def _card_sum(cards) -> float:
    return sum(CARD_VALUE[c] for c in cards)


def break_penalty(hand, used) -> float:
    """拆牌惩罚：拆炸弹/拆三张/拆对子的代价。"""
    cnt_all = Counter(hand)
    cnt_used = Counter(used)
    pen = 0.0
    for r, u in cnt_used.items():
        have = cnt_all[r]
        if have == 4 and u < 4:            # 拆炸弹
            pen += 12.0
        elif have >= 3 and u < 3 and r not in (SJ, BJ):  # 拆三张
            pen += 3.0
        elif have >= 2 and u == 1 and r not in (SJ, BJ):  # 拆对子
            pen += 1.2
    return pen


def _remaining_strength(hand_after) -> float:
    """余牌强度：大牌（2/A/王）越多越强。"""
    s = 0.0
    for c in hand_after:
        if c == BJ:
            s += 6
        elif c == SJ:
            s += 5
        elif c == R2:
            s += 3
        elif c == A:
            s += 1.5
    cnt = Counter(hand_after)
    s += sum(8 for r, n in cnt.items() if n == 4)
    if cnt.get(SJ) and cnt.get(BJ):
        s += 8
    return s


def _need_jokers(ctx: dict) -> tuple[bool, bool]:
    """返回 (小王还需打出?, 大王还需打出?)。"""
    jp = ctx.get("jokers_played") or {}
    return (not jp.get("sj", False)), (not jp.get("bj", False))


def _used_jokers(cards) -> tuple[bool, bool]:
    return (SJ in cards, BJ in cards)


def _joker_bonus(cards, ctx: dict) -> float:
    # 不再为了“必须出过王”而提前甩王/王炸：王是保命/收尾牌，浪费王会直接输
    return 0.0


def _val_frac(cards) -> float:
    """只用于展示的价格分。"""
    return round(_card_sum(cards) / max(1, len(cards)), 2)


@dataclass
class Suggestion:
    action: str                  # "play" | "pass"
    cards: tuple[int, ...] = ()
    kind: str = ""
    reason: str = ""
    alts: list[dict] = None      # type: ignore

    def as_dict(self) -> dict:
        d = {
            "action": self.action,
            "cards": labels(self.cards) if self.cards else [],
            "kind": self.kind,
            "reason": self.reason,
        }
        if self.alts:
            d["alts"] = self.alts
        return d


def _fmt_combo(c: Combo) -> str:
    return f"{c.kind.value} {' '.join(LABEL[c_] for c_ in c.cards)}"


def advise(hand, target: Combo | None, ctx: dict | None = None) -> Suggestion:
    """给出出牌建议。

    ctx 字段（都可缺省）：
      role: "warlord"|"pioneer"
      partner: "left"|"right"|None     拓荒者队友所在位置
      last_by: "left"|"right"|"me"|None  当前要压的牌是谁出的
      counts: {"left": int, "right": int}  各家剩余张数
      jokers_played: {"sj": bool, "bj": bool}
    """
    ctx = dict(ctx or {})
    hand = sorted(parse_rank(c) for c in hand)
    role = ctx.get("role") or "pioneer"
    partner = ctx.get("partner")
    last_by = ctx.get("last_by")
    counts = ctx.get("counts") or {}
    left_n = counts.get("left", 99)
    right_n = counts.get("right", 99)

    # 对手剩余最少张数
    opp_counts = []
    team_counts = []
    for seat, n in (("left", left_n), ("right", right_n)):
        if role == "pioneer" and seat == partner:
            team_counts.append(n)
        else:
            opp_counts.append(n)
    min_opp = min(opp_counts) if opp_counts else 99
    min_team = min(team_counts) if team_counts else 99

    combos = all_combos(hand)

    # ---------- 情况 0：一手出完 ----------
    finishers = [c for c in combos if c.n == len(hand) and (target is None or beats(c, target))]
    if finishers:
        c = finishers[0]
        return Suggestion("play", c.cards, c.kind.value,
                          f"能一次出完全部 {len(hand)} 张牌，直接获胜")

    # ---------- 情况 1：要压的牌是队友出的 ----------
    if target is not None and role == "pioneer" and partner and last_by == partner:
        if min_team <= 2:
            return Suggestion("pass", reason=f"队友只剩 {min_team} 张，让他走，不压队友")
        # 手牌不比队友多（或张数未知）时，用普通牌接过来自己领牌，别习惯性让队友
        if min_team >= 90 or len(hand) <= min_team + 1:
            cheap = [c for c in combos if beats(c, target)
                     and c.kind not in (Kind.BOMB, Kind.ROCKET)]
            if cheap:
                best = min(cheap, key=lambda c: (_card_sum(c.cards) + break_penalty(hand, c.cards), -c.n))
                return Suggestion("play", best.cards, best.kind.value,
                                  f"队友还有 {min_team if min_team < 90 else '?'} 张，我手牌不比他多，"
                                  f"用 {_fmt_combo(best)} 接过来自己领牌")
        return Suggestion("pass", reason="队友手牌更少且正在领牌，让他继续走")

    # ---------- 情况 2：需要压对手的牌 ----------
    if target is not None:
        beaters = [c for c in combos if beats(c, target)]
        if not beaters:
            # 牌不够大，但如果手里有大小王或炸弹一定能压（beaters 空说明真没有）
            reason = f"手里压不过 {_fmt_combo(target)}"
            if target.kind == Kind.SINGLE and ctx.get("hint_pass"):
                reason += "，点「不出」"
            return Suggestion("pass", reason=reason)

        def respond_cost(c: Combo) -> float:
            after = list(hand)
            for x in c.cards:
                after.remove(x)
            cost = _card_sum(c.cards) + break_penalty(hand, c.cards)
            if c.kind == Kind.BOMB:
                # 炸弹的使用门槛：对手快走完了 / 局面关键时便宜，否则很贵
                cost += 60.0 if min_opp > 2 else 18.0
            if c.kind == Kind.ROCKET:
                cost += 70.0 if min_opp > 2 else 22.0
            cost -= _joker_bonus(c.cards, ctx)
            # 压完剩下的大牌 / 牌型越整越好
            cost -= 0.25 * _remaining_strength(after)
            # 对手只剩 1 张时，尽量出高一点压死
            if min_opp == 1 and c.main >= R2:
                cost -= 4.0
            # 打出的牌越多越划算
            cost -= 0.4 * c.n
            return cost

        ranked = sorted(beaters, key=respond_cost)
        best = ranked[0]
        cost = respond_cost(best)
        alts = [{"cards": labels(c.cards), "kind": c.kind.value, "cost": round(respond_cost(c), 1)}
                for c in ranked[1:4]]
        bits = []
        if best.kind == Kind.BOMB:
            bits.append("用炸弹抢回出牌权" + ("（对手快走完了）" if min_opp <= 2 else ""))
        elif best.kind == Kind.ROCKET:
            bits.append("王炸压死" + ("（对手快走完了）" if min_opp <= 2 else ""))
        else:
            bits.append(f"用 {_fmt_combo(best)} 压")
        if min_opp == 1:
            bits.append("对手只剩 1 张，必须压住")
        if _joker_bonus(best.cards, ctx) > 0:
            bits.append("顺便打出还没出过的王")
        if cost > 50 and min_opp > 2 and target.main <= 10:
            # 代价太大（比如拿炸弹/王炸去压小牌），建议过
            return Suggestion(
                "pass",
                reason=f"压 {_fmt_combo(target)} 要动用炸弹/王炸，代价太大（对手还剩 {min_opp} 张），建议不出",
                alts=alts,
            )
        return Suggestion("play", best.cards, best.kind.value, "；".join(bits), alts)

    # ---------- 情况 3：自由出牌（我先手） ----------
    # 3a. 对手只剩 1 张：别出单张送人头，尽量出多张牌型或顶大单
    need_sj, need_bj = _need_jokers(ctx)
    jokers_in_hand = [x for x in hand if x in (SJ, BJ)]

    def lead_cost(c: Combo) -> float:
        avg = _card_sum(c.cards) / c.n
        cost = avg - 0.65 * c.n + break_penalty(hand, c.cards) * 0.8
        if c.kind in (Kind.BOMB, Kind.ROCKET):
            cost += 55.0 if min_opp > 2 else 15.0
        # 任务要求：本局还没出过的王，先手时优先安排打出去（先小王后大王，
        # 单王打单张 / 双王打王炸，都能保住出牌权）
        cost -= _joker_bonus(c.cards, ctx) * 4.0
        # 唯一对子不要拿来“探路”：手里只剩这一对时优先走单张/长牌型，除非对手快走完
        if c.kind == Kind.PAIR and min_opp > 2 and len(hand) > 4:
            _cnt = Counter(hand)
            n_pairs = sum(1 for r, k in _cnt.items() if k == 2 and r not in (SJ, BJ))
            if n_pairs == 1 and _cnt.get(c.main) == 2:
                cost += 5.0
        # 带牌尽量别带 2 / 王
        if c.kind in (Kind.TRIPLE_ONE, Kind.TRIPLE_PAIR):
            extra = [x for x in c.cards if Counter(c.cards)[x] < 3]
            if any(x >= R2 for x in extra) and min_opp > 2:
                cost += 6.0
        # 对手只剩 1 张：单张风险大
        if min_opp == 1 and c.kind == Kind.SINGLE and c.main < R2:
            cost += 20.0
        if min_opp == 1 and c.n >= 2:
            cost -= 6.0
        # 队友只剩 1 张：出小单张让队友走
        if min_team == 1 and c.kind == Kind.SINGLE:
            cost -= 8.0
            cost += CARD_VALUE[c.main] * 0.5
        return cost

    candidates = list(combos)
    if not candidates:
        return Suggestion("pass", reason="没有可出的牌")

    ranked = sorted(candidates, key=lead_cost)
    best = ranked[0]
    reason_bits = []
    if best.kind in (Kind.STRAIGHT, Kind.PAIR_STRAIGHT):
        reason_bits.append("先出长牌型，快速减少手牌")
    elif best.kind == Kind.TRIPLE_ONE or best.kind == Kind.TRIPLE_PAIR:
        reason_bits.append("三带一/三带对，一次走多张")
    elif best.kind in (Kind.BOMB, Kind.ROCKET):
        reason_bits.append("关键时机用炸弹/王炸")
    else:
        reason_bits.append(f"先出小的：{_fmt_combo(best)}")
    if min_team == 1:
        reason_bits.append("队友剩 1 张，出小单张送他走")
    if min_opp == 1:
        reason_bits.append("对手剩 1 张，别出小单张")
    if _joker_bonus(best.cards, ctx) > 0:
        reason_bits.append("关键时机打出王")

    alts = [{"cards": labels(c.cards), "kind": c.kind.value, "cost": round(lead_cost(c), 1)}
            for c in ranked[1:4]]
    return Suggestion("play", best.cards, best.kind.value, "；".join(reason_bits), alts)


def claim_advice(hand, top_cards=None) -> dict:
    """夺权（抢军阀）建议：手牌强就抢，烂就放。

    军阀 20 张（17+3 张底牌）一人打两家，需要大牌/炸弹支撑。
    """
    hand = sorted(parse_rank(c) for c in hand)
    cnt = Counter(hand)
    bombs = sum(1 for r, n in cnt.items() if n == 4)
    has_rocket = bool(cnt.get(SJ) and cnt.get(BJ))
    bj = cnt.get(BJ, 0)
    sj = cnt.get(SJ, 0)
    twos = cnt.get(R2, 0)
    aces = cnt.get(A, 0)
    score = bombs * 6 + (10 if has_rocket else 0) + bj * 5 + sj * 4 + twos * 2.5 + aces * 1.0
    # 高牌扎堆（顺子/连对多）略加分
    combos = all_combos(hand)
    n_long = sum(1 for c in combos if c.kind in (Kind.STRAIGHT, Kind.PAIR_STRAIGHT) and c.n >= 6)
    score += min(3, n_long)
    take = score >= 7.5
    detail = {
        "score": round(score, 1),
        "bombs": bombs, "rocket": has_rocket,
        "big_joker": bj, "small_joker": sj, "twos": twos, "aces": aces,
        "long_combos": n_long,
    }
    if take:
        why = "手里大牌/炸弹够多，抢军阀一人抢先跑完"
    else:
        why = "牌力一般，抢军阀风险大；当拓荒者和队友配合更稳"
    return {"recommend": "warlord" if take else "pass", "reason": why, **detail}


# --------------------------------------------------------------------------
# 记牌：未知牌统计
# --------------------------------------------------------------------------
class DeckKnowledge:
    """维护本局已见牌：我的手牌 + 所有出过的牌 -> 各点数剩余未知张数。"""

    def __init__(self) -> None:
        self.my_hand: list[int] = []
        self.played: list[int] = []
        self.jokers_played = {"sj": False, "bj": False}

    def reset(self) -> None:
        self.my_hand = []
        self.played = []
        self.jokers_played = {"sj": False, "bj": False}

    def set_hand(self, hand) -> None:
        self.my_hand = sorted(parse_rank(c) for c in hand)

    def record_play(self, cards) -> None:
        for c in cards:
            r = parse_rank(c)
            self.played.append(r)
            if r == SJ:
                self.jokers_played["sj"] = True
            elif r == BJ:
                self.jokers_played["bj"] = True

    def unseen(self) -> dict[int, int]:
        cnt = Counter(self.my_hand + self.played)
        return {r: max(0, TOTAL_DECK[r] - cnt.get(r, 0)) for r in TOTAL_DECK}

    def summary(self) -> dict:
        un = self.unseen()
        return {
            "unseen": {LABEL[r]: un[r] for r in sorted(un, reverse=True)},
            "jokers_played": dict(self.jokers_played),
            "played_count": len(self.played),
        }
