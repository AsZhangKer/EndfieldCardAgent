package io.github.zuogeren.hddpcounter

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class StateMachineTest {
    private fun obs(
        phase: String = Phases.PLAYING,
        roles: Map<String, String?> = mapOf("left" to Roles.PEASANT, "right" to Roles.PEASANT, "bottom" to Roles.LANDLORD),
        badges: Map<String, Int?> = mapOf("left" to 17, "right" to 17, "bottom" to 20),
        hand: List<Rank> = emptyList(),
        left: List<Rank> = emptyList(),
        right: List<Rank> = emptyList(),
        leftPassed: Boolean = false,
        rightPassed: Boolean = false,
    ) = FrameObservation(
        phase = phase,
        roles = roles,
        badges = badges,
        myHand = hand,
        topCards = emptyList(),
        leftPlayed = left,
        rightPlayed = right,
        leftPlayedRawCount = left.size,
        rightPlayedRawCount = right.size,
        handSeamCount = hand.size,
        handUnrecognized = 0,
        leftUnrecognized = 0,
        rightUnrecognized = 0,
        leftPassed = leftPassed,
        rightPassed = rightPassed,
    )

    @Test
    fun fullRoundWithMidFlightBadgeAndPass() {
        val sm = GameStateMachine(confirmFrames = 2, exitResetFrames = 3)
        val hand17 = listOf(
            Rank.R3, Rank.R3, Rank.R4, Rank.R4, Rank.R5, Rank.R5, Rank.R6, Rank.R6,
            Rank.R7, Rank.R7, Rank.R8, Rank.R8, Rank.R9, Rank.R9, Rank.R10, Rank.R10, Rank.J,
        )
        val hand20 = hand17 + listOf(Rank.Q, Rank.K, Rank.A)

        sm.update(obs(phase = Phases.CALLING, hand = hand17))
        assertEquals(37, sm.counter.totalRemaining)

        assertTrue(sm.update(obs(hand = hand20)).isEmpty())
        assertTrue(sm.update(obs(hand = hand20)).contains("hand_locked:20"))
        assertEquals(34, sm.counter.totalRemaining)

        // 牌飞行期间徽章先从 17 降至 15，不得提前覆盖 lastBadge
        sm.update(obs(hand = hand20.dropLast(1), left = emptyList(), badges = mapOf("left" to 15, "right" to 17, "bottom" to 19)))
        // 落地后连续两帧一致才提交
        assertTrue(sm.update(obs(hand = hand20.dropLast(1), left = listOf(Rank.R2, Rank.R2), badges = mapOf("left" to 15, "right" to 17, "bottom" to 19))).isEmpty())
        assertEquals(listOf("play:left:2 2"), sm.update(obs(hand = hand20.dropLast(1), left = listOf(Rank.R2, Rank.R2), badges = mapOf("left" to 15, "right" to 17, "bottom" to 19))))
        assertEquals(2, sm.counter.remaining[Rank.R2])

        // 徽章未降时抖动不重复扣除
        assertTrue(sm.update(obs(hand = hand20.dropLast(1), left = listOf(Rank.R2, Rank.R4), badges = mapOf("left" to 15, "right" to 17, "bottom" to 19))).isEmpty())
        assertTrue(sm.update(obs(hand = hand20.dropLast(1), left = listOf(Rank.R2, Rank.R4), badges = mapOf("left" to 15, "right" to 17, "bottom" to 19))).isEmpty())
        assertEquals(2, sm.counter.remaining[Rank.R2])

        // 放弃记录且不重复
        sm.update(obs(hand = hand20.dropLast(1), rightPassed = true))
        assertEquals(listOf("pass:right"), sm.update(obs(hand = hand20.dropLast(1), rightPassed = true)))
        assertEquals("放弃", sm.counter.rightHistory.last().text())
        assertTrue(sm.update(obs(hand = hand20.dropLast(1), rightPassed = true)).isEmpty())

        // 结算自动重置
        assertTrue(sm.update(obs(phase = Phases.SETTLEMENT)).isEmpty())
        assertEquals(listOf("settlement_reset"), sm.update(obs(phase = Phases.SETTLEMENT)))
        assertFalse(sm.counter.handLocked)
        assertEquals(54, sm.counter.totalRemaining)
    }

    @Test
    fun fitAnchorMappingMatchesBase16By9AndWideScreens() {
        val f169 = Fit(1920, 1080)
        assertEquals(0f, f169.ox, 0.01f)
        assertEquals(960, f169.px(1280f))

        val f209 = Fit(2800, 1260)
        assertEquals(280f, f209.ox, 0.01f)
        assertEquals(1400, f209.px(1280f))
        assertEquals(1400, f209.mpx(1400f))
        assertTrue(f209.mlpx(410f) < f209.mpx(1400f))
        assertTrue(f209.mrpx(2340f) > f209.mpx(1400f))
    }
}
