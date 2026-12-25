# -*- coding: utf-8 -*-
"""自动进游戏导航 + 夺权（抢夺上位）监视决策。

- enter_game(mode): 用 OCR 找按钮文字 + 实时阶段像素判定，从活动中心/大厅/结算/快速匹配
  任何菜单页点进牌桌（mode="train" 训练模式 / "pvp" 玩家匹配）。绝不点「组队参与」。
- auto_claim(): 放牌桌后实时监视（不停抓屏 ~30fps，不写盘），
  1) 认准「起始夺权玩家」高亮（左/右/我）；
  2) 发牌结束第一刻（17 张手牌齐全）立即用规则算是否夺权；
  3) 轮到我亮出「放弃 / 夺权」按钮时立刻点击执行（考虑顺序：非起始且前面已有人亮标→放弃）；
  4) 全员放弃触发重新发牌时自动复位重来，直到有人成为军阀进入出牌阶段。
"""
from __future__ import annotations

import os
import time

from . import eventlog, paths, vision, winio
from .ocr import get_bridge

# 固定按钮点击点（1600×900 实测）
CLAIM_BTN = (1390, 826)      # 右下绿色「夺权」
PASS_BTN = (265, 826)        # 左下深灰/橙色「放弃」或「不出」
PLAY_BTN = (1400, 835)       # 右下橄榄「出牌」
CONFIRM_TRAIN_BTN = (940, 583)
RIGHT_CARD_BTN = (1372, 552)  # 快速匹配页右侧「环带斗牌」卡片


def _log(msg: str, kind: str = "nav", **data) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)
    eventlog.emit(kind, msg, **data)


def _center(line) -> tuple[int, int]:
    return int(line.cx), int(line.cy)


def _find(lines, *subs: str, exclude=None, pred=None):
    for ln in lines:
        t = ln.text.replace(" ", "")
        if exclude and any(e in t for e in exclude):
            continue
        if any(s in t for s in subs) or (pred is not None and pred(t)):
            return ln
    return None


def enter_game(mode: str = "train", timeout_s: float = 60.0) -> dict:
    """从任意界面导航进牌桌。返回 {ok, where, phase, actions, elapsed}。"""
    t0 = time.time()
    actions: list[str] = []
    br = get_bridge()
    lines = []
    last_ocr = 0.0
    last_phase = ""
    ocr_warm = False
    confirm_until = 0.0  # 确认训练模式后短暂冷却，避免过渡期重复点击
    train_clicked = False
    last_click_key = None
    repeat_clicks = 0
    click_error = ""

    while time.time() - t0 < timeout_s:
        if time.time() < confirm_until:
            time.sleep(0.12)
            continue
        f = winio.capture(require_foreground=False)
        st = vision.analyze_fast(f.frame)
        phase = st["phase"]
        if phase != last_phase:
            _log(f"界面状态：{phase}（手牌 {st['n_hand']} 张）", "phase")
            last_phase = phase
        # 已经在牌桌（夺权前/发牌/夺权/出牌）→ 成功
        if phase in ("start_select", "dealing", "claim", "claim_wait", "claim_explain", "playing"):
            return {"ok": True, "where": "table", "phase": phase, "actions": actions,
                    "elapsed": round(time.time() - t0, 2)}
        # 菜单页：OCR（0.35s 内复用缓存，避免频繁起 OCR）
        now = time.time()
        if not lines or now - last_ocr > 0.30:
            lines = br.ocr(f.frame, scale=1.0)
            last_ocr = now
            if not ocr_warm and lines:
                ocr_warm = True
        texts = [ln.text.replace(" ", "") for ln in lines]
        joined = "|".join(texts)

        def fail_result(msg: str) -> dict:
            return {"ok": False, "error": msg, "phase": phase, "actions": actions,
                    "elapsed": round(time.time() - t0, 2)}

        def tap_line(ln, what: str) -> bool:
            nonlocal last_click_key, repeat_clicks, click_error
            key = (what, int(ln.cx), int(ln.cy), joined[:100])
            if key == last_click_key:
                repeat_clicks += 1
            else:
                last_click_key = key
                repeat_clicks = 1
            if repeat_clicks >= 5:
                click_error = (
                    f"同一位置连续 {repeat_clicks} 次点击「{ln.text.strip()}」"
                    f"({ln.cx},{ln.cy}) 后画面仍无变化；请确认已同意管理员权限(UAC)、"
                    "游戏为 1600×900 窗口化且未被遮挡")
                _log(click_error, "click_error", clicked=what, ok=False)
                return False
            r = winio.click_frame(f, ln.cx, ln.cy)
            actions.append(what)
            if not r.get("ok"):
                click_error = str(r.get("error") or "未知错误")
                _log(f"点击「{ln.text.strip()}」({ln.cx},{ln.cy}) 失败：{click_error}",
                     "click_error", clicked=what, ok=False)
                return False
            _log(f"点击「{ln.text.strip()}」({ln.cx},{ln.cy}) → {what}（{r.get('via')}）",
                 "click", clicked=what, via=r.get("via"))
            return True

        # 1) 训练模式确认弹窗
        if "是否确认" in joined or "确认进入" in joined or "训练模式主要" in joined:
            r = winio.click_frame(f, *CONFIRM_TRAIN_BTN)
            actions.append("确认训练模式")
            if not r.get("ok"):
                return fail_result(f"点击确认训练模式失败：{r.get('error') or '未知错误'}")
            _log("弹窗确认进入训练模式", "click", clicked="确认训练模式", via=r.get("via"))
            confirm_until = time.time() + 1.6
            lines = []
            time.sleep(0.35)
            continue
        # 2) 结算页：再来一局（train/pvp 都先试这个直接重开）
        ln = _find(lines, "再来一局")
        if ln is not None:
            if not tap_line(ln, "再来一局"):
                return fail_result(f"点击「再来一局」失败：{click_error}")
            lines = []
            time.sleep(0.5)
            continue
        # 3) 活动详情页（幸运萝卜...）→ 前往
        ln_go = _find(lines, "前往")
        if ln_go is not None:
            hint = any(("幸运萝卜" in t or "妙趣游乐" in t or "游乐挑战" in t)
                       for ln_, t in zip(lines, texts) if ln_.cx > 420)
            if hint:
                if not tap_line(ln_go, "前往活动"):
                    return fail_result(f"点击「前往活动」失败：{click_error}")
                lines = []
                time.sleep(0.5)
                continue
            ln_lucky = _find(lines, "幸运萝卜", "妙趣游乐")
            if ln_lucky is not None:
                if not tap_line(ln_lucky, "选择幸运萝卜活动"):
                    return fail_result(f"点击「幸运萝卜」失败：{click_error}")
                lines = []
                time.sleep(0.4)
                continue
        # 4) 快速匹配页（含 训练模式 / 快速匹配 / SELECTED）
        ln_train = _find(lines, "训练模式", exclude=("是否确认", "主要用于"))
        is_fast_match = (ln_train is not None) or ("快速匹配" in joined) or \
                        _find(lines, "SELECTED") is not None or ("巫数乱斗" in joined)
        if is_fast_match:
            # 必须确认底部详情写的是环带斗牌（含“拓荒者/军阀”），仅看到 SELECTED 不够
            desc_ok = any(("拓荒者" in t or "军阀" in t) for t in texts)
            if not desc_ok:
                # 左下说明字号小，整图 OCR 偶尔漏；放大该区域再确认一次
                h, w = f.frame.shape[:2]
                sub = f.frame[int(h * 0.77):int(h * 0.95), 0:int(w * 0.56)]
                sub_txt = "".join(x.text.replace(" ", "") for x in br.ocr(sub, scale=1.6))
                desc_ok = ("拓荒者" in sub_txt or "军阀" in sub_txt)
            if not desc_ok:
                r = winio.click_frame(f, *RIGHT_CARD_BTN)
                actions.append("点选 环带斗牌 卡片")
                if not r.get("ok"):
                    return fail_result(f"点击「环带斗牌」卡片失败：{r.get('error') or '未知错误'}")
                _log("未确认选中环带斗牌（未见拓荒者/军阀说明），点击右侧卡片", "click",
                     clicked="环带斗牌卡片", via=r.get("via"))
                lines = []
                time.sleep(0.45)
                continue
            # 训练模式只点一次：选中后按钮文字仍会留在页面上，反复点会卡死在这里
            if mode == "train" and ln_train is not None and not train_clicked:
                if not tap_line(ln_train, "训练模式"):
                    return fail_result(f"点击「训练模式」失败：{click_error}")
                train_clicked = True
                lines = []
                time.sleep(0.5)
                continue
            ln_start = _find(lines, "开始匹配")
            if ln_start is not None:
                if not tap_line(ln_start, "开始匹配"):
                    return fail_result(f"点击「开始匹配」失败：{click_error}")
                lines = []
                time.sleep(0.6)
                continue
        # 5) 环带斗牌活动页（含 开始匹配；排除组队参与）
        ln_start = _find(lines, "开始匹配", exclude=("组队参与",))
        if ln_start is not None:
            if not tap_line(ln_start, "开始匹配"):
                return fail_result(f"点击「开始匹配」失败：{click_error}")
            lines = []
            time.sleep(0.6)
            continue
        # 6) 活动中心列表：选 幸运萝卜
        ln_lucky = _find(lines, "幸运萝卜", "妙趣游乐")
        if ln_lucky is not None:
            if not tap_line(ln_lucky, "选择幸运萝卜活动"):
                return fail_result(f"点击「幸运萝卜」失败：{click_error}")
            lines = []
            time.sleep(0.4)
            continue
        # 7) 匹配成功/加载过渡：等画面自己变
        time.sleep(0.20)

    return {"ok": False, "error": f"{timeout_s}s 内未进入牌桌", "phase": last_phase,
            "actions": actions, "elapsed": round(time.time() - t0, 2)}


EXIT_BTN = (93, 32)          # 牌桌左上角「离场」

MENU_MARKERS = ("开始匹配", "组队参与", "快速匹配", "游乐挑战", "幸运萝卜",
                "妙趣游乐", "前往大厅", "再来一局")


def leave_game(timeout_s: float = 25.0) -> dict:
    """离场：点牌桌左上「离场」并处理确认弹窗，回到活动页/大厅算成功。"""
    t0 = time.time()
    br = get_bridge()
    actions: list[str] = []
    lines = []
    last_ocr = 0.0
    last_info = ""
    while time.time() - t0 < timeout_s:
        try:
            f = winio.capture(require_foreground=False)
        except Exception:
            time.sleep(0.1)
            continue
        st = vision.analyze_fast(f.frame)
        phase = st["phase"]
        now = time.time()
        if not lines or now - last_ocr > 0.30:
            lines = br.ocr(f.frame, scale=1.0)
            last_ocr = now
        texts = [ln.text.replace(" ", "") for ln in lines]
        joined = "|".join(texts)
        # 已回到活动页 / 大厅（注意排除牌桌上的「离场」）
        if any(m in joined for m in MENU_MARKERS):
            _log(f"已离场回到菜单页（{next(m for m in MENU_MARKERS if m in joined)}）", "nav")
            return {"ok": True, "actions": actions, "elapsed": round(time.time() - t0, 2),
                    "phrase": next(m for m in MENU_MARKERS if m in joined)}
        # 离场确认弹窗：整段提示可能是一行长句，确认按钮固定在 (940,583)
        if ("确认离场" in joined or "无法再次回到该对局" in joined) and "取消" in joined:
            winio.click_frame(f, CONFIRM_TRAIN_BTN[0], CONFIRM_TRAIN_BTN[1])
            actions.append("确认离场")
            _log(f"弹窗点击【确认】离场 ({CONFIRM_TRAIN_BTN[0]},{CONFIRM_TRAIN_BTN[1]})", "click",
                 clicked="确认离场")
            lines = []
            time.sleep(0.55)
            continue
        # 牌桌左上「离场」按钮（OCR 认到才点，避免误触）
        ln_exit = _find(lines, "离场", exclude=("是否", "确认"))
        if ln_exit is not None and ln_exit.cy < 120:
            winio.click_frame(f, *EXIT_BTN)
            actions.append("点击离场")
            _log(f"点击左上角「{ln_exit.text.strip()}」按钮 ({EXIT_BTN[0]},{EXIT_BTN[1]})", "click",
                 clicked="离场按钮")
            lines = []
            time.sleep(0.55)
            continue
        # 结算页兜底：前往大厅
        ln_lobby = _find(lines, "前往大厅", "返回大厅")
        if ln_lobby is not None:
            winio.click_frame(f, ln_lobby.cx, ln_lobby.cy)
            actions.append("前往大厅")
            _log("结算页点击「前往大厅」", "click", clicked="前往大厅")
            lines = []
            time.sleep(0.6)
            continue
        # 没有可识别文案时若仍在牌桌，等待弹窗/过渡
        if not lines and phase in ("playing", "claim", "claim_wait", "claim_explain"):
            time.sleep(0.15)
        else:
            time.sleep(0.18)
        if phase != last_info:
            last_info = phase
    return {"ok": False, "error": f"{timeout_s}s 内未确认离场", "actions": actions,
            "elapsed": round(time.time() - t0, 2)}


ME_CLAIM_DELAY_S = 3.25  # 起始夺权是自己时，按钮出现过早，首次点夺权前先等 3.25s


def claim_state_machine_step(st: dict, mem: dict) -> list[str]:
    """处理一帧夺权状态（可离线重放/单测）。返回要执行的动作列表。

    mem 字段：start_seat, decided, want, decide_reason, clicked, redeals, hand...
    """
    events: list[str] = []
    phase = st["phase"]
    now = time.time()
    # 起始夺权玩家高亮（需连续 2 帧一致防抖）
    hl = st.get("start_highlight")
    if phase == "start_select" and hl:
        prev = mem.get("hl_prev")
        if prev == hl:
            if mem.get("start_seat") != hl:
                mem["start_seat"] = hl
                events.append(f"起始夺权玩家：{hl}")
        mem["hl_prev"] = hl
    # 发牌结束第一刻：必须 17 张齐全、全部识别且连续稳定 ≥0.18s 才判断（防发牌未停稳读半手）
    if phase in ("claim", "claim_wait", "claim_explain") and mem.get("decided") is None:
        ranks = st.get("hand_ranks") or []
        ok_hand = (st.get("n_hand", 0) == 17 and len(ranks) == 17
                   and all(r is not None for r in ranks))
        sig = tuple(ranks) if ok_hand else None
        if sig is not None:
            if mem.get("pending_sig") != sig:
                mem["pending_sig"] = sig
                mem["pending_since"] = now
            elif now - float(mem.get("pending_since", now)) >= 0.18:
                mem["hand"] = [int(r) for r in ranks]
                dec = vision.claim_decision(mem["hand"], mem.get("start_seat"), False, False)
                mem["decided"] = dec
                mem["want"] = dec["action"] == "warlord"
                events.append(
                    f"发牌结束 手牌{len(ranks)}张：{' '.join(st.get('hand', []))} | "
                    f"倾向:{'夺权' if mem['want'] else '放弃'}（{dec['reason']}）")
        else:
            mem["pending_sig"] = None

    # 起始夺权是我：从首次看到我的夺权按钮画面开始计时，首次夺权延迟 3.25s 再点
    if (phase == "claim" and st.get("my_turn") and mem.get("start_seat") == "me"
            and int(mem.get("claim_clicks", 0)) == 0
            and mem.get("me_claim_since") is None):
        mem["me_claim_since"] = now

    # 上一轮夺权已点过，且我的按钮已经消失 ≥0.18s：允许下一次夺权机会再次点击
    # （例如我夺权后别人又夺权，游戏再次轮到我夺权；过渡画面 / claim 阶段都算按钮已消失）
    if mem.get("clicked"):
        my_claim_turn = (phase == "claim" and bool(st.get("my_turn")))
        if (not my_claim_turn) and phase != "playing":
            if mem.get("turn_left_since") is None:
                mem["turn_left_since"] = now
            elif now - float(mem["turn_left_since"]) >= 0.18:
                mem["clicked"] = False
                mem["turn_left_since"] = None
                mem["claim_round"] = int(mem.get("claim_round", 0)) + 1
                events.append("本轮夺权结束，等待下一次夺权机会")
        else:
            mem["turn_left_since"] = None

    # 轮到我夺权（按钮亮起）：沿用发牌结束稳定后的决定，避免按钮瞬间重读漏牌翻案
    if phase == "claim" and st.get("my_turn") and not mem.get("clicked"):
        cl = st.get("claim") or {}
        pills_any = bool(cl.get("pill_left") or cl.get("pill_right"))
        if not mem.get("decided"):
            # 必须等发牌完成且 17 张全识别稳定后才允许点夺权，不拿半手牌/带问号的牌乱判
            return events
        dec = dict(mem["decided"])
        dec["start_seat"] = mem.get("start_seat")
        dec["earlier_claimed"] = pills_any
        if dec.get("action") == "warlord" and pills_any:
            dec["reason"] = (dec.get("reason") or "") + "（顺位靠后仍尝试夺权）"
        clicks = int(mem.get("claim_clicks", 0))
        if dec.get("action") == "warlord" and mem.get("start_seat") == "me" and clicks == 0:
            since = mem.get("me_claim_since")
            if since is None:
                since = now
                mem["me_claim_since"] = now
            remain = ME_CLAIM_DELAY_S - (now - float(since))
            if remain > 0:
                if not mem.get("me_delay_logged"):
                    mem["me_delay_logged"] = True
                    events.append(
                        f"起始夺权是我，按钮出现过早，等待 {ME_CLAIM_DELAY_S:.2f}s 后再点【夺权】")
                return events
        if clicks > 0:
            dec["reason"] = (dec.get("reason") or "") + f"（第 {clicks + 1} 次夺权仍继续抢）"
        mem["clicked"] = True
        mem["claim_acted"] = True
        mem["claim_clicks"] = clicks + 1
        mem["final"] = dec
        mem["turn_left_since"] = None
        prefix = "再次轮到我夺权" if clicks > 0 else "轮到我夺权"
        events.append(f"{prefix} → {'点击【夺权】' if dec['action']=='warlord' else '点击【放弃】'}"
                      f"（{dec['reason']}）")
        return events + [dec["action"]]

    # 全员放弃 → 重新发牌（本轮已行动过，又连续 ≥0.35s 处于选起始/发牌阶段才算）
    if mem.get("claim_acted") and phase in ("start_select", "dealing"):
        if mem.get("redeal_since") is None:
            mem["redeal_since"] = now
        if now - float(mem["redeal_since"]) >= 0.35:
            mem["redeals"] = int(mem.get("redeals", 0)) + 1
            events.append(f"全员放弃 → 重新发牌（第 {mem['redeals']} 次重发），重新判断")
            mem["start_seat"] = None
            mem["decided"] = None
            mem["want"] = None
            mem["clicked"] = False
            mem["final"] = None
            mem["hand"] = None
            mem["hl_prev"] = None
            mem["pending_sig"] = None
            mem["redeal_since"] = None
            mem["redeal_counted"] = True
            mem["me_claim_since"] = None
            mem["me_delay_logged"] = False
            mem["turn_left_since"] = None
            mem["claim_clicks"] = 0
            mem["claim_round"] = 0
            mem["claim_acted"] = False
            return events
    else:
        mem["redeal_since"] = None
    return events


def auto_claim(dry_run: bool = False, timeout_s: float = 50.0) -> dict:
    """实时监视牌桌直到完成夺权决定（轮到自己立即点按钮）。"""
    import cv2
    shots_dir = os.path.join(paths.app_dir(), "mcp_server", "shots")
    os.makedirs(shots_dir, exist_ok=True)
    t0 = time.time()
    mem: dict = {}
    log: list[str] = []
    last_phase = ""
    while time.time() - t0 < timeout_s:
        try:
            f = winio.capture(require_foreground=False)
        except Exception as e:
            time.sleep(0.1)
            continue
        st = vision.analyze_fast(f.frame)
        phase = st["phase"]
        if phase != last_phase:
            _log(f"牌桌状态：{phase}", "phase")
            last_phase = phase
        was_decided = mem.get("decided") is not None
        ev = claim_state_machine_step(st, mem)
        for e in ev:
            log.append(e)
            _log(e, "claim")
        if not was_decided and mem.get("decided") is not None:
            try:
                cv2.imencode(".png", f.frame)[1].tofile(
                    os.path.join(shots_dir, "auto_claim_dealend.png"))
            except Exception:
                pass
        act = None
        if ev and ev[-1] in ("warlord", "pass"):
            act = ev[-1]
        if act:
            try:
                cv2.imencode(".png", f.frame)[1].tofile(
                    os.path.join(shots_dir, "auto_claim_before_click.png"))
            except Exception:
                pass
            mem["redeal_counted"] = False
            if dry_run:
                return {"ok": True, "dry_run": True, "action": act, "log": log,
                        "state": {"hand": st.get("hand"), "start_seat": mem.get("start_seat"),
                                  "pills": st.get("claim")}, "elapsed": round(time.time() - t0, 2)}
            x, y = CLAIM_BTN if act == "warlord" else PASS_BTN
            r = winio.click_frame(f, x, y)
            _log(f"已点击 {'夺权' if act=='warlord' else '放弃'} 按钮 ({x},{y})", "click",
                 clicked=act, ok=r.get("ok"))
            time.sleep(0.65)
            try:
                f_chk = winio.capture(require_foreground=False)
                st_chk = vision.analyze_fast(f_chk.frame)
                if st_chk["phase"] == "claim" and st_chk.get("my_turn"):
                    # 还在按钮阶段 → 刚才没生效（按钮未出现/动画中），允许重试点击
                    mem["clicked"] = False
                    mem["final"] = None
                    _log("点击后仍停在夺权按钮画面，稍后重试点击", "claim")
                else:
                    # 之前没人亮标，我放弃可能导致全员放弃 → 等待重发牌
                    if act == "pass" and not (st.get("claim", {}).get("pill_left") or
                                              st.get("claim", {}).get("pill_right")):
                        mem["maybe_redeal"] = True
            except Exception:
                pass
        if phase == "playing" and st.get("n_hand", 0) > 0:
            return {"ok": True, "result": "playing", "log": log,
                    "start_seat": mem.get("start_seat"),
                    "final": mem.get("final"),
                    "roles": st.get("roles"),
                    "hand": st.get("hand"),
                    "elapsed": round(time.time() - t0, 2)}
        time.sleep(0.015)
    return {"ok": False, "error": f"{timeout_s}s 内未完成夺权", "log": log, "elapsed": round(time.time() - t0, 2)}
