package io.github.zuogeren.hddpcounter

import android.content.res.AssetManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sqrt

/**
 * 归一化模板加载与松弛 F1 / NCC 匹配器（与 PC 端 core/templates.py 数学公式一致）。
 * 使用纯 Kotlin ByteArray / IntArray，无需引入 OpenCV .so，APK 体积仅约 1~2 MB。
 */
data class GrayMask(val w: Int, val h: Int, val data: IntArray) {
    fun get(x: Int, y: Int): Int = data[y * w + x]
}

data class NormalizedTpl(val w: Int, val h: Int, val data: ByteArray, val aspect: Float)

class TemplateSet {
    val ranks = HashMap<Rank, MutableList<NormalizedTpl>>()
    val playedRanks = HashMap<Rank, MutableList<NormalizedTpl>>()
    val badgeDigits = HashMap<Int, MutableList<NormalizedTpl>>()
    var passText: GrayMask? = null
        private set

    fun load(assets: AssetManager) {
        ranks.clear()
        playedRanks.clear()
        badgeDigits.clear()
        passText = null

        loadRankDir(assets, "templates/ranks", ranks)
        loadRankDir(assets, "templates/played_ranks", playedRanks)
        loadBadgeDir(assets, "templates/badge_digits")
        passText = decodeGrayMask(assets, "templates/pass_text.png")
    }

    private fun decodeGrayMask(assets: AssetManager, path: String): GrayMask? {
        return try {
            assets.open(path).use { stream ->
                val bmp = BitmapFactory.decodeStream(stream) ?: return null
                val w = bmp.width
                val h = bmp.height
                val px = IntArray(w * h)
                bmp.getPixels(px, 0, w, 0, 0, w, h)
                bmp.recycle()
                val gray = IntArray(w * h) { i ->
                    val c = px[i]
                    val r = (c shr 16) and 0xFF
                    val g = (c shr 8) and 0xFF
                    val b = c and 0xFF
                    ((299 * r + 587 * g + 114 * b) / 1000)
                }
                GrayMask(w, h, gray)
            }
        } catch (_: Throwable) {
            null
        }
    }

    private fun loadRankDir(
        assets: AssetManager,
        dir: String,
        target: MutableMap<Rank, MutableList<NormalizedTpl>>,
    ) {
        val files = try { assets.list(dir) } catch (_: Throwable) { null } ?: return
        for (name in files.sorted()) {
            if (!name.endsWith(".png")) continue
            val stem = name.removeSuffix(".png")
            val key = stem.substringBefore("_")
            val rank = Rank.fromKey(key) ?: continue
            val gm = decodeGrayMask(assets, "$dir/$name") ?: continue
            val bin = BooleanArray(gm.w * gm.h) { gm.data[it] >= INK_THR }
            val norm = normalizeBinary(bin, gm.w, gm.h, RANK_W, RANK_H) ?: continue
            target.getOrPut(rank) { ArrayList() }.add(norm)
        }
    }

    private fun loadBadgeDir(assets: AssetManager, dir: String) {
        val files = try { assets.list(dir) } catch (_: Throwable) { null } ?: return
        for (name in files.sorted()) {
            if (!name.endsWith(".png")) continue
            val key = name.removeSuffix(".png").substringBefore("_")
            if (key.length != 1 || !key[0].isDigit()) continue
            val d = key[0] - '0'
            val gm = decodeGrayMask(assets, "$dir/$name") ?: continue
            val bin = BooleanArray(gm.w * gm.h) { gm.data[it] >= INK_THR }
            val norm = normalizeBinary(bin, gm.w, gm.h, BADGE_W, BADGE_H) ?: continue
            badgeDigits.getOrPut(d) { ArrayList() }.add(norm)
        }
    }

    fun matchRank(
        bin: BooleanArray,
        w: Int,
        h: Int,
        preferPlayed: Boolean,
        minScore: Double,
    ): Pair<Rank?, Double> {
        val sample = normalizeBinary(bin, w, h, RANK_W, RANK_H) ?: return null to 0.0
        val pool = HashMap<Rank, List<NormalizedTpl>>()
        if (preferPlayed) {
            val allKeys = ranks.keys + playedRanks.keys
            for (r in allKeys) {
                if (r == Rank.BIG_JOKER || r == Rank.SMALL_JOKER) continue
                pool[r] = playedRanks[r] ?: ranks[r] ?: continue
            }
        } else {
            for ((r, items) in ranks) {
                if (r == Rank.BIG_JOKER || r == Rank.SMALL_JOKER) continue
                pool[r] = items
            }
        }
        var bestRank: Rank? = null
        var bestScore = -1.0
        for ((r, items) in pool) {
            for (tpl in items) {
                val sc = scoreMatch(sample, tpl)
                if (sc > bestScore) {
                    bestScore = sc
                    bestRank = r
                }
            }
        }
        return if (bestRank != null && bestScore >= minScore) bestRank to bestScore else null to max(0.0, bestScore)
    }

    fun matchBadgeDigit(bin: BooleanArray, w: Int, h: Int, minScore: Double = 0.64): Pair<Int?, Double> {
        val sample = normalizeBinary(bin, w, h, BADGE_W, BADGE_H) ?: return null to 0.0
        var bestD: Int? = null
        var bestScore = -1.0
        for ((d, items) in badgeDigits) {
            for (tpl in items) {
                val sc = scoreMatch(sample, tpl)
                if (sc > bestScore) {
                    bestScore = sc
                    bestD = d
                }
            }
        }
        return if (bestD != null && bestScore >= minScore) bestD to bestScore else null to max(0.0, bestScore)
    }

    /** 归一化互相关匹配「放弃」胶囊白字（过滤淡出残留 max < 200）。 */
    fun matchPassText(grayRoi: IntArray, rw: Int, rh: Int, scale: Float, minScore: Double = 0.72): Boolean {
        val base = passText ?: return false
        var maxV = 0
        for (v in grayRoi) if (v > maxV) maxV = v
        if (maxV < 200) return false

        val tpl: GrayMask = if (abs(scale - 1f) > 0.01f) {
            val tw = max(8, (base.w * scale).roundToInt())
            val th = max(6, (base.h * scale).roundToInt())
            resizeGray(base, tw, th)
        } else {
            base
        }
        if (rh < tpl.h || rw < tpl.w) return false

        val tw = tpl.w
        val th = tpl.h
        val n = (tw * th).toDouble()
        var tSum = 0.0
        for (v in tpl.data) tSum += v
        val tMean = tSum / n
        var tVar = 0.0
        val tZero = DoubleArray(tw * th)
        for (i in tpl.data.indices) {
            val d = tpl.data[i] - tMean
            tZero[i] = d
            tVar += d * d
        }
        val tNorm = sqrt(tVar)
        if (tNorm < 1e-6) return false

        // 步长 2 粗搜 + 局部精搜，显著降低手机端 CPU 开销
        var best = -1.0
        var bestX = 0
        var bestY = 0
        val maxY = rh - th
        val maxX = rw - tw
        var y = 0
        while (y <= maxY) {
            var x = 0
            while (x <= maxX) {
                val sc = nccAt(grayRoi, rw, x, y, tZero, tNorm, tw, th)
                if (sc > best) {
                    best = sc
                    bestX = x
                    bestY = y
                }
                x += 2
            }
            y += 2
        }
        // 在峰值周围 ±2px 精搜
        for (yy in max(0, bestY - 2)..min(maxY, bestY + 2)) {
            for (xx in max(0, bestX - 2)..min(maxX, bestX + 2)) {
                val sc = nccAt(grayRoi, rw, xx, yy, tZero, tNorm, tw, th)
                if (sc > best) best = sc
            }
        }
        return best >= minScore
    }

    private fun nccAt(
        img: IntArray,
        rw: Int,
        ox: Int,
        oy: Int,
        tZero: DoubleArray,
        tNorm: Double,
        tw: Int,
        th: Int,
    ): Double {
        val n = (tw * th).toDouble()
        var sum = 0.0
        for (y in 0 until th) {
            val rowOff = (oy + y) * rw + ox
            for (x in 0 until tw) sum += img[rowOff + x]
        }
        val mean = sum / n
        var dot = 0.0
        var iVar = 0.0
        var ti = 0
        for (y in 0 until th) {
            val rowOff = (oy + y) * rw + ox
            for (x in 0 until tw) {
                val dv = img[rowOff + x] - mean
                dot += dv * tZero[ti++]
                iVar += dv * dv
            }
        }
        val denom = tNorm * sqrt(iVar)
        return if (denom > 1e-6) dot / denom else 0.0
    }

    private fun resizeGray(src: GrayMask, tw: Int, th: Int): GrayMask {
        val out = IntArray(tw * th)
        val fx = src.w.toFloat() / tw
        val fy = src.h.toFloat() / th
        for (y in 0 until th) {
            val sy = (y * fy).coerceIn(0f, (src.h - 1).toFloat())
            val y0 = sy.toInt()
            val y1 = min(src.h - 1, y0 + 1)
            val wy = sy - y0
            for (x in 0 until tw) {
                val sx = (x * fx).coerceIn(0f, (src.w - 1).toFloat())
                val x0 = sx.toInt()
                val x1 = min(src.w - 1, x0 + 1)
                val wx = sx - x0
                val v00 = src.data[y0 * src.w + x0]
                val v10 = src.data[y0 * src.w + x1]
                val v01 = src.data[y1 * src.w + x0]
                val v11 = src.data[y1 * src.w + x1]
                val top = v00 + (v10 - v00) * wx
                val bot = v01 + (v11 - v01) * wx
                out[y * tw + x] = (top + (bot - top) * wy).roundToInt()
            }
        }
        return GrayMask(tw, th, out)
    }

    companion object {
        const val RANK_W = 48
        const val RANK_H = 56
        const val BADGE_W = 24
        const val BADGE_H = 32
        private const val INK_THR = 128

        fun normalizeBinary(bin: BooleanArray, w: Int, h: Int, tw: Int, th: Int): NormalizedTpl? {
            var minX = w
            var minY = h
            var maxX = -1
            var maxY = -1
            for (y in 0 until h) {
                val ro = y * w
                for (x in 0 until w) {
                    if (bin[ro + x]) {
                        if (x < minX) minX = x
                        if (x > maxX) maxX = x
                        if (y < minY) minY = y
                        if (y > maxY) maxY = y
                    }
                }
            }
            if (maxX < minX || maxY < minY) return null
            val cw = maxX - minX + 1
            val ch = maxY - minY + 1
            val aspect = cw.toFloat() / ch.toFloat()
            val scale = min(tw.toFloat() / cw, th.toFloat() / ch)
            val nw = (cw * scale).roundToInt().coerceIn(1, tw)
            val nh = (ch * scale).roundToInt().coerceIn(1, th)
            val ox = (tw - nw) / 2
            val oy = (th - nh) / 2
            val out = ByteArray(tw * th)
            for (y in 0 until nh) {
                val sy0 = minY + (y * ch) / nh
                val sy1 = max(sy0 + 1, minY + ((y + 1) * ch) / nh).coerceAtMost(maxY + 1)
                for (x in 0 until nw) {
                    val sx0 = minX + (x * cw) / nw
                    val sx1 = max(sx0 + 1, minX + ((x + 1) * cw) / nw).coerceAtMost(maxX + 1)
                    var sum = 0
                    var cnt = 0
                    for (sy in sy0 until sy1) {
                        val ro = sy * w
                        for (sx in sx0 until sx1) {
                            if (bin[ro + sx]) sum += 255
                            cnt += 1
                        }
                    }
                    out[(oy + y) * tw + (ox + x)] = (sum / max(1, cnt)).toByte()
                }
            }
            return NormalizedTpl(tw, th, out, aspect)
        }

        private fun scoreMatch(a: NormalizedTpl, b: NormalizedTpl): Double {
            val len = a.w * a.h
            val w = a.w
            val h = a.h
            val ba = BooleanArray(len) { (a.data[it].toInt() and 0xFF) >= INK_THR }
            val bb = BooleanArray(len) { (b.data[it].toInt() and 0xFF) >= INK_THR }
            var sa = 0
            var sb = 0
            var diffSum = 0.0
            for (i in 0 until len) {
                if (ba[i]) sa++
                if (bb[i]) sb++
                diffSum += abs((a.data[i].toInt() and 0xFF) - (b.data[i].toInt() and 0xFF))
            }
            if (sa == 0 || sb == 0) return 0.0

            // 1px 松弛膨胀 F1（与 PC 端 core/templates.py 一致）
            var hitA = 0
            var hitB = 0
            for (y in 0 until h) {
                val y0 = max(0, y - 1)
                val y1 = min(h - 1, y + 1)
                for (x in 0 until w) {
                    val idx = y * w + x
                    val x0 = max(0, x - 1)
                    val x1 = min(w - 1, x + 1)
                    if (ba[idx]) {
                        var found = false
                        outer@ for (ny in y0..y1) {
                            val ro = ny * w
                            for (nx in x0..x1) {
                                if (bb[ro + nx]) { found = true; break@outer }
                            }
                        }
                        if (found) hitA++
                    }
                    if (bb[idx]) {
                        var found = false
                        outer@ for (ny in y0..y1) {
                            val ro = ny * w
                            for (nx in x0..x1) {
                                if (ba[ro + nx]) { found = true; break@outer }
                            }
                        }
                        if (found) hitB++
                    }
                }
            }
            val prec = hitA.toDouble() / sa
            val rec = hitB.toDouble() / sb
            val f1 = if (prec + rec > 0) 2.0 * prec * rec / (prec + rec) else 0.0
            val diff = 1.0 - (diffSum / len) / 255.0
            val sim = 0.72 * f1 + 0.28 * diff
            val arMax = max(a.aspect, b.aspect)
            val arRatio = if (arMax > 0f) (min(a.aspect, b.aspect) / arMax).toDouble() else 1.0
            return 0.88 * sim + 0.12 * arRatio
        }
    }
}
