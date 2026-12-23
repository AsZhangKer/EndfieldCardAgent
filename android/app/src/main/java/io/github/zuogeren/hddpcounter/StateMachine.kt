package io.github.zuogeren.hddpcounter

object Phases {
    const val UNKNOWN = "unknown"
    const val LOBBY = "lobby"
    const val READY = "ready"
    const val ROOM = "room"
    const val MATCHING = "matching"
    const val CALLING = "calling"
    const val PLAYING = "playing"
    const val SETTLEMENT = "settlement"
}

object Roles {
    const val LANDLORD = "landlord"
    const val PEASANT = "peasant"
}

data class FrameObservation(
    val phase: String,
    val roles: Map<String, String?>,
    val badges: Map<String, Int?>,
    val myHand: List<Rank>,
    val topCards: List<Rank>,
    val leftPlayed: List<Rank>,
    val rightPlayed: List<Rank>,
    val leftPlayedRawCount: Int,
    val rightPlayedRawCount: Int,
    val handSeamCount: Int,
    val handUnrecognized: Int,
    val leftUnrecognized: Int,
    val rightUnrecognized: Int,
    val leftPassed: Boolean = false,
    val rightPassed: Boolean = false,
)

/**
 * 《环带斗牌》对局状态机（与 PC 端 core/state.py 严格一致）。
 * 包含：
 * - 夺权预览 -> 锁定己方初始手牌（17 / 20）
 * - 飞行中徽章先降不提前覆盖 _lastBadge，避免落地后 badge_delta == 0 漏记
 * - 已提交且徽章未降（含已归零）时严格拦截重复/抖动提交
 * - 放弃记录写入历史且去重
 * - 结算/大厅/准备/房间页自动重置，匹配页不误报退出
 */
class GameStateMachine(
    val counter: CardCounter = CardCounter(),
    private val confirmFrames: Int = 2,
    private val exitResetFrames: Int = 20,
) {
    var phase: String = "idle"
        private set
    var statusNote: String = "等待进入牌局"
        private set

    private val lastBadge = mutableMapOf<String, Int?>("left" to null, "right" to null)
    private val pendingPlay = mutableMapOf<String, Pair<List<Rank>, Int>?>("left" to null, "right" to null)
    private val pendingPass = mutableMapOf("left" to 0, "right" to 0)
    private val lastCommittedSig = mutableMapOf<String, Any?>("left" to null, "right" to null)

    private var settlementStreak = 0
    private var unknownStreak = 0
    private var lockStreak = 0
    private var lockCandidate: List<Rank>? = null

    fun reset(note: String = "已重置，等待新对局") {
        counter.reset()
        phase = "idle"
        statusNote = note
        lastBadge["left"] = null
        lastBadge["right"] = null
        pendingPlay["left"] = null
        pendingPlay["right"] = null
        pendingPass["left"] = 0
        pendingPass["right"] = 0
        lastCommittedSig["left"] = null
        lastCommittedSig["right"] = null
        settlementStreak = 0
        unknownStreak = 0
        lockStreak = 0
        lockCandidate = null
    }

    private fun hasMatchData(): Boolean =
        counter.handLocked ||
            counter.myInitialHand.isNotEmpty() ||
            counter.leftHistory.isNotEmpty() ||
            counter.rightHistory.isNotEmpty()

    fun update(obs: FrameObservation): List<String> {
        val events = ArrayList<String>()

        if (obs.phase == Phases.SETTLEMENT) {
            unknownStreak = 0
            settlementStreak += 1
            if (phase != Phases.SETTLEMENT && settlementStreak >= confirmFrames) {
                val had = hasMatchData()
                reset("对局已结算（已自动重置）")
                phase = Phases.SETTLEMENT
                events.add(if (had) "settlement_reset" else "settlement")
            }
            return events
        }

        settlementStreak = 0

        val menuNote = MENU_NOTES[obs.phase]
        if (menuNote != null) {
            unknownStreak = 0
            if (phase != obs.phase) {
                if (hasMatchData()) {
                    reset(menuNote)
                    events.add("${obs.phase}_reset")
                } else {
                    statusNote = menuNote
                    events.add(obs.phase)
                }
                phase = obs.phase
            }
            return events
        }

        if (obs.phase == Phases.MATCHING) {
            unknownStreak = 0
            if (phase != Phases.MATCHING) {
                if (counter.handLocked || counter.leftHistory.isNotEmpty() || counter.rightHistory.isNotEmpty()) {
                    reset("匹配成功，即将开局...")
                    events.add("matching_reset")
                } else {
                    statusNote = "匹配成功，即将开局..."
                    events.add("matching")
                }
                phase = Phases.MATCHING
            }
            return events
        }

        if (obs.phase == Phases.CALLING) {
            unknownStreak = 0
            if (phase == Phases.PLAYING || phase == Phases.SETTLEMENT) {
                reset("进入新对局（已自动重置）")
                events.add("auto_reset")
            }
            phase = Phases.CALLING
            statusNote = "夺权阶段（预览 ${obs.myHand.size} 张）"
            if (obs.handUnrecognized == 0 && obs.myHand.size in 14..17) {
                counter.previewMyHand(obs.myHand)
            }
            return events
        }

        if (obs.phase == Phases.PLAYING) {
            unknownStreak = 0
            if (phase == Phases.SETTLEMENT) {
                reset("进入新对局（已自动重置）")
                events.add("auto_reset")
            }
            phase = Phases.PLAYING

            if (!counter.handLocked) {
                val expected = if (obs.roles["bottom"] == Roles.LANDLORD) 20 else 17
                val cand = obs.myHand
                if (obs.handUnrecognized == 0 && cand.size == expected) {
                    if (cand == lockCandidate) {
                        lockStreak += 1
                    } else {
                        lockCandidate = cand
                        lockStreak = 1
                    }
                    if (lockStreak >= confirmFrames) {
                        counter.lockMyHand(cand)
                        val roleCn = if (expected == 20) "军阀" else "拓荒者"
                        statusNote = "已锁定手牌（$roleCn $expected 张）"
                        events.add("hand_locked:$expected")
                        for (seat in listOf("left", "right")) {
                            val expOpp = if (obs.roles[seat] == Roles.LANDLORD) 20 else 17
                            lastBadge[seat] = obs.badges[seat] ?: expOpp
                        }
                    }
                } else {
                    statusNote = "对局中，等待完整手牌（${cand.size}/$expected，未认 ${obs.handUnrecognized}）"
                }
                return events
            }

            // 跟踪上/下家出牌与「放弃」
            val sides = listOf(
                Triple("left", obs.leftPlayed, obs.leftUnrecognized to obs.leftPassed),
                Triple("right", obs.rightPlayed, obs.rightUnrecognized to obs.rightPassed),
            )
            for ((seat, played, flags) in sides) {
                val (unrec, passed) = flags
                val curBadge = obs.badges[seat]
                val prevBadge = lastBadge[seat]
                val seatCn = if (seat == "left") "上家" else "下家"

                if (passed && played.isEmpty() && unrec == 0) {
                    pendingPlay[seat] = null
                    if (lastCommittedSig[seat] == "PASS") continue
                    val cnt = (pendingPass[seat] ?: 0) + 1
                    pendingPass[seat] = cnt
                    if (cnt >= confirmFrames) {
                        counter.recordOpponentPass(seat)
                        lastCommittedSig[seat] = "PASS"
                        pendingPass[seat] = 0
                        statusNote = "$seatCn：放弃"
                        events.add("pass:$seat")
                    }
                    continue
                }
                pendingPass[seat] = 0

                if (played.isEmpty() && unrec == 0) {
                    pendingPlay[seat] = null
                    if (lastBadge[seat] != 0) lastCommittedSig[seat] = null
                    continue
                }

                if (unrec > 0 || played.isEmpty()) {
                    pendingPlay[seat] = null
                    continue
                }

                val sig = played.sortedByDescending { it.value }
                val badgeDelta = if (prevBadge != null && curBadge != null) prevBadge - curBadge else null
                val lastSig = lastCommittedSig[seat]
                if (lastSig != null && lastSig != "PASS") {
                    if (badgeDelta != null && badgeDelta <= 0) continue
                    if (sig == lastSig && !(badgeDelta != null && badgeDelta == sig.size)) continue
                }
                if (badgeDelta != null && badgeDelta > 0 && badgeDelta != sig.size) {
                    pendingPlay[seat] = null
                    continue
                }
                if (badgeDelta != null && badgeDelta == 0) continue

                val pend = pendingPlay[seat]
                val cnt = if (pend != null && pend.first == sig) pend.second + 1 else 1
                pendingPlay[seat] = sig to cnt
                if (cnt >= confirmFrames) {
                    val rec = counter.recordOpponentPlay(seat, sig)
                    lastCommittedSig[seat] = sig
                    pendingPlay[seat] = null
                    if (curBadge != null) {
                        lastBadge[seat] = curBadge
                    } else if (prevBadge != null) {
                        lastBadge[seat] = (prevBadge - sig.size).coerceAtLeast(0)
                    }
                    statusNote = "${seatCn}出：${rec.text()}"
                    events.add("play:$seat:${rec.text()}")
                }
            }
            return events
        }

        if (phase == Phases.CALLING || phase == Phases.PLAYING) {
            unknownStreak += 1
            if (unknownStreak >= exitResetFrames) {
                reset("已退出对局（已自动重置）")
                events.add("exit_reset")
            }
        }
        return events
    }

    companion object {
        private val MENU_NOTES = mapOf(
            Phases.LOBBY to "主页面（等待开局）",
            Phases.READY to "准备页面（等待匹配）",
            Phases.ROOM to "房间页面（等待开局）",
        )
    }
}
