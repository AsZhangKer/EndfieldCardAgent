package io.github.zuogeren.hddpcounter

/**
 * 纯逻辑记牌器模型（与 PC 端 core/counter.py 一一对应）。
 * 初始未知牌 = 54 - 己方初始手牌；后续仅扣除上/下家出牌，避免重复扣除自己出牌。
 */
class CardCounter {
    var remaining: MutableMap<Rank, Int> = Rank.fullDeckCounts()
        private set
    val myInitialHand = ArrayList<Rank>()
    val leftHistory = ArrayList<PlayRecord>()
    val rightHistory = ArrayList<PlayRecord>()
    var turnSeq: Int = 0
        private set
    var handLocked: Boolean = false
        private set
    private val manualOffsets = HashMap<Rank, Int>()

    fun reset() {
        remaining = Rank.fullDeckCounts()
        myInitialHand.clear()
        leftHistory.clear()
        rightHistory.clear()
        turnSeq = 0
        handLocked = false
        manualOffsets.clear()
    }

    fun previewMyHand(ranks: List<Rank>) {
        if (handLocked) return
        myInitialHand.clear()
        myInitialHand.addAll(ranks)
        recompute()
    }

    fun lockMyHand(ranks: List<Rank>) {
        myInitialHand.clear()
        myInitialHand.addAll(ranks)
        handLocked = true
        recompute()
    }

    fun recordOpponentPlay(seat: String, ranks: List<Rank>): PlayRecord {
        require(seat == "left" || seat == "right") { "非法对手座位: $seat" }
        turnSeq += 1
        val rec = PlayRecord(seat, ranks.sortedByDescending { it.value }, turnSeq, isPass = false)
        if (seat == "left") leftHistory.add(rec) else rightHistory.add(rec)
        recompute()
        return rec
    }

    fun recordOpponentPass(seat: String): PlayRecord {
        require(seat == "left" || seat == "right") { "非法对手座位: $seat" }
        turnSeq += 1
        val rec = PlayRecord(seat, emptyList(), turnSeq, isPass = true)
        if (seat == "left") leftHistory.add(rec) else rightHistory.add(rec)
        return rec
    }

    fun adjust(rank: Rank, delta: Int): Int {
        val cur = remaining[rank] ?: 0
        val next = (cur + delta).coerceIn(0, rank.maxCount)
        val actual = next - cur
        manualOffsets[rank] = (manualOffsets[rank] ?: 0) + actual
        remaining[rank] = next
        return next
    }

    private fun recompute() {
        val counts = Rank.fullDeckCounts()
        for (r in myInitialHand) counts[r] = ((counts[r] ?: 0) - 1).coerceAtLeast(0)
        for (rec in leftHistory) {
            for (r in rec.ranks) counts[r] = ((counts[r] ?: 0) - 1).coerceAtLeast(0)
        }
        for (rec in rightHistory) {
            for (r in rec.ranks) counts[r] = ((counts[r] ?: 0) - 1).coerceAtLeast(0)
        }
        for (r in Rank.DISPLAY_ORDER) {
            val off = manualOffsets[r] ?: 0
            counts[r] = ((counts[r] ?: 0) + off).coerceIn(0, r.maxCount)
        }
        remaining = counts
    }

    val totalRemaining: Int
        get() = remaining.values.sum()

    val hasRocketThreat: Boolean
        get() = (remaining[Rank.BIG_JOKER] ?: 0) == 1 && (remaining[Rank.SMALL_JOKER] ?: 0) == 1

    fun isBombRank(rank: Rank): Boolean =
        if (rank == Rank.BIG_JOKER || rank == Rank.SMALL_JOKER) hasRocketThreat
        else (remaining[rank] ?: 0) == 4
}
