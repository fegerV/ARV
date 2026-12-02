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
import androidx.recyclerview.widget.GridLayoutManager
import androidx.recyclerview.widget.RecyclerView
import androidx.test.uiautomator.By
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.Until
import org.junit.Assert.*
import org.junit.Before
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
    // Evidence cannot live in the app sandbox: UTP uninstalls the app after
    // the run, which deletes filesDir and Android/data. Write into the app's
    // external files first (the only place the app may write) and mirror the
    // result into Download through the shell, whose files survive uninstall
    // and are readable with adb pull.
    private val screenshots = File(
        context.getExternalFilesDir(null) ?: context.filesDir,
        "acceptance",
    ).apply {
        mkdirs()
        listFiles()?.filter { it.extension == "png" || it.extension == "xml" }?.forEach { it.delete() }
    }

    private val evidenceDir = "/sdcard/Download/vportal-acceptance"

    /**
     * A headless emulator starts the daydream/screensaver after a minute of
     * idle time. Its window covers the app and UiAutomator sees no activity
     * content at all, which used to fail the first test of a run before any
     * screenshot was written. Keep the device awake for the whole run.
     */
    @Before fun keepDeviceAwake() {
        device.wakeUp()
        device.executeShellCommand("wm dismiss-keyguard")
        device.executeShellCommand("settings put system screen_off_timeout 2147483647")
        device.executeShellCommand("svc power stayon true")
    }

    @Test fun galleryAcrossWidthsAndFontScales() {
        device.executeShellCommand("cmd connectivity airplane-mode enable")
        seedLegacyCodes()
        try {
            for (width in listOf(320, 360, 393, 412)) {
                for (font in listOf(1.0, 1.5)) {
                    applyDisplay(width, font)
                    ActivityScenario.launch<SavedCodesActivity>(Intent(context, SavedCodesActivity::class.java)).use { scenario ->
                        val recyclerReady = device.wait(
                            Until.hasObject(By.res(context.packageName, "recycler_saved_codes")),
                            20000,
                        )
                        if (!recyclerReady) capture("gallery-${width}-font-$font-timeout")
                        assertTrue(
                            "Gallery must render at ${width}dp / font $font",
                            recyclerReady,
                        )
                        val deadline = SystemClock.elapsedRealtime() + 20000
                        while (SystemClock.elapsedRealtime() < deadline && previewCount() < 12) SystemClock.sleep(100)
                        assertEquals("Legacy markers must get previews without a manifest or network", 12, previewCount())
                        // The adapter is rebound in one pass after the backfill
                        // finishes; give that refresh a moment before capturing.
                        SystemClock.sleep(1500)
                        device.waitForIdle()
                        // Capture before asserting so a failure still leaves evidence.
                        capture("gallery-${width}-font-$font")

                        // Read the configuration of the activity that is actually on
                        // screen: it is exactly what the grid used to pick a span count.
                        var screenWidthDp = 0
                        var fontScale = 0f
                        var spanCount = 0
                        scenario.onActivity { activity ->
                            screenWidthDp = activity.resources.configuration.screenWidthDp
                            fontScale = activity.resources.configuration.fontScale
                            val recycler = activity.findViewById<RecyclerView>(R.id.recycler_saved_codes)
                            spanCount = (recycler.layoutManager as GridLayoutManager).spanCount
                        }
                        assertTrue(
                            "Width override did not reach the activity: ${screenWidthDp}dp instead of ${width}dp",
                            kotlin.math.abs(screenWidthDp - width) <= 2,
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
                        // the expected column count follows the same rule. Read the
                        // layout manager instead of inferring rows from button tops:
                        // cards in one row may have different heights at large fonts.
                        val effectiveDp = (screenWidthDp / fontScale.coerceAtLeast(1f)).toInt()
                        val expectedColumns = if (effectiveDp < 320) 1 else 2
                        assertEquals(
                            "Expected $expectedColumns column(s) at ${screenWidthDp}dp / " +
                                "font $fontScale",
                            expectedColumns,
                            spanCount,
                        )

                        if (width == 393 && font == 1.0) {
                            device.findObjects(By.res(context.packageName, "button_saved_more")).first().click()
                            assertTrue(device.wait(Until.hasObject(By.res(context.packageName, "action_show_qr")), 3000))
                            capture("actions")
                            device.findObject(By.res(context.packageName, "action_show_qr")).click()
                            assertTrue(device.wait(Until.hasObject(By.res(context.packageName, "image_saved_qr")), 3000))
                            capture("qr")
                            device.pressBack()
                            assertTrue(
                                device.wait(
                                    Until.gone(By.res(context.packageName, "image_saved_qr")),
                                    3000,
                                ),
                            )
                            device.findObject(By.res(context.packageName, "filter_favorites")).click()
                            assertTrue(
                                "Favorites filter must keep only the starred card",
                                waitForPrimaryCount(1, 5000),
                            )
                            capture("favorites")
                            device.findObject(By.res(context.packageName, "filter_offline")).click()
                            assertTrue(
                                "Offline filter must be empty for downloadable fixtures",
                                device.wait(
                                    Until.hasObject(By.res(context.packageName, "button_empty_scan")),
                                    5000,
                                ),
                            )
                            capture("offline-empty")
                            device.findObject(By.res(context.packageName, "filter_all")).click()
                            assertTrue(waitForPrimaryCountAtLeast(2, 5000))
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
            val errorShown = device.wait(
                Until.hasObject(By.res(context.packageName, "button_error_home")),
                20000,
            )
            if (!errorShown) capture("offline-error-timeout")
            assertTrue(
                "Opening a missing offline code must show the error screen with Home",
                errorShown,
            )
            capture("offline-error")
            device.findObject(By.res(context.packageName, "button_error_home")).click()
            assertTrue(device.wait(Until.hasObject(By.res(context.packageName, "button_scan_qr")), 10000))
        }
    }

    /**
     * Applies a display override and waits until the app itself reports it.
     * The overrides propagate asynchronously, so launching the activity right
     * after the shell commands can start it with the previous iteration's
     * configuration (and therefore the previous column count). The app
     * configuration is the authoritative source here: it is exactly what the
     * gallery reads when it decides how many columns to use.
     */
    private fun applyDisplay(widthDp: Int, font: Double) {
        val density = if (font > 1.0) 200 else 160
        device.executeShellCommand("wm density $density")
        device.executeShellCommand("wm size ${widthDp * density / 160}x${850 * density / 160}")
        device.executeShellCommand("settings put system font_scale $font")
        // Best effort: the activity-level assertion below reports the real values
        // if a configuration change is still in flight.
        val deadline = SystemClock.elapsedRealtime() + 8000
        while (SystemClock.elapsedRealtime() < deadline) {
            val config = context.resources.configuration
            if (kotlin.math.abs(config.screenWidthDp - widthDp) <= 2 &&
                kotlin.math.abs(config.fontScale - font.toFloat()) < 0.05f
            ) {
                return
            }
            SystemClock.sleep(100)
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

    private fun waitForPrimaryCount(expected: Int, timeoutMs: Long): Boolean {
        val deadline = SystemClock.elapsedRealtime() + timeoutMs
        while (SystemClock.elapsedRealtime() < deadline) {
            if (device.findObjects(By.res(context.packageName, "button_saved_primary")).size == expected) return true
            SystemClock.sleep(100)
        }
        return false
    }

    private fun waitForPrimaryCountAtLeast(expected: Int, timeoutMs: Long): Boolean {
        val deadline = SystemClock.elapsedRealtime() + timeoutMs
        while (SystemClock.elapsedRealtime() < deadline) {
            if (device.findObjects(By.res(context.packageName, "button_saved_primary")).size >= expected) return true
            SystemClock.sleep(100)
        }
        return false
    }

    private fun capture(name: String) {
        device.waitForIdle()
        val image = File(screenshots, "$name.png")
        assertTrue(
            "Screenshot $name must be saved to ${screenshots.absolutePath}",
            device.takeScreenshot(image),
        )
        assertTrue("Screenshot $name must not be empty", image.length() > 0)
        device.dumpWindowHierarchy(File(screenshots, "$name.xml"))
        publishEvidence(name)
    }

    /** Copies the sandbox screenshots to Download so they outlive uninstall. */
    private fun publishEvidence(name: String) {
        device.executeShellCommand("mkdir -p $evidenceDir")
        device.executeShellCommand("cp -f ${screenshots.absolutePath}/$name.png $evidenceDir/")
        device.executeShellCommand("cp -f ${screenshots.absolutePath}/$name.xml $evidenceDir/")
    }
}
