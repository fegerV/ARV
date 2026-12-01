package ru.neuroimagen.arviewer.data.offline

import ru.neuroimagen.arviewer.data.model.ViewerManifest
import java.text.ParsePosition
import java.text.SimpleDateFormat
import java.util.Locale
import java.util.TimeZone

/** Decides whether a persisted manifest may still be used without network. */
class OfflineValidity(private val nowMillis: () -> Long = System::currentTimeMillis) {

    fun isUsable(manifest: ViewerManifest): Boolean {
        if (!manifest.status.equals("active", ignoreCase = true)) return false
        val now = nowMillis()
        listOf(manifest.expiresAt, manifest.offlineValidUntil).forEach { raw ->
            val at = raw?.toEpochMillis()
            if (at != null && at <= now) return false
        }
        return true
    }

    private fun String.toEpochMillis(): Long? {
        for (pattern in PATTERNS) {
            val format = SimpleDateFormat(pattern, Locale.US).apply {
                timeZone = TimeZone.getTimeZone("UTC")
                isLenient = false
            }
            val position = ParsePosition(0)
            val value = format.parse(this, position) ?: continue
            val rest = substring(position.index)
            // Accept "Z", fractional seconds and numeric UTC offsets; reject
            // trailing garbage so a malformed timestamp is ignored.
            if (rest.isBlank() || rest.startsWith("Z") || rest.startsWith(".") ||
                rest.startsWith("+") || rest.startsWith("-")
            ) {
                return value.time
            }
        }
        return null
    }

    private companion object {
        val PATTERNS = listOf(
            "yyyy-MM-dd'T'HH:mm:ss",
            "yyyy-MM-dd'T'HH:mm",
            "yyyy-MM-dd",
        )
    }
}
