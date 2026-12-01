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
        val format = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss", Locale.US).apply {
            timeZone = TimeZone.getTimeZone("UTC")
            isLenient = false
        }
        val position = ParsePosition(0)
        val value = parse(this, position) ?: return null
        if (position.index < length && this[position.index] != '.') return null
        return value.time
    }
}
