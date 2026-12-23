package io.github.zuogeren.hddpcounter

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Bitmap
import android.graphics.PixelFormat
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.IBinder
import android.provider.Settings
import java.util.concurrent.atomic.AtomicBoolean

/**
 * 安卓端前台服务：MediaProjection 抓屏 + 220ms 轮询识别 + 驱动悬浮记牌条。
 * 纯只读，无需无障碍或 Shizuku 权限。
 */
class CaptureService : Service() {

    companion object {
        const val CHANNEL = "hddp_capture"
        const val ACTION_START = "start"
        const val ACTION_STOP = "stop"
        const val EXTRA_CODE = "code"
        const val EXTRA_DATA = "data"
        const val PREFS = "hddp_settings"

        @Volatile var running: Boolean = false
            private set
        @Volatile var lastNote: String = "未启动"
            private set
    }

    private var projection: MediaProjection? = null
    private var reader: ImageReader? = null
    private var display: VirtualDisplay? = null
    private var overlay: Overlay? = null
    private var worker: Thread? = null
    private val stopping = AtomicBoolean(false)

    private val tpl = TemplateSet()
    private val sm = GameStateMachine()
    private val stateLock = Any()

    private var cachedLayout: Layout? = null
    private var reusableBmp: Bitmap? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                stopAll()
                stopSelf()
                return START_NOT_STICKY
            }
            else -> {
                val code = intent?.getIntExtra(EXTRA_CODE, 0) ?: 0
                val data: Intent? = if (Build.VERSION.SDK_INT >= 33) {
                    intent?.getParcelableExtra(EXTRA_DATA, Intent::class.java)
                } else {
                    @Suppress("DEPRECATION")
                    intent?.getParcelableExtra(EXTRA_DATA)
                }
                startForegroundNote(capturing = data != null)
                if (data != null && projection == null) {
                    tpl.load(assets)
                    ensureOverlay()
                    startCapture(code, data)
                }
            }
        }
        return START_NOT_STICKY
    }

    private fun startForegroundNote(capturing: Boolean) {
        val nm = getSystemService(NotificationManager::class.java)
        if (nm.getNotificationChannel(CHANNEL) == null) {
            nm.createNotificationChannel(
                NotificationChannel(CHANNEL, "记牌器抓屏", NotificationManager.IMPORTANCE_LOW)
            )
        }
        val note = Notification.Builder(this, CHANNEL)
            .setContentTitle("环带斗牌记牌器运行中")
            .setContentText("点击返回应用可停止服务")
            .setSmallIcon(android.R.drawable.presence_video_online)
            .setOngoing(true)
            .build()
        val fgsType = if (capturing) {
            ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION or
                ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE
        } else {
            ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE
        }
        startForeground(1, note, fgsType)
    }

    private fun ensureOverlay() {
        if (overlay?.isShowing == true) return
        if (!Settings.canDrawOverlays(this)) return
        overlay = Overlay(
            ctx = this,
            onReset = {
                synchronized(stateLock) { sm.reset() }
                pushRender()
            },
            onAdjust = { rank, delta ->
                synchronized(stateLock) { sm.counter.adjust(rank, delta) }
                pushRender()
            },
            onClose = {
                stopAll()
                stopSelf()
            },
        ).also { it.show() }
        pushRender()
    }

    private fun startCapture(resultCode: Int, data: Intent) {
        val mpm = getSystemService(MediaProjectionManager::class.java)
        val proj = mpm.getMediaProjection(resultCode, data) ?: return
        projection = proj
        proj.registerCallback(object : MediaProjection.Callback() {
            override fun onStop() {
                stopAll()
                stopSelf()
            }
        }, null)

        val dm = resources.displayMetrics
        val w = maxOf(dm.widthPixels, dm.heightPixels)
        val h = minOf(dm.widthPixels, dm.heightPixels)
        val imgReader = ImageReader.newInstance(w, h, PixelFormat.RGBA_8888, 2)
        reader = imgReader
        display = proj.createVirtualDisplay(
            "hddp_counter",
            w,
            h,
            dm.densityDpi,
            DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
            imgReader.surface,
            null,
            null,
        )
        running = true
        stopping.set(false)
        worker = Thread({ loop() }, "hddp-vision").apply {
            isDaemon = true
            start()
        }
    }

    private fun loop() {
        val pollMs = 220L
        while (!stopping.get()) {
            val t0 = System.currentTimeMillis()
            try {
                val bmp = grabLatestBitmap()
                if (bmp != null) {
                    if (bmp.width <= bmp.height) {
                        lastNote = "请横屏运行游戏"
                        overlay?.render(
                            lastNote,
                            synchronized(stateLock) { HashMap(sm.counter.remaining) },
                            synchronized(stateLock) { sm.counter.hasRocketThreat },
                            emptyList(),
                            emptyList(),
                        )
                    } else {
                        val lay = cachedLayout?.takeIf {
                            it.w == bmp.width && it.h == bmp.height
                        } ?: Layout(Fit(bmp.width, bmp.height)).also { cachedLayout = it }

                        val obs = Vision.analyzeFrame(bmp, tpl, lay)
                        synchronized(stateLock) {
                            sm.update(obs)
                            lastNote = sm.statusNote
                        }
                        pushRender()
                    }
                }
            } catch (e: Throwable) {
                lastNote = "识别异常：${e.javaClass.simpleName}"
            }
            val elapsed = System.currentTimeMillis() - t0
            if (elapsed < pollMs) {
                try { Thread.sleep(pollMs - elapsed) } catch (_: InterruptedException) { break }
            }
        }
    }

    private fun grabLatestBitmap(): Bitmap? {
        val r = reader ?: return null
        val image = try { r.acquireLatestImage() } catch (_: Throwable) { null } ?: return null
        try {
            val plane = image.planes[0]
            val buf = plane.buffer
            val pixelStride = plane.pixelStride
            val rowStride = plane.rowStride
            val rowPadding = rowStride - pixelStride * image.width
            val bufWidth = image.width + rowPadding / pixelStride
            var tmp = reusableBmp
            if (tmp == null || tmp.width != bufWidth || tmp.height != image.height) {
                tmp?.recycle()
                tmp = Bitmap.createBitmap(bufWidth, image.height, Bitmap.Config.ARGB_8888)
                reusableBmp = tmp
            }
            buf.rewind()
            tmp.copyPixelsFromBuffer(buf)
            return if (rowPadding == 0) {
                tmp
            } else {
                Bitmap.createBitmap(tmp, 0, 0, image.width, image.height)
            }
        } finally {
            image.close()
        }
    }

    private fun pushRender() {
        val ov = overlay ?: return
        val note: String
        val counts: Map<Rank, Int>
        val rocket: Boolean
        val lh: List<String>
        val rh: List<String>
        synchronized(stateLock) {
            note = sm.statusNote
            counts = HashMap(sm.counter.remaining)
            rocket = sm.counter.hasRocketThreat
            lh = sm.counter.leftHistory.takeLast(6).map { it.text() }
            rh = sm.counter.rightHistory.takeLast(6).map { it.text() }
        }
        ov.render(note, counts, rocket, lh, rh)
    }

    private fun stopAll() {
        if (!stopping.compareAndSet(false, true)) return
        running = false
        lastNote = "已停止"
        worker?.interrupt()
        worker = null
        try { display?.release() } catch (_: Throwable) {}
        display = null
        try { reader?.close() } catch (_: Throwable) {}
        reader = null
        try { projection?.stop() } catch (_: Throwable) {}
        projection = null
        reusableBmp?.recycle()
        reusableBmp = null
        overlay?.hide()
        overlay = null
    }

    override fun onDestroy() {
        stopAll()
        super.onDestroy()
    }
}
