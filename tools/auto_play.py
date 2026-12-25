# -*- coding: utf-8 -*-
"""自动刷人机（训练模式）对局：入局→夺权→整局按规则建议出牌/过牌→结算记胜负→再来一局。

用法： python tools/auto_play.py [轮数=5] [每局最长秒=240]
结果： logs/auto_play_stats.jsonl（逐局） + 汇总打印（胜率/耗时/异常）。
"""
from __future__ import annotations

import json
import os
import cv2
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from mcp_server import actions, llm, nav, paths, rules, vision, winio  # noqa: E402
from mcp_server.ocr import get_bridge  # noqa: E402

ROOT = paths.app_dir()
SHOTS = os.path.join(ROOT, "mcp_server", "shots")
STATS = os.path.join(ROOT, "logs", "auto_play_stats.jsonl")
STOP_NEXT_FILE = os.path.join(ROOT, "logs", ".stop_after_round")
WIN_PHRASES = {"warlord": ("军阀胜利", "军阀获胜", "军 阀 胜 利"),
               "pioneer": ("拓荒者胜利", "拓荒者获胜", "拓 荒 者 胜 利")}


def _log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _winner_from_text(joined: str) -> str | None:
    for seat, phrases in WIN_PHRASES.items():
        if any(p in joined for p in phrases):
            return seat
    if "军阀胜利" in joined:
        return "warlord"
    return None


def _ocr_join(br, frame) -> tuple[str, list]:
    lines = br.ocr(frame, scale=1.0, timeout=5.0)
    return "".join(ln.text.replace(" ", "").replace("　", "") for ln in lines), lines


def _stab_state(br=None, tries: int = 12):
    """抓一帧；轮到我时若有未识别，短重试等动画结束。"""
    f = winio.capture(require_foreground=False)
    st = vision.analyze_fast(f.frame)
    if st["phase"] != "playing" or not st["my_turn"]:
        return f, st
    cur = st.get("current")
    ranks = st.get("hand_ranks") or []
    for _ in range(tries):
        bad = any(r is None for r in ranks) or (cur and any(r is None for r in cur["cards"]))
        if not bad:
            break
        time.sleep(0.08)
        f = winio.capture(require_foreground=False)
        st = vision.analyze_fast(f.frame)
        if st["phase"] != "playing" or not st["my_turn"]:
            break
        cur = st.get("current")
        ranks = st.get("hand_ranks") or []
    return f, st


def _read_counts_br(br, frame):
    """读左右两家剩余张数：分别 OCR 名牌下缘的数字行（取最靠下的纯数字行）。"""
    h, w = frame.shape[:2]
    sx, sy = w / 1600.0, h / 900.0
    out = {}
    for seat, (x1, y1, x2, y2) in (("left", (105, 500, 235, 572)),
                                   ("right", (1385, 500, 1525, 572))):
        crop = frame[int(y1 * sy):int(y2 * sy), int(x1 * sx):int(x2 * sx)]
        if crop.size == 0:
            continue
        try:
            best = None
            for ln in br.ocr(crop, scale=2.0, timeout=1.5):
                ds = "".join(ch for ch in ln.text if ch.isdigit())
                if 1 <= len(ds) <= 2 and ln.cy >= crop.shape[0] * 0.45:
                    if best is None or ln.cy > best[0]:
                        best = (ln.cy, int(ds))
            if best is not None:
                out[seat] = best[1]
        except Exception:
            pass
    return out

def _advice_for(st: dict, use_llm: bool = True, counts: dict | None = None):
    """返回 (kind, payload, meta)。优先 deepseek-chat 决策，失败/非法回退本地规则。"""
    ranks = [r for r in (st.get("hand_ranks") or []) if r is not None]
    cur = st.get("current")
    if not ranks:
        return "unknown", "手牌为空/未识别", {"src": "none"}
    if cur:
        if any(r is None for r in cur["cards"]):
            return "unknown_target", "上家牌有未识别", {"src": "none"}
        combo = rules.classify(cur["cards"])
        if combo is None:
            return "unknown_target", f"上家牌非法牌型 {cur.get('labels')}", {"src": "none"}
    else:
        combo = None
    roles = st.get("roles") or {}
    me = roles.get("me")
    partner = None
    if me == "pioneer":
        if roles.get("left") == "pioneer":
            partner = "left"
        elif roles.get("right") == "pioneer":
            partner = "right"
    ctx = {"role": me, "partner": partner, "last_by": cur["by"] if cur else None,
           "counts": counts or {}, "jokers_played": {"sj": True, "bj": True}}
    adv = rules.advise(ranks, combo, ctx)
    hint = adv.as_dict()
    if use_llm:
        d = llm.decide_play(ranks, cur, roles, hint, counts=counts)
        if d.get("ok"):
            meta = {"src": "llm", "reason": d.get("reason"), "ms": d.get("ms"),
                    "kind": d.get("kind"), "llm_err": None,
                    "hint": [hint.get("action"), hint.get("cards")]}
            if d["action"] == "play":
                return "play", d["cards"], meta
            return "pass", None, meta
        meta = {"src": "rules_fallback", "llm_err": d.get("error"), "ms": d.get("ms")}
    else:
        meta = {"src": "rules"}
    # 规则兜底 / 无 LLM
    if any(r is None for r in (st.get("hand_ranks") or [])):
        if cur:
            return "pass", None, meta
        return "lead_fallback", rules.LABEL[min(ranks)], meta
    if adv.action == "play" and adv.cards:
        return "play", [rules.LABEL[x] for x in adv.cards], meta
    return "pass", None, meta


def play_round(round_no: int, max_play_s: float = 240.0, mode: str = "train",
               requeue: bool = True) -> dict:
    t_start = time.time()
    br = get_bridge()
    rec = {"round": round_no, "mode": mode, "ok": False, "winner": None, "my_role": None,
           "win": None, "claim_action": None, "claim_reason": None,
           "n_actions": 0, "errors": [], "events": []}
    # 1) 进牌桌（若当前不在牌桌阶段）
    f = winio.capture(require_foreground=False)
    st = vision.analyze_fast(f.frame)
    if st["phase"] not in ("start_select", "dealing", "claim", "claim_wait", "claim_explain", "playing"):
        r = nav.enter_game(mode=mode, timeout_s=(150 if mode == "pvp" else 45))
        rec["enter"] = {k: r.get(k) for k in ("ok", "phase", "elapsed")}
        if not r.get("ok"):
            rec["errors"].append(f"enter fail: {r.get('error')}")
            return rec
    # 2) 夺权（若已进入 playing 会立刻返回）
    r2 = nav.auto_claim(dry_run=False, timeout_s=50)
    fin = r2.get("final") or {}
    rec["claim_ok"] = r2.get("ok")
    rec["claim_action"] = fin.get("action")
    rec["claim_reason"] = fin.get("reason")
    rec["start_seat"] = r2.get("start_seat")
    if not r2.get("ok"):
        rec["errors"].append(f"claim fail: {r2.get('error')}")
        return rec
    rec["my_role"] = (r2.get("roles") or {}).get("me")
    # 3) 出牌循环 + 等待结算
    t0 = time.time()
    last_ocr = 0.0
    joined = ""
    last_joined_ns = ""
    saw_win_text = None
    menu_since = None
    while time.time() - t0 < max_play_s:
        f = winio.capture(require_foreground=False)
        st = vision.analyze_fast(f.frame)
        ph = st["phase"]
        if ph == "playing":
            roles = st.get("roles") or {}
            if roles.get("me"):
                rec["my_role"] = roles["me"]
            rec["last_n_hand"] = st.get("n_hand")
            if not st["my_turn"]:
                time.sleep(0.06)
                continue
            f, st = _stab_state()
            if st["phase"] != "playing" or not st["my_turn"]:
                continue
            # my_turn 二次确认，防刚进 playing / 动画闪烁误判轮次
            f_chk = winio.capture(require_foreground=False)
            st_chk = vision.analyze_fast(f_chk.frame)
            if st_chk["phase"] != "playing" or not st_chk["my_turn"]:
                continue
            f, st = f_chk, st_chk
            if any(r is None for r in (st.get("hand_ranks") or [])) or                (st.get("current") and any(r is None for r in st["current"]["cards"])):
                f, st = _stab_state()
                if st["phase"] != "playing" or not st["my_turn"]:
                    continue
            counts = _read_counts_br(br, f.frame)
            kind, payload, meta = _advice_for(st, counts=counts)
            if kind == "unknown_target":
                # 上家牌没看清：存现场图并多等一会儿再读，别直接盲过
                try:
                    cv2.imencode(".png", f.frame)[1].tofile(
                        os.path.join(SHOTS, time.strftime("unknown_target_%H%M%S.png")))
                except Exception:
                    pass
                time.sleep(0.30)
                f, st = _stab_state()
                if st["phase"] == "playing" and st["my_turn"]:
                    counts = _read_counts_br(br, f.frame)
                    kind, payload, meta = _advice_for(st, counts=counts)
            if kind in ("play", "lead_fallback"):
                res = actions.play_cards(payload if isinstance(payload, list) else [payload],
                                         cached_state=st, cached_frame=f)
                if not res.get("ok"):
                    time.sleep(0.06)
                    chk = vision.analyze_fast(winio.capture(require_foreground=False).frame)
                    if chk["phase"] == "playing" and chk["my_turn"]:
                        res = actions.play_cards(payload if isinstance(payload, list) else [payload])
            elif kind == "pass":
                res = actions.pass_turn()
            else:
                # 目标未知：保守过牌；若其实自由出牌（过牌失败），用最小已知单牌
                res = actions.pass_turn()
                if not res.get("ok"):
                    known = [r for r in (st.get("hand_ranks") or []) if r is not None]
                    if known and not st.get("current"):
                        res = actions.play_cards([rules.LABEL[min(known)]])
            rec["n_actions"] += 1
            rec["events"].append({"t": round(time.time() - t0, 1), "kind": kind,
                                  "payload": payload, "ok": bool(res.get("ok")),
                                  "err": res.get("error"), "src": meta.get("src"),
                                  "reason": meta.get("reason"), "llm_ms": meta.get("ms"),
                                  "llm_err": meta.get("llm_err"),
                                  "act_ms": res.get("ms"),
                                  "hand_n": st.get("n_hand"), "zones": st.get("zones")})
            if rec["n_actions"] <= 8 or not res.get("ok"):
                _log(f"R{round_no} act#{rec['n_actions']} [{meta.get('src')}] {kind} {payload} "
                     f"{meta.get('reason') or meta.get('llm_err') or ''} -> ok={res.get('ok')} "
                     f"hand {st.get('n_hand')}->{(res.get('after') or {}).get('n_hand')} "
                     f"act={res.get('ms')}ms {res.get('error') or ''}")
            time.sleep(0.10)
            continue
        # 非出牌阶段：每 0.5s OCR 一次找结算/胜利
        now = time.time()
        if ph == "menu" and rec["n_actions"] > 0:
            if menu_since is None:
                menu_since = now
                try:
                    import cv2
                    cv2.imencode(".png", f.frame)[1].tofile(
                        os.path.join(SHOTS, time.strftime("menu_end_%H%M%S.png")))
                except Exception:
                    pass
                _log(f"R{round_no} 进入菜单，最近OCR：{last_joined_ns[:160]!r}")
            elif now - menu_since > 6.0:
                rec["errors"].append("已回菜单，未捕到结算文字")
                rec["elapsed"] = round(time.time() - t_start, 1)
                return rec
        else:
            menu_since = None
        if now - last_ocr > 0.50:
            try:
                joined, lines = _ocr_join(br, f.frame)
            except Exception as e:
                joined, lines = "", []
                time.sleep(0.5)
            last_joined_ns = joined
            last_ocr = now
            w = _winner_from_text(joined)
            if w:
                saw_win_text = w
            joined_ns = joined.replace("|", "").replace(" ", "")
            if ("再来一局" in joined_ns or "再来" in joined_ns or "下一局" in joined_ns):
                win_seat = saw_win_text or (rec.get("winner_hint"))
                rec["winner"] = win_seat
                if win_seat and rec.get("my_role"):
                    rec["win"] = (win_seat == rec["my_role"])
                rec["self_out"] = bool(rec.get("win") is True and rec.get("last_n_hand") == 0)
                rec["team_carry"] = bool(rec.get("win") is True and rec.get("last_n_hand") not in (0, None))
                if os.path.exists(STOP_NEXT_FILE) or not requeue:
                    rec["ok"] = True
                    rec["elapsed"] = round(time.time() - t_start, 1)
                    if os.path.exists(STOP_NEXT_FILE):
                        rec["stopped_after_round"] = True
                        _log(f"R{round_no} 本局结算完成（收到下一轮停止）：winner={win_seat} "
                             f"win={rec.get('win')} → 不点再来一局，自动运行将结束")
                    else:
                        rec["last_round_no_requeue"] = True
                        _log(f"R{round_no} 本局结算完成（最后一局）：winner={win_seat} "
                             f"win={rec.get('win')} → 不点再来一局")
                    hall = next((x for x in lines
                                 if any(k in x.text.replace(" ", "")
                                        for k in ("前往大厅", "返回大厅"))), None)
                    if hall is not None:
                        winio.click_frame(f, hall.cx, hall.cy)
                        _log(f"R{round_no} 点击「前往大厅」回菜单")
                        time.sleep(0.8)
                    return rec
                # 点「再来一局」
                picked = [x for x in lines
                          if any(k in x.text.replace(" ", "") for k in ("再来一局", "再来", "下一局", "继续"))]
                if picked:
                    ln = picked[0]
                    winio.click_frame(f, ln.cx, ln.cy)
                    _log(f"R{round_no} 结算 winner={win_seat} my={rec.get('my_role')} "
                         f"win={rec.get('win')} role={rec.get('my_role')} "
                         f"acts={rec['n_actions']} → 点击再来一局")
                    rec["ok"] = True
                    rec["elapsed"] = round(time.time() - t_start, 1)
                    time.sleep(0.8)
                    return rec
                break
        time.sleep(0.12)
    rec["errors"].append("play timeout / 未见结算")
    rec["elapsed"] = round(time.time() - t_start, 1)
    return rec


def main() -> int:
    if os.name == "nt" and not winio.is_admin():
        _log("错误：当前程序不是管理员权限，无法向以管理员权限运行的游戏窗口发送点击。")
        if paths.is_frozen():
            _log("请关闭后双击 EndfieldCardAgent.exe，并在系统权限提示中点“是”（会自动以管理员权限启动）；")
        else:
            _log("请关闭后双击「启动AI助手.bat」（该脚本会自动以管理员权限启动控制台）；")
        _log("如果用命令行直接运行自动对局，请以管理员身份打开终端后再执行。")
        return 2
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    max_play = float(sys.argv[2]) if len(sys.argv) > 2 else 240.0
    mode = sys.argv[3] if len(sys.argv) > 3 else "train"
    os.makedirs(os.path.dirname(STATS), exist_ok=True)
    os.makedirs(SHOTS, exist_ok=True)
    try:
        os.chdir(ROOT)
    except OSError:
        pass
    all_recs = []
    wins = 0
    known = 0
    k = 0
    while True:
        if rounds > 0 and k >= rounds:
            break
        if os.path.exists(STOP_NEXT_FILE):
            _log("检测到【下一轮停止】请求，不再开始下一局，自动运行结束")
            break
        k += 1
        more_after_this = (rounds <= 0) or (k < rounds)
        _log(f"========== 第 {k}/{rounds if rounds > 0 else '∞'} 局（{mode}）==========")
        try:
            rec = play_round(k, max_play, mode, requeue=more_after_this)
        except Exception as e:
            rec = {"round": k, "mode": mode, "ok": False, "errors": [f"{type(e).__name__}: {e}"]}
            _log(f"R{k} 异常: {e}")
        with open(STATS, "a", encoding="utf-8") as fp:
            fp.write(json.dumps(rec, ensure_ascii=False) + "\n")
        all_recs.append(rec)
        if rec.get("win") is True:
            wins += 1
        if rec.get("win") is not None:
            known += 1
        _log(f"R{k} 结果: ok={rec.get('ok')} win={rec.get('win')} self_out={rec.get('self_out')} "
             f"carry={rec.get('team_carry')} winner={rec.get('winner')} "
             f"role={rec.get('my_role')} claim={rec.get('claim_action')} "
             f"acts={rec.get('n_actions')} elapsed={rec.get('elapsed')} errs={rec.get('errors')}")
        if os.path.exists(STOP_NEXT_FILE):
            try:
                os.remove(STOP_NEXT_FILE)
            except OSError:
                pass
            _log(f"已执行【下一轮停止】：第 {k} 局后自动运行结束")
            break
        if not rec.get("ok"):
            # 尝试回到活动页再继续
            try:
                nav.leave_game(timeout_s=15)
            except Exception:
                pass
            time.sleep(0.6)
        else:
            # 等下一局发牌开始
            time.sleep(0.5)
    _log(f"========== 汇总：团队胜 {wins}/{known}（有效 {known}/{len(all_recs)}），其中自己先出完 "
         f"{sum(1 for r in all_recs if r.get('self_out'))}，队友带赢 "
         f"{sum(1 for r in all_recs if r.get('team_carry'))} ==========")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
