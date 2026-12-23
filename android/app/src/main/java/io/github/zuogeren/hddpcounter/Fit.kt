package io.github.zuogeren.hddpcounter

import kotlin.math.roundToInt

/**
 * 移动端坐标映射（基准：实机 2800×1260 20:9 + PC 2560×1440 居中比例换算）。
 *
 * 实拍验证结论（V2453A 2800×1260）：
 * - 游戏按高度铺满（s = h / 1440），居中偏移 ox = (w - 2560 * s) / 2。
 * - 顶牌、中央圆桌出牌区、「放弃」胶囊与 PC 版 2560×1440 完全等比（实测左侧「放弃」误差 < 0.2px，NCC=0.972）。
 * - 底部手牌条与三家剩余张数徽章为移动端独立放大布局（已直接按 2800×1260 实拍标定）。
 * - 牌桌位置不受游戏内「安全区/边距」影响，无需额外边距补偿。
 */
data class Box(val x1: Int, val y1: Int, val x2: Int, val y2: Int) {
    val w: Int get() = x2 - x1
    val h: Int get() = y2 - y1
    fun clamp(maxW: Int, maxH: Int): Box = Box(
        x1.coerceIn(0, maxW),
        y1.coerceIn(0, maxH),
        x2.coerceIn(0, maxW),
        y2.coerceIn(0, maxH),
    )
}

class Fit(val w: Int, val h: Int) {
    /** 缩放系数相对 PC 1440 高（2800×1260 上 s = 0.875）。 */
    val s: Float = h / BASE_H
    /** PC 2560 宽居中偏移（2800×1260 上 ox = 280）。 */
    val ox: Float = (w - BASE_W * s) / 2f

    /** 缩放长度/面积。 */
    fun len(v: Float): Int = (v * s).roundToInt()
    fun area(v: Float): Int = (v * s * s).roundToInt().coerceAtLeast(1)

    /** 居中锚（按 PC 2560×1440 基准坐标）。 */
    fun px(v: Float): Int = (ox + v * s).roundToInt()
    /** 纵向坐标（按 PC 1440 基准坐标）。 */
    fun py(v: Float): Int = (v * s).roundToInt()

    /** 移动端 2800×1260 居中基准（用于实拍标定的底部手牌与底部徽章）。 */
    fun mpx(v: Float): Int = (w / 2f + (v - MOBILE_W / 2f) * (h / MOBILE_H)).roundToInt()
    fun mpy(v: Float): Int = (v * (h / MOBILE_H)).roundToInt()
    /** 移动端左/右锚（以 2800×1260 实拍为基准）。 */
    fun mlpx(v: Float): Int = (v * (h / MOBILE_H)).roundToInt()
    fun mrpx(v: Float): Int = (w - (MOBILE_W - v) * (h / MOBILE_H)).roundToInt()

    fun centerBox(x1: Float, y1: Float, x2: Float, y2: Float): Box =
        Box(px(x1), py(y1), px(x2), py(y2)).clamp(w, h)

    fun mobileCenterBox(x1: Float, y1: Float, x2: Float, y2: Float): Box =
        Box(mpx(x1), mpy(y1), mpx(x2), mpy(y2)).clamp(w, h)

    fun mobileLeftBox(x1: Float, y1: Float, x2: Float, y2: Float): Box =
        Box(mlpx(x1), mpy(y1), mlpx(x2), mpy(y2)).clamp(w, h)

    fun mobileRightBox(x1: Float, y1: Float, x2: Float, y2: Float): Box =
        Box(mrpx(x1), mpy(y1), mrpx(x2), mpy(y2)).clamp(w, h)

    fun fullBox(x1: Float, y1: Float, x2: Float, y2: Float): Box =
        Box((x1 * w / BASE_W).roundToInt(), py(y1), (x2 * w / BASE_W).roundToInt(), py(y2)).clamp(w, h)

    companion object {
        const val BASE_W = 2560f
        const val BASE_H = 1440f
        const val MOBILE_W = 2800f
        const val MOBILE_H = 1260f
    }
}

class Layout(val fit: Fit) {
    val w: Int get() = fit.w
    val h: Int get() = fit.h
    val scale: Float get() = fit.s

    fun px(v: Number): Int = fit.len(v.toFloat())
    fun area(v: Number): Int = fit.area(v.toFloat())

    // 顶牌（PC 2560×1440 等比居中）
    val topCardBoxes: List<Box> = listOf(
        fit.centerBox(1152f, 92f, 1277f, 268f),
        fit.centerBox(1288f, 92f, 1413f, 268f),
        fit.centerBox(1424f, 92f, 1549f, 268f),
    )

    // 底部手牌（实测移动端 2800×1260：x=733..2070, y=861..1057, 点数区 y=864..936）
    val handBand: Box = fit.mobileCenterBox(715f, 850f, 2090f, 1068f)
    val handRankY1: Int = fit.mpy(864f).coerceIn(0, h)
    val handRankY2: Int = fit.mpy(936f).coerceIn(0, h)

    // 中央圆桌左/右出牌区与「放弃」胶囊（实测与 PC 等比居中完全重合）
    val playedLeft: Box = fit.centerBox(720f, 440f, 1275f, 650f)
    val playedRight: Box = fit.centerBox(1285f, 440f, 1840f, 650f)
    val passLeft: Box = fit.centerBox(790f, 480f, 980f, 570f)
    val passRight: Box = fit.centerBox(1580f, 480f, 1770f, 570f)

    // 三家角色图标（移动端 2800×1260 实测位置）
    val roleLeft: Box = fit.mobileLeftBox(648f, 722f, 748f, 822f)
    val roleRight: Box = fit.mobileRightBox(2052f, 722f, 2152f, 822f)
    val roleBottom: Box = fit.mobileCenterBox(1260f, 1080f, 1360f, 1170f)

    // 三家剩余张数徽章（移动端 2800×1260 实测：L=418..450, R=2351..2383, B=1412..1448）
    val badgeLeft: Box = fit.mobileLeftBox(410f, 756f, 460f, 798f)
    val badgeRight: Box = fit.mobileRightBox(2340f, 754f, 2392f, 796f)
    val badgeBottom: Box = fit.mobileCenterBox(1402f, 1102f, 1468f, 1148f)

    val settlementBar: Box = fit.fullBox(0f, 90f, 2560f, 170f)
    val settlementBody: Box = fit.centerBox(200f, 180f, 2360f, 1200f)

    val matchingLeftPanel: Box = fit.fullBox(40f, 120f, 800f, 400f)
    val matchingRightBg: Box = fit.fullBox(1400f, 120f, 2400f, 480f)

    val lobbyCyanBtn: Box = fit.mobileRightBox(1640f, 1040f, 2150f, 1210f)
    val lobbyYellowBtn: Box = fit.mobileRightBox(2190f, 1040f, 2710f, 1210f)

    val readyBottomBar: Box = fit.fullBox(200f, 1412f, 2360f, 1438f)
    val readyTopDark: Box = fit.mobileLeftBox(60f, 120f, 650f, 420f)

    val roomLightBody: Box = fit.centerBox(1300f, 700f, 2400f, 1100f)
    val roomTopGreen: Box = fit.mobileLeftBox(40f, 120f, 600f, 300f)
}
