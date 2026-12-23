package io.github.zuogeren.hddpcounter

import android.app.Activity
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.media.projection.MediaProjectionManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.util.TypedValue
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast

/**
 * 简洁的两步启动界面：
 * ① 授权悬浮窗权限
 * ② 授权抓屏并启动悬浮记牌器（纯只读，无需无障碍或 Shizuku）
 */
class MainActivity : Activity() {

    private lateinit var statusTv: TextView
    private lateinit var btnOverlay: Button
    private lateinit var btnStart: Button

    private val reqCapture = 1001
    private val reqOverlay = 1002

    private fun dp(v: Float): Int =
        TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, resources.displayMetrics).toInt()

    private fun cardBg(fill: Int, stroke: Int = Color.parseColor("#2E3540")): GradientDrawable =
        GradientDrawable().apply {
            setColor(fill)
            cornerRadius = dp(8f).toFloat()
            setStroke(dp(1f), stroke)
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val root = ScrollView(this).apply {
            setBackgroundColor(Color.parseColor("#12151A"))
        }
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20f), dp(36f), dp(20f), dp(24f))
        }

        val title = TextView(this).apply {
            text = "环带斗牌记牌器"
            setTextColor(Color.parseColor("#D7E83C"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 22f)
            typeface = Typeface.DEFAULT_BOLD
        }
        val sub = TextView(this).apply {
            text = "v${BuildConfig.VERSION_NAME} · 纯视觉只读（无需无障碍 / Shizuku）"
            setTextColor(Color.parseColor("#8F98A8"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            setPadding(0, dp(4f), 0, dp(18f))
        }
        col.addView(title)
        col.addView(sub)

        // 状态卡
        val statusCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = cardBg(Color.parseColor("#1B1F26"))
            setPadding(dp(14f), dp(12f), dp(14f), dp(12f))
        }
        statusTv = TextView(this).apply {
            setTextColor(Color.parseColor("#E8ECF2"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
        }
        statusCard.addView(statusTv)
        col.addView(statusCard)

        // ① 悬浮窗授权
        btnOverlay = Button(this).apply {
            text = "① 授权悬浮窗权限"
            isAllCaps = false
            setTextColor(Color.parseColor("#E8ECF2"))
            background = cardBg(Color.parseColor("#262C36"))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, dp(48f)
            ).apply { topMargin = dp(16f) }
            setOnClickListener {
                val i = Intent(
                    Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                    Uri.parse("package:$packageName")
                )
                @Suppress("DEPRECATION")
                startActivityForResult(i, reqOverlay)
            }
        }
        col.addView(btnOverlay)

        // ② 抓屏并启动
        btnStart = Button(this).apply {
            text = "② 授权抓屏并启动记牌器"
            isAllCaps = false
            setTextColor(Color.parseColor("#15181D"))
            typeface = Typeface.DEFAULT_BOLD
            background = cardBg(Color.parseColor("#D7E83C"), Color.parseColor("#D7E83C"))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, dp(48f)
            ).apply { topMargin = dp(12f) }
            setOnClickListener {
                if (!Settings.canDrawOverlays(this@MainActivity)) {
                    Toast.makeText(this@MainActivity, "请先完成第 ① 步悬浮窗授权", Toast.LENGTH_SHORT).show()
                    return@setOnClickListener
                }
                val mpm = getSystemService(MediaProjectionManager::class.java)
                @Suppress("DEPRECATION")
                startActivityForResult(mpm.createScreenCaptureIntent(), reqCapture)
            }
        }
        col.addView(btnStart)

        // 停止按钮
        val btnStop = Button(this).apply {
            text = "停止记牌器"
            isAllCaps = false
            setTextColor(Color.parseColor("#FF7A7A"))
            background = cardBg(Color.parseColor("#221C20"))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, dp(44f)
            ).apply { topMargin = dp(10f) }
            setOnClickListener {
                startService(Intent(this@MainActivity, CaptureService::class.java).apply {
                    action = CaptureService.ACTION_STOP
                })
                refreshStatus()
            }
        }
        col.addView(btnStop)

        // 使用说明
        val tips = TextView(this).apply {
            text = """
                使用提示：
                • 启动后切入《明日方舟：终末地》横屏游玩环带斗牌。
                • 悬浮条默认靠左上角显示，可拖动到空白处，避免挡住手牌、顶牌和中央出牌区。
                • 点击单个点数格可 -1，长按可 +1 手动微调。
                • 展开「历史」可查看上/下家出牌与「放弃」记录；点「收起」缩为小胶囊。
            """.trimIndent()
            setTextColor(Color.parseColor("#8F98A8"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 11.5f)
            setLineSpacing(dp(4f).toFloat(), 1f)
            setPadding(dp(2f), dp(18f), dp(2f), 0)
        }
        col.addView(tips)

        root.addView(col)
        setContentView(root)
    }

    override fun onResume() {
        super.onResume()
        refreshStatus()
    }

    private fun refreshStatus() {
        val hasOv = Settings.canDrawOverlays(this)
        btnOverlay.text = if (hasOv) "① 悬浮窗权限（已授权）" else "① 授权悬浮窗权限"
        statusTv.text = buildString {
            append("悬浮窗权限：").append(if (hasOv) "已授权" else "未授权").append("\n")
            append("运行状态：").append(if (CaptureService.running) "运行中" else "未启动")
            if (CaptureService.running) {
                append("（").append(CaptureService.lastNote).append("）")
            }
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == reqOverlay) {
            refreshStatus()
            return
        }
        if (requestCode == reqCapture && resultCode == RESULT_OK && data != null) {
            val svc = Intent(this, CaptureService::class.java).apply {
                action = CaptureService.ACTION_START
                putExtra(CaptureService.EXTRA_CODE, resultCode)
                putExtra(CaptureService.EXTRA_DATA, data)
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                startForegroundService(svc)
            } else {
                startService(svc)
            }
            Toast.makeText(this, "记牌器已启动，请切换到游戏", Toast.LENGTH_SHORT).show()
            moveTaskToBack(true)
        }
    }
}
