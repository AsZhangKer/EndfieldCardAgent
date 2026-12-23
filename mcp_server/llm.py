# -*- coding: utf-8 -*-
"""本地 deepseek-chat（OpenAI 兼容接口）出牌决策。

配置：项目根目录 llm.local.json（已 gitignore）：
  {"base_url":"http://localhost:58378/v1","api_key":"kh_...","model":"deepseek-chat",
   "thinking":{"type":"disabled"},"timeout_s":12,"temperature":0.2}
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.request
from collections import Counter

from . import rules

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CONF_FILE = os.path.join(ROOT, "llm.local.json")

DEFAULT_CONF = {
    "base_url": "http://localhost:58378/v1",
    "api_key": "",
    "model": "deepseek-chat",
    "thinking": {"type": "disabled"},
    "reasoning_effort": None,
    "timeout_s": 6,
    "temperature": 0.2,
    "max_tokens": 500,
}

SYSTEM_PROMPT = (
    "你是《明日方舟：终末地》小游戏「环带斗牌」（三人斗地主玩法）的自动打牌 AI，目标是尽快出完自己的手牌。"
    "牌序：大王>小王>2>A>K>Q>J>10>9>8>7>6>5>4>3，不分花色。"
    "牌型：单张、对子、三张、三带一、三带一对、顺子(≥5张连续单牌，不含2和王)、连对(≥3对连续对子，不含2和王)、炸弹(4张同点)、王炸。"
    "压牌只能同牌型同张数且更大；炸弹压非炸弹，王炸最大；否则只能过牌。"
    "先看三家剩余张数：对手只剩 1~2 张必须压住；队友只剩 1~2 张就让队友走；自己手牌少或有长牌型时优先自己跑掉。"
    "拓荒者同队，但别习惯性让队友：只有队友只剩 1~2 张、你压不过、或只能用炸弹/王压时才让队友；能用普通牌接队友就自己领牌连续出。军阀没有队友，能压就压。"
    "单张压牌按从小到大选能压的普通牌：有 A、2 能压就先用，王留着压 2、残局或收尾，别用王越过 A/2 去压小单张。"
    "自由出牌优先顺子/连对/三带等能多走牌的牌型或小单张；手里只有一个对子、对手牌还多时，别只是为了探路先把这对打掉。"
    "速度优先：立即调用工具 play_cards（cards 为牌面列表）或 pass_turn 下决定，不要长篇分析，reason 不超过 20 字。"
)

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "play_cards",
            "description": "轮到你出牌：打出你选定的牌（必须是你手牌中存在的合法牌型，若在跟牌还必须能压过上家）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "cards": {
                        "type": "array", "items": {"type": "string"},
                        "description": "要打出的牌面文本列表，例如 [\"Q\",\"Q\"]、[\"3\",\"4\",\"5\",\"6\",\"7\"]、[\"大王\",\"小王\"]、[\"10\",\"10\",\"10\",\"4\"]",
                    },
                    "reason": {"type": "string", "description": "不超过25字的理由"},
                },
                "required": ["cards"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "pass_turn",
            "description": "本轮过牌/不出/放弃（压不过、对手是队友、或代价太大时用）。",
            "parameters": {
                "type": "object",
                "properties": {"reason": {"type": "string", "description": "不超过25字的理由"}},
                "required": [],
            },
        },
    },
]


def get_system_prompt(conf: dict | None = None) -> str:
    """返回本次使用的系统提示词：llm.local.json 的 system_prompt 优先，否则内置默认。"""
    conf = conf if conf is not None else load_conf()
    p = conf.get("system_prompt")
    if isinstance(p, str) and p.strip():
        return p
    return SYSTEM_PROMPT


def load_conf() -> dict:
    conf = dict(DEFAULT_CONF)
    try:
        with open(CONF_FILE, "r", encoding="utf-8") as fp:
            conf.update(json.load(fp))
    except Exception:
        pass
    if not conf.get("api_key"):
        conf["api_key"] = os.environ.get("KH_LLM_API_KEY", "")
    return conf


def chat(messages: list[dict], conf: dict | None = None, **over) -> dict:
    """调用 Chat Completions，返回 {content, reasoning, usage, ms, raw}。"""
    conf = conf or load_conf()
    body = {
        "model": conf.get("model", "deepseek-chat"),
        "messages": messages,
        "temperature": over.get("temperature", conf.get("temperature", 0.2)),
        "max_tokens": over.get("max_tokens", conf.get("max_tokens", 400)),
    }
    if conf.get("thinking") is not None:
        body["thinking"] = conf["thinking"]
    if conf.get("reasoning_effort"):
        body["reasoning_effort"] = conf["reasoning_effort"]
    if over.get("use_tools", True):
        body["tools"] = TOOLS
        body["tool_choice"] = "auto"
    url = str(conf["base_url"]).rstrip("/") + "/chat/completions"
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST", headers={
        "Content-Type": "application/json",
        "Authorization": "Bearer " + str(conf.get("api_key", "")),
    })
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=float(conf.get("timeout_s", 12))) as r:
        raw = r.read().decode("utf-8", "replace")
    ms = int((time.time() - t0) * 1000)
    obj = json.loads(raw)
    choice = (obj.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    return {"content": (msg.get("content") or "").strip(),
            "message": msg, "tool_calls": msg.get("tool_calls") or [],
            "finish_reason": choice.get("finish_reason"),
            "reasoning": msg.get("reasoning_content") or "",
            "usage": obj.get("usage") or {}, "ms": ms, "raw": raw[:4000]}


def _parse_json_action(text: str) -> dict:
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    i, j = t.find("{"), t.rfind("}")
    if i < 0 or j <= i:
        raise ValueError(f"回复不是 JSON：{text[:120]}")
    return json.loads(t[i:j + 1])


def _norm_cards(cards) -> list[int]:
    if isinstance(cards, str):
        cards = [x for x in re.split(r"[\s,，]+", cards) if x]
    out = []
    for c in cards or []:
        out.append(rules.parse_rank(str(c).strip()))
    return out


def _relation_cn(seat_role: str | None, my_role: str | None) -> str:
    if not seat_role:
        return "未知身份"
    if my_role == "warlord":
        return "对手(军阀对立面:拓荒者)" if seat_role == "pioneer" else "自己"
    if my_role == "pioneer":
        if seat_role == "pioneer":
            return "队友"
        if seat_role == "warlord":
            return "对手(军阀)"
    return {"warlord": "军阀", "pioneer": "拓荒者"}.get(seat_role, "未知")


def decide_play(hand_ranks: list[int], current: dict | None, roles: dict,
                rules_hint: dict | None = None, conf: dict | None = None,
                counts: dict | None = None) -> dict:
    """让 deepseek-chat 通过 tool calling 决定出牌/过牌；校验通过返回决策，否则 ok=False 交回回退。"""
    conf = conf or load_conf()
    t0 = time.time()
    hand_ranks = [int(r) for r in hand_ranks if r is not None]
    hand_labels = [rules.LABEL[r] for r in hand_ranks]
    my_role = roles.get("me")
    role_cn = {"warlord": "军阀(独自一队)", "pioneer": "拓荒者(与另一名拓荒者是队友)"}.get(my_role, "未知")
    partners = [s for s in ("left", "right")
                if roles.get(s) and roles.get(s) == my_role and my_role == "pioneer"]
    lines = [f"我是：{role_cn}；我的队友座位：{('、'.join(partners) or '无(我是军阀)')}。",
             f"左家身份：{_relation_cn(roles.get('left'), my_role)}；"
             f"右家身份：{_relation_cn(roles.get('right'), my_role)}。",
             f"我的手牌({len(hand_labels)}张)：{' '.join(hand_labels)}。"]
    cnt = counts or {}
    cn = {"left": "左家", "right": "右家"}
    cbits = []
    for seat in ("left", "right"):
        n = cnt.get(seat)
        sr = roles.get(seat)
        rel = _relation_cn(sr, my_role) if sr else ""
        if n is not None:
            cbits.append(f"{cn[seat]}({rel or '身份未知'})剩 {n} 张")
        elif sr:
            cbits.append(f"{cn[seat]}({rel})")
    if cbits:
        lines.append("其他两家：" + "；".join(cbits) + "。")
        opp_low = [s for s in ("left", "right") if cnt.get(s) is not None and cnt.get(s) <= 2
                   and not (my_role == "pioneer" and roles.get(s) == "pioneer")]
        if opp_low:
            lines.append("⚠ 有对手只剩 1~2 张：" + "、".join(cn[s] for s in opp_low) +
                         "，必须压住他们，别过牌！")
        mate_n = [cnt.get(s) for s in ("left", "right")
                  if my_role == "pioneer" and roles.get(s) == "pioneer" and cnt.get(s) is not None]
        if mate_n:
            mn = max(mate_n)
            mine = len(hand_labels)
            if mn <= 2:
                lines.append(f"队友只剩 {mn} 张：一律让队友走，别压。")
            elif mine <= mn + 1:
                lines.append(f"队友还有 {mn} 张、你有 {mine} 张：你手牌不比队友多，能压过队友就接过来自己领牌尽快走完。")
            else:
                lines.append(f"队友还有 {mn} 张、你有 {mine} 张：队友牌明显更少且在领牌，尽量别抢队友的牌，除非能一手出完或必须拦对手。")
    target_combo = None
    if current and all(r is not None for r in (current.get("cards") or [])):
        target_combo = rules.classify(current["cards"])
    if current and current.get("cards"):
        by = current.get("by")
        rel = _relation_cn(roles.get(by), my_role) if by else "上家"
        kind = f"{target_combo.kind.value} " if target_combo else ""
        labels = [rules.LABEL[r] if r is not None else "?" for r in current["cards"]]
        lines.append(f"现在轮到我，需要压过：{by}({rel}) 出的 {kind}{' '.join(labels)}。")
        lines.append("（若压不过或决定不压，调用 pass_turn。）")
    else:
        lines.append("现在轮到我自由出牌（没有要压的牌，上一手已结束/两家都过），请选择任意合法牌型调用 play_cards。")
    # 不把保守的本地规则建议塞给模型，避免它跟着过度过牌；规则只作失败回退
    lines.append("请调用工具 play_cards 或 pass_turn 做出决定，不要用文本回复。")
    user_msg = chr(10).join(lines)
    messages = [{"role": "system", "content": get_system_prompt(conf)},
                {"role": "user", "content": user_msg}]
    last_err = ""
    attempts = 0

    def _validate(name: str, args: dict):
        act = None
        if name == "pass_turn":
            act = "pass"
            return {"action": "pass", "cards": [], "ranks": [], "reason": str(args.get("reason", ""))[:80]}
        if name != "play_cards":
            raise ValueError(f"未知工具 {name}")
        ranks = _norm_cards(args.get("cards"))
        if not ranks:
            raise ValueError("play_cards 的 cards 为空")
        hand_cnt = Counter(hand_ranks)
        need_cnt = Counter(ranks)
        for r, n in need_cnt.items():
            if hand_cnt.get(r, 0) < n:
                raise ValueError(f"手牌不够：要 {rules.LABEL.get(r, r)}x{n}，只有 {hand_cnt.get(r, 0)}")
        combo = rules.classify(ranks)
        if combo is None:
            raise ValueError(f"{[rules.LABEL.get(r, r) for r in ranks]} 不是合法牌型")
        if target_combo is not None and not rules.beats(combo, target_combo):
            raise ValueError(f"{combo.kind.value} {combo.cards} 压不过上家 {target_combo.kind.value} {target_combo.cards}")
        return {"action": "play", "cards": [rules.LABEL[r] for r in sorted(ranks)],
                "ranks": sorted(ranks), "kind": combo.kind.value,
                "reason": str(args.get("reason", ""))[:80]}

    for attempts in range(1, 3):
        try:
            resp = chat(messages, conf)
        except Exception as e:
            return {"ok": False, "error": f"接口失败: {type(e).__name__}: {e}",
                    "ms": int((time.time() - t0) * 1000), "model": conf.get("model")}
        calls = resp.get("tool_calls") or []
        if not calls:
            last_err = f"模型未调用工具（content={resp.get('content','')[:80]!r} finish={resp.get('finish_reason')}）"
            if resp.get("finish_reason") == "length":
                break  # 思考把 token 用光：立即回退规则，别重试拖超时
            messages.append({"role": "assistant", "content": resp.get("content") or ""})
            messages.append({"role": "user", "content": "请直接调用工具 play_cards 或 pass_turn，不要只回复文字。"})
            continue
        call = calls[0]
        fn = call.get("function") or {}
        name = fn.get("name") or ""
        try:
            args = json.loads(fn.get("arguments") or "{}")
            if not isinstance(args, dict):
                raise ValueError("arguments 不是对象")
        except Exception as e:
            args = None
            err = f"工具参数解析失败: {e}"
        else:
            try:
                parsed = _validate(name, args)
                parsed.update({"ok": True, "ms": int((time.time() - t0) * 1000),
                               "llm_ms": resp["ms"], "attempts": attempts,
                               "model": conf.get("model"), "tool": name,
                               "user_msg": user_msg[:600]})
                return parsed
            except Exception as e:
                err = f"{type(e).__name__}: {e}"
        last_err = err
        # 标准工具错误回喂，让模型重试
        assistant_msg = {"role": "assistant", "content": None, "tool_calls": calls}
        messages.append(assistant_msg)
        for c in calls:
            messages.append({"role": "tool", "tool_call_id": c.get("id", "call_0"),
                             "content": f"调用无效：{err}。请重新调用合法工具。"})
    return {"ok": False, "error": f"LLM 工具调用无效: {last_err}",
            "ms": int((time.time() - t0) * 1000), "attempts": attempts,
            "model": conf.get("model")}


def health() -> dict:
    conf = load_conf()
    t0 = time.time()
    try:
        r = chat([{"role": "user", "content": '只输出 {"ok":true} 的 JSON'}], conf, max_tokens=30)
        return {"ok": True, "model": conf.get("model"), "ms": r["ms"],
                "reply": r["content"][:80], "base_url": conf.get("base_url")}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}", "base_url": conf.get("base_url"),
                "ms": int((time.time() - t0) * 1000)}
