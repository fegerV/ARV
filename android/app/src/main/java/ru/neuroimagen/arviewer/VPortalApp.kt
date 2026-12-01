package ru.neuroimagen.arviewer

import android.app.Application
import dagger.hilt.android.HiltAndroidApp
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import ru.neuroimagen.arviewer.data.offline.MarkerPreviewGenerator
import ru.neuroimagen.arviewer.data.offline.SavedCodeStore
import ru.neuroimagen.arviewer.util.CrashReporter
import javax.inject.Inject

/**
 * Application entry point.
 *
 * [HiltAndroidApp] triggers Hilt code generation and serves as the
 * application-level dependency container.
 * Initializes Firebase Crashlytics for crash reporting.
 */
@HiltAndroidApp
class VPortalApp : Application() {

    @Inject lateinit var savedCodes: SavedCodeStore
    @Inject lateinit var previews: MarkerPreviewGenerator

    override fun onCreate() {
        super.onCreate()
        CrashReporter.init(enabled = !BuildConfig.DEBUG)

        val prefs = getSharedPreferences("vportal_upgrade", MODE_PRIVATE)
        if (!prefs.getBoolean("preview_backfill_111", false)) {
            CoroutineScope(SupervisorJob() + Dispatchers.IO).launch {
                try {
                    savedCodes.all().forEach { code -> previews.backfill(code.uniqueId) }
                } finally {
                    prefs.edit().putBoolean("preview_backfill_111", true).apply()
                }
            }
        }
    }
}
