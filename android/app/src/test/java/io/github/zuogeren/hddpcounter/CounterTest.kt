package io.github.zuogeren.hddpcounter

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CounterTest {
    @Test
    fun fullDeckIs54() {
        val counts = Rank.fullDeckCounts()
        assertEquals(54, counts.values.sum())
        assertEquals(1, counts[Rank.BIG_JOKER])
        assertEquals(1, counts[Rank.SMALL_JOKER])
        assertEquals(4, counts[Rank.R2])
    }

    @Test
    fun lockAndOpponentPlaysNoDoubleCount() {
        val c = CardCounter()
        c.lockMyHand(listOf(Rank.R3, Rank.R3, Rank.R4, Rank.A, Rank.BIG_JOKER))
        assertEquals(49, c.totalRemaining)
        assertFalse(c.hasRocketThreat)
        assertTrue(c.isBombRank(Rank.R2))

        c.recordOpponentPlay("left", listOf(Rank.R2, Rank.R2))
        c.recordOpponentPass("right")
        assertEquals(2, c.remaining[Rank.R2])
        assertFalse(c.isBombRank(Rank.R2))
        assertEquals(47, c.totalRemaining)
        assertEquals("2 2", c.leftHistory[0].text())
        assertEquals("放弃", c.rightHistory[0].text())
    }

    @Test
    fun manualAdjustClampsAndPersists() {
        val c = CardCounter()
        c.lockMyHand(listOf(Rank.K))
        assertEquals(3, c.remaining[Rank.K])
        assertEquals(4, c.adjust(Rank.K, 5))
        assertEquals(0, c.adjust(Rank.K, -10))
        c.recordOpponentPlay("left", listOf(Rank.R3))
        assertEquals(0, c.remaining[Rank.K])
        c.reset()
        assertEquals(54, c.totalRemaining)
    }
}
