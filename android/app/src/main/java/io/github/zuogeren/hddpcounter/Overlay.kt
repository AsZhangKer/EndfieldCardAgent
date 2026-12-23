package io.github.zuogeren.hddpcounter

import android.content.Context
import android.graphics.Color
import android.graphics.PixelFormat
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.util.TypedValue
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.widget.LinearLayout
import android.widget.TextView
import kotlin.math.abs
import kotlin.math.roundToInt

/**
 * 悬浮记牌器界面（风格与 PC 端一致：工业暗色 + 荧光黄绿 + 洋红王炸高亮）。
 * 支持拖拽记忆位置、收起为悬浮小标签、点击 -1 / 长按 +1 手动微调、可折叠上/下家出牌历史。
 */
class Overlay(
    private val ctx: Context,
    private val onReset: () -> Unit,
    private val onAdjust: (Rank, Int) -> Unit,
    private val onClose: () -> Unit,
) {
    private val wm = ctx.getSystemService(WindowManager::class.java)
    private val mainHandler = Handler(Looper.getMainLooper())
    private val prefs = ctx.getSharedPreferences("hddp_overlay", Context.MODE_PRIVATE)

    private var root: LinearLayout? = null
    private var params: WindowManager.LayoutParams? = null
    private var expandedBox: LinearLayout? = null
    private var miniPill: TextView? = null
    private var histBox: LinearLayout? = null
    private var histLeft: TextView? = null
    private var histRight: TextView? = null
    private var statusLbl: TextView? = null
    private var histBtn: TextView? = null

    private val cellBoxes = HashMap<Rank, LinearLayout>()
    private val cellTitles = HashMap<Rank, TextView>()
    private val cellCounts = HashMap<Rank, TextView>()

    private var collapsed = false
    private var showHistory = prefs.getBoolean("show_history", false)

    val isShowing: Boolean get() = root != null

    private fun dp(v: Float): Int =
        TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, ctx.resources.displayMetrics).roundToInt()

    private fun roundBg(fill: Int, stroke: Int = BORDER_SUBTLE, radiusDp: Float = 4f): GradientDrawable =
        GradientDrawable().apply {
            setColor(fill)
            cornerRadius = dp(radiusDp).toFloat()
            setStroke(1.coerceAtLeast(dp(0.8f)), stroke)
        }

    fun show() {
        if (root != null) return
        val lp = WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
            } else {
                @Suppress("DEPRECATION")
                WindowManager.LayoutParams.TYPE_PHONE
            },
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
            PixelFormat.TRANSLUCENT,
        ).apply {
            gravity = Gravity.TOP or Gravity.START
            x = prefs.getInt("pos_x_v2", dp(8f))
            y = prefs.getInt("pos_y_v2", dp(2f))
            alpha = prefs.getFloat("alpha", 0.90f)
        }
        params = lp

        val container = LinearLayout(ctx).apply {
            orientation = LinearLayout.VERTICAL
        }

        // 收起态小胶囊
        val pill = TextView(ctx).apply {
            text = "记牌"
            setTextColor(FG_ACCENT)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 11f)
            typeface = Typeface.DEFAULT_BOLD
            setPadding(dp(10f), dp(5f), dp(10f), dp(5f))
            background = roundBg(BG_ROOT, FG_ACCENT, 14f)
            visibility = View.GONE
        }
        attachDrag(pill) {
            collapsed = false
            syncCollapse()
        }
        miniPill = pill
        container.addView(pill)

        // 展开态主卡片
        val box = LinearLayout(ctx).apply {
            orientation = LinearLayout.VERTICAL
            background = roundBg(BG_ROOT, BORDER_SUBTLE, 5f)
            setPadding(dp(4f), dp(3f), dp(4f), dp(4f))
        }
        expandedBox = box

        // 顶栏（可拖拽）
        val bar = LinearLayout(ctx).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(3f), dp(1f), dp(3f), dp(2f))
        }
        attachDrag(bar, null)

        val dot = TextView(ctx).apply {
            text = "●"
            setTextColor(FG_ACCENT)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 9f)
            setPadding(0, 0, dp(4f), 0)
        }
        bar.addView(dot)

        val status = TextView(ctx).apply {
            text = "等待进入牌局"
            setTextColor(FG_TEXT)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 10f)
            maxLines = 1
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        statusLbl = status
        bar.addView(status)

        fun mkBtn(label: String, fg: Int = FG_TEXT, onClick: () -> Unit): TextView =
            TextView(ctx).apply {
                text = label
                setTextColor(fg)
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 9.5f)
                setPadding(dp(6f), dp(2f), dp(6f), dp(2f))
                background = roundBg(BG_BTN, BORDER_SUBTLE, 3f)
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { leftMargin = dp(3f) }
                setOnClickListener { onClick() }
            }

        val btnHist = mkBtn("历史", if (showHistory) FG_ACCENT else FG_TEXT) {
            showHistory = !showHistory
            prefs.edit().putBoolean("show_history", showHistory).apply()
            histBox?.visibility = if (showHistory) View.VISIBLE else View.GONE
            histBtn?.setTextColor(if (showHistory) FG_ACCENT else FG_TEXT)
        }
        histBtn = btnHist
        bar.addView(btnHist)
        bar.addView(mkBtn("重置") { onReset() })
        bar.addView(mkBtn("收起") {
            collapsed = true
            syncCollapse()
        })
        bar.addView(mkBtn("×", Color.parseColor("#FF7A7A")) { onClose() })
        box.addView(bar)

        // 15 列牌数条
        val row = LinearLayout(ctx).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        for (rank in Rank.DISPLAY_ORDER) {
            val cell = LinearLayout(ctx).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.CENTER
                background = roundBg(BG_CELL, BORDER_SUBTLE, 3f)
                layoutParams = LinearLayout.LayoutParams(dp(20f), dp(30f)).apply {
                    leftMargin = dp(0.6f)
                    rightMargin = dp(0.6f)
                }
                setOnClickListener { onAdjust(rank, -1) }
                setOnLongClickListener {
                    onAdjust(rank, +1)
                    true
                }
            }
            val t = TextView(ctx).apply {
                text = rank.label
                gravity = Gravity.CENTER
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 8f)
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(titleColorFor(rank))
            }
            val c = TextView(ctx).apply {
                text = rank.maxCount.toString()
                gravity = Gravity.CENTER
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 11f)
                typeface = Typeface.MONOSPACE
                setTextColor(FG_TEXT)
            }
            cell.addView(t)
            cell.addView(c)
            row.addView(cell)
            cellBoxes[rank] = cell
            cellTitles[rank] = t
            cellCounts[rank] = c
        }
        box.addView(row)

        // 可折叠历史抽屉
        val hist = LinearLayout(ctx).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(4f), dp(3f), dp(4f), dp(1f))
            visibility = if (showHistory) View.VISIBLE else View.GONE
        }
        val hl = TextView(ctx).apply {
            text = "上家：—"
            setTextColor(Color.parseColor("#C8D0DC"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 9f)
        }
        val hr = TextView(ctx).apply {
            text = "下家：—"
            setTextColor(Color.parseColor("#C8D0DC"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 9f)
        }
        hist.addView(hl)
        hist.addView(hr)
        histLeft = hl
        histRight = hr
        histBox = hist
        box.addView(hist)

        container.addView(box)
        root = container
        wm.addView(container, lp)
    }

    fun hide() {
        val v = root ?: return
        try { wm.removeView(v) } catch (_: Throwable) {}
        root = null
    }

    fun setAlpha(alpha: Float) {
        val a = alpha.coerceIn(0.35f, 1.0f)
        prefs.edit().putFloat("alpha", a).apply()
        params?.let { lp ->
            lp.alpha = a
            root?.let { try { wm.updateViewLayout(it, lp) } catch (_: Throwable) {} }
        }
    }

    fun render(
        note: String,
        counts: Map<Rank, Int>,
        rocket: Boolean,
        leftHist: List<String>,
        rightHist: List<String>,
    ) {
        mainHandler.post {
            statusLbl?.text = note
            for (rank in Rank.DISPLAY_ORDER) {
                val cnt = counts[rank] ?: 0
                val box = cellBoxes[rank] ?: continue
                val t = cellTitles[rank] ?: continue
                val c = cellCounts[rank] ?: continue
                c.text = cnt.toString()
                val isJoker = rank == Rank.BIG_JOKER || rank == Rank.SMALL_JOKER
                val bg: Int
                val border: Int
                val tfg: Int
                val cfg: Int
                when {
                    cnt == 0 -> {
                        bg = Color.parseColor("#171A20")
                        border = Color.parseColor("#222730")
                        tfg = FG_MUTED
                        cfg = FG_MUTED
                    }
                    isJoker && rocket -> {
                        bg = BG_CELL_ROCKET
                        border = FG_RED
                        tfg = if (rank == Rank.BIG_JOKER) FG_RED else FG_ACCENT
                        cfg = FG_RED
                    }
                    !isJoker && cnt == 4 -> {
                        bg = BG_CELL_BOMB
                        border = FG_ACCENT
                        tfg = FG_ACCENT
                        cfg = FG_ACCENT
                    }
                    else -> {
                        bg = BG_CELL
                        border = BORDER_SUBTLE
                        tfg = titleColorFor(rank)
                        cfg = FG_TEXT
                    }
                }
                box.background = roundBg(bg, border, 3f)
                t.setTextColor(tfg)
                c.setTextColor(cfg)
            }
            histLeft?.text = "上家：${if (leftHist.isEmpty()) "—" else leftHist.joinToString("  |  ")}"
            histRight?.text = "下家：${if (rightHist.isEmpty()) "—" else rightHist.joinToString("  |  ")}"
        }
    }

    private fun syncCollapse() {
        miniPill?.visibility = if (collapsed) View.VISIBLE else View.GONE
        expandedBox?.visibility = if (collapsed) View.GONE else View.VISIBLE
    }

    private fun attachDrag(target: View, onTap: (() -> Unit)?) {
        var downX = 0f
        var downY = 0f
        var startX = 0
        var startY = 0
        var moved = false
        target.setOnTouchListener { _, ev ->
            val lp = params ?: return@setOnTouchListener false
            when (ev.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    downX = ev.rawX
                    downY = ev.rawY
                    startX = lp.x
                    startY = lp.y
                    moved = false
                    true
                }
                MotionEvent.ACTION_MOVE -> {
                    val dx = (ev.rawX - downX).roundToInt()
                    val dy = (ev.rawY - downY).roundToInt()
                    if (abs(dx) > 6 || abs(dy) > 6) moved = true
                    if (moved) {
                        lp.x = (startX + dx).coerceAtLeast(0)
                        lp.y = (startY + dy).coerceAtLeast(0)
                        root?.let { try { wm.updateViewLayout(it, lp) } catch (_: Throwable) {} }
                    }
                    true
                }
                MotionEvent.ACTION_UP -> {
                    if (moved) {
                        prefs.edit().putInt("pos_x_v2", lp.x).putInt("pos_y_v2", lp.y).apply()
                    } else {
                        onTap?.invoke()
                    }
                    true
                }
                else -> false
            }
        }
    }

    private fun titleColorFor(rank: Rank): Int = when (rank) {
        Rank.BIG_JOKER -> FG_RED
        Rank.R2 -> FG_ACCENT
        else -> FG_TEXT
    }

    companion object {
        private val BG_ROOT = Color.parseColor("#E615181D")
        private val BG_CELL = Color.parseColor("#1F242C")
        private val BG_CELL_BOMB = Color.parseColor("#363315")
        private val BG_CELL_ROCKET = Color.parseColor("#3A1B2E")
        private val BG_BTN = Color.parseColor("#262C36")
        private val BORDER_SUBTLE = Color.parseColor("#2E3540")
        private val FG_TEXT = Color.parseColor("#E8ECF2")
        private val FG_MUTED = Color.parseColor("#67707F")
        private val FG_ACCENT = Color.parseColor("#D7E83C")
        private val FG_RED = Color.parseColor("#FF4F93")
    }
}
