package ru.neuroimagen.arviewer.data.offline

import ru.neuroimagen.arviewer.data.model.ViewerManifest
import java.text.ParsePosition
import java.text.SimpleDateFormat
import java.util.Locale
import java.util.TimeZone

/** Decides whether a persisted manifest may still be used without network. */
class OfflineValidity(private val nowMillis: () -> Long = System::currentTimeMillis) {

    fun isUsable(manifest: ViewerManifest): Boolean {
        if (!hasPlayableStatus(manifest)) return false
        val now = nowMillis()
        listOf(manifest.expiresAt, manifest.offlineValidUntil).forEach { raw ->
            val at = raw?.toEpochMillis()
            if (!raw.isNullOrBlank() && at == null) return false
            if (at != null && at <= now) return false
        }
        return true
    }

    fun hasPlayableStatus(manifest: ViewerManifest): Boolean =
        manifest.status == "active" || manifest.status == "ready"

    private fun String.toEpochMillis(): Long? {
        val normalized = trim().replace(Regex("\\.(\\d+)(?=Z|[+-]|$)")) {
            "." + it.groupValues[1].take(3).padEnd(3, '0')
        }
        for (pattern in PATTERNS) {
            val format = SimpleDateFormat(pattern, Locale.US).apply {
                timeZone = TimeZone.getTimeZone("UTC")
                isLenient = false
            }
            val position = ParsePosition(0)
            val value = format.parse(normalized, position) ?: continue
            if (position.index == normalized.length) return value.time
        }
        return null
    }

    private companion object {
        val PATTERNS = listOf(
            "yyyy-MM-dd'T'HH:mm:ss.SSSXXX",
            "yyyy-MM-dd'T'HH:mm:ssXXX",
            "yyyy-MM-dd'T'HH:mmXXX",
            "yyyy-MM-dd'T'HH:mm:ss.SSS",
            "yyyy-MM-dd'T'HH:mm:ss",
            "yyyy-MM-dd'T'HH:mm",
            "yyyy-MM-dd",
        )
    }
}
