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
                    applyDisplay(width, font)
                    ActivityScenario.launch<SavedCodesActivity>(Intent(context, SavedCodesActivity::class.java)).use {
                        assertTrue(device.wait(Until.hasObject(By.res(context.packageName, "recycler_saved_codes")), 10000))
                        val deadline = SystemClock.elapsedRealtime() + 20000
                        while (SystemClock.elapsedRealtime() < deadline && previewCount() < 12) SystemClock.sleep(100)
                        assertEquals("Legacy markers must get previews without a manifest or network", 12, previewCount())
                        device.waitForIdle()
                        // Capture before asserting so a failure still leaves evidence.
                        capture("gallery-${width}-font-$font")

                        val config = context.resources.configuration
                        assertTrue(
                            "Width override did not reach the app: ${config.screenWidthDp}dp instead of ${width}dp",
                            kotlin.math.abs(config.screenWidthDp - width) <= 2,
                        )

                        val toolbar = device.findObject(By.text(context.getString(R.string.saved_codes_title)))
                        assertNotNull("Toolbar title must be visible", toolbar)
                        assertTrue("Toolbar must avoid status bar", toolbar!!.visibleBounds.top > 0)

                        val buttons = device.findObjects(By.res(context.packageName, "button_saved_primary"))
                        assertTrue("Cards must be rendered", buttons.isNotEmpty())
                        assertTrue("Primary buttons must stay tappable", buttons.all { it.visibleBounds.width() >= 100 })
                        assertTrue(
                            "Cards must not overflow the screen",
                            buttons.all { it.visibleBounds.right <= device.displayWidth },
                        )

                        // The grid holds two columns while the effective width stays at
                        // or above 320 dp and drops to one below that (large font), so
                        // the expected column count follows the same rule.
                        val effectiveDp = (config.screenWidthDp / config.fontScale.coerceAtLeast(1f)).toInt()
                        val expectedColumns = if (effectiveDp < 320) 1 else 2
                        val firstRowTop = buttons.minOf { it.visibleBounds.top }
                        val firstRowCount = buttons.count { it.visibleBounds.top == firstRowTop }
                        assertEquals(
                            "Expected $expectedColumns column(s) at ${config.screenWidthDp}dp / " +
                                "font ${config.fontScale}, first row held $firstRowCount",
                            expectedColumns,
                            firstRowCount,
                        )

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
                            val search = device.findObject(By.res(context.packageName, "edit_saved_search"))
                            search.click()
                            search.text = "no matching story"
                            assertTrue(device.wait(Until.hasObject(By.res(context.packageName, "button_empty_scan")), 3000))
                            capture("search-empty-keyboard")
                            device.pressBack()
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

    /**
     * Applies a display override and waits until the system actually reports it.
     * The overrides propagate asynchronously, so launching the activity right
     * after the shell commands can start it with the previous iteration's
     * configuration (and therefore the previous column count).
     */
    private fun applyDisplay(widthDp: Int, font: Double) {
        val density = if (font > 1.0) 200 else 160
        val size = "${widthDp * density / 160}x${850 * density / 160}"
        device.executeShellCommand("wm density $density")
        device.executeShellCommand("wm size $size")
        device.executeShellCommand("settings put system font_scale $font")
        val deadline = SystemClock.elapsedRealtime() + 10000
        while (SystemClock.elapsedRealtime() < deadline) {
            val appliedSize = device.executeShellCommand("wm size").contains(size)
            val appliedDensity = device.executeShellCommand("wm density").contains("Override density: $density")
            if (appliedSize && appliedDensity) {
                SystemClock.sleep(300)
                return
            }
            SystemClock.sleep(100)
        }
        fail("Display override ${size}@${density}dpi was not applied within 10s")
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
