package io.github.zuogeren.hddpcounter

/**
 * 卡牌点数与牌堆定义（与 PC 端 core/cards.py 一一对应）。
 * 《环带斗牌》使用完整 54 张牌：大王 > 小王 > 2 > A > K > Q > J > 10 > 9 > 8 > 7 > 6 > 5 > 4 > 3
 */
enum class Rank(val value: Int, val label: String, val key: String) {
    R3(3, "3", "3"),
    R4(4, "4", "4"),
    R5(5, "5", "5"),
    R6(6, "6", "6"),
    R7(7, "7", "7"),
    R8(8, "8", "8"),
    R9(9, "9", "9"),
    R10(10, "10", "10"),
    J(11, "J", "J"),
    Q(12, "Q", "Q"),
    K(13, "K", "K"),
    A(14, "A", "A"),
    R2(15, "2", "2"),
    SMALL_JOKER(16, "小", "sj"),
    BIG_JOKER(17, "大", "bj");

    val maxCount: Int
        get() = if (this == BIG_JOKER || this == SMALL_JOKER) 1 else 4

    companion object {
        val DISPLAY_ORDER: List<Rank> = listOf(
            BIG_JOKER, SMALL_JOKER, R2, A, K, Q, J, R10, R9, R8, R7, R6, R5, R4, R3
        )

        private val BY_KEY: Map<String, Rank> = entries.associateBy { it.key }

        fun fromKey(key: String): Rank? = BY_KEY[key]

        fun fullDeckCounts(): MutableMap<Rank, Int> {
            val map = LinkedHashMap<Rank, Int>(DISPLAY_ORDER.size)
            for (r in DISPLAY_ORDER) {
                map[r] = r.maxCount
            }
            return map
        }

        fun formatRanks(ranks: Collection<Rank>): String =
            ranks.sortedByDescending { it.value }.joinToString(" ") { it.label }
    }
}

data class PlayRecord(
    val seat: String,           // "left" | "right"
    val ranks: List<Rank>,
    val turnSeq: Int,
    val isPass: Boolean = false,
) {
    fun text(): String = if (isPass) "放弃" else Rank.formatRanks(ranks)
}
