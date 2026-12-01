package ru.neuroimagen.arviewer

import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.os.SystemClock
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.Until
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import ru.neuroimagen.arviewer.data.offline.*
import java.io.File

/** Emulator-only acceptance fixtures; no live codes or production network needed. */
@RunWith(AndroidJUnit4::class)
class GalleryAcceptanceTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext
    private val device = UiDevice.getInstance(instrumentation)
    private val files = OfflineFileStore(File(context.filesDir, "offline"))
    private val codes = SavedCodeStore(files.indexFile())
    private val screenshots = File(context.getExternalFilesDir(null), "acceptance").apply { mkdirs() }

    @Test fun galleryAcrossWidthsAndFontScales() {
        device.executeShellCommand("cmd connectivity airplane-mode enable")
        seedLegacyCodes()
        try {
            for (width in listOf(320, 360, 393, 412)) {
                for (font in listOf(1.0, 1.5)) {
                    device.executeShellCommand("wm density 160")
                    device.executeShellCommand("wm size ${width}x850")
                    device.executeShellCommand("settings put system font_scale $font")
                    ActivityScenario.launch<SavedCodesActivity>(Intent(context, SavedCodesActivity::class.java)).use {
                        assertTrue(device.wait(Until.hasObject(By.res(context.packageName, "recycler_saved_codes")), 10000))
                        val deadline = SystemClock.elapsedRealtime() + 20000
                        while (SystemClock.elapsedRealtime() < deadline && previewCount() < 12) SystemClock.sleep(100)
                        assertEquals("Legacy markers must get previews without a manifest or network", 12, previewCount())
                        device.waitForIdle()
                        val toolbar = device.findObject(By.text(context.getString(R.string.saved_codes_title)))
                        assertTrue("Toolbar must avoid status bar", toolbar.visibleBounds.top > 0)
                        val buttons = device.findObjects(By.res(context.packageName, "button_saved_primary"))
                        assertTrue(buttons.isNotEmpty())
                        assertTrue(buttons.all { button -> button.visibleBounds.width() >= 100 })
                        capture("gallery-${width}-font-$font")
                        if (width == 393 && font == 1.0) {
                            device.findObjects(By.res(context.packageName, "button_saved_more")).first().click()
                            assertTrue(device.wait(Until.hasObject(By.res(context.packageName, "action_show_qr")), 3000))
                            capture("actions")
                            device.findObject(By.res(context.packageName, "action_show_qr")).click()
                            assertTrue(device.wait(Until.hasObject(By.res(context.packageName, "image_saved_qr")), 3000))
                            capture("qr")
                            device.pressBack()
                            device.findObject(By.res(context.packageName, "filter_favorites")).click()
                            capture("favorites")
                        }
                    }
                }
            }
            // Persisted thumbnails survive removal of all heavy media and restart.
            codes.all().forEach { files.deleteHeavyMedia(it.uniqueId) }
            assertEquals(12, previewCount())
            ActivityScenario.launch<SavedCodesActivity>(Intent(context, SavedCodesActivity::class.java)).use {
                assertTrue(device.wait(Until.hasObject(By.res(context.packageName, "recycler_saved_codes")), 10000))
                capture("previews-after-media-removal")
            }
        } finally {
            device.executeShellCommand("cmd connectivity airplane-mode disable")
            device.executeShellCommand("wm size reset")
            device.executeShellCommand("wm density reset")
            device.executeShellCommand("settings put system font_scale 1.0")
        }
    }

    @Test fun offlineErrorHasWorkingHomeAndBack() {
        device.executeShellCommand("pm grant ${context.packageName} android.permission.CAMERA")
        device.executeShellCommand("pm grant ${context.packageName} android.permission.RECORD_AUDIO")
        val intent = Intent(context, MainActivity::class.java)
            .putExtra(MainActivity.EXTRA_PREPARE_UNIQUE_ID, "missing-offline-fixture")
            .putExtra(MainActivity.EXTRA_PREPARE_MODE, MainActivity.MODE_OPEN_OFFLINE)
        ActivityScenario.launch<MainActivity>(intent).use {
            assertTrue(device.wait(Until.hasObject(By.res(context.packageName, "button_error_home")), 10000))
            capture("offline-error")
            device.findObject(By.res(context.packageName, "button_error_home")).click()
            assertTrue(device.wait(Until.hasObject(By.res(context.packageName, "button_scan_qr")), 3000))
        }
    }

    private fun seedLegacyCodes() {
        codes.all().forEach { codes.remove(it.uniqueId); files.deletePackage(it.uniqueId) }
        repeat(12) { index ->
            val id = "gallery-fixture-$index"
            val bitmap = Bitmap.createBitmap(640, 480, Bitmap.Config.ARGB_8888)
            val canvas = Canvas(bitmap)
            canvas.drawColor(Color.rgb(20 + index * 12, 50, 80 + index * 8))
            val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE; textSize = 90f }
            canvas.drawCircle(320f, 220f, 130f, Paint().apply { color = Color.rgb(30, 130 + index * 8, 90) })
            canvas.drawText("${index + 1}", 285f, 250f, paint)
            files.markerFile(id, null).outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
            bitmap.recycle()
            codes.save(SavedCode(id, if (index == 0) "Наше большое путешествие" else "", "$index", "/view/$id",
                1000L + index, lastOpenedAtMillis = 1000L - index, isFavorite = index == 0))
        }
    }

    private fun previewCount() = codes.all().count { code ->
        files.packageDir(code.uniqueId).listFiles()?.any { it.name.startsWith("preview_") && it.extension == "webp" } == true
    }

    private fun capture(name: String) {
        device.waitForIdle()
        assertTrue(device.takeScreenshot(File(screenshots, "$name.png")))
        device.dumpWindowHierarchy(File(screenshots, "$name.xml"))
    }
}
