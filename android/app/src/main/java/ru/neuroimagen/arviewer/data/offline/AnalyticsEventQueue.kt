package ru.neuroimagen.arviewer.data.offline

import android.content.Context
import com.google.gson.Gson
import com.google.gson.reflect.TypeToken

/**
 * Local queue for V-Portal lifecycle analytics. Events are kept on disk until
 * uploaded; analytics never blocks AR playback.
 */
data class QueuedAnalyticsEvent(
    val eventId: String,
    val eventType: String,
    val uniqueId: String? = null,
    val sessionId: String? = null,
)

class AnalyticsEventQueue(context: Context) {
    private val prefs = context.getSharedPreferences("analytics_events", Context.MODE_PRIVATE)
    private val gson = Gson()
    private val type = object : TypeToken<MutableList<QueuedAnalyticsEvent>>() {}.type

    @Synchronized
    fun enqueue(event: QueuedAnalyticsEvent) {
        val all = pending()
        if (all.any { it.eventId == event.eventId }) return
        all.add(event)
        prefs.edit().putString("events", gson.toJson(all)).apply()
    }

    @Synchronized
    fun pending(): MutableList<QueuedAnalyticsEvent> {
        val raw = prefs.getString("events", null) ?: return mutableListOf()
        return try {
            gson.fromJson<MutableList<QueuedAnalyticsEvent>>(raw, type) ?: mutableListOf()
        } catch (_: Exception) {
            mutableListOf()
        }
    }

    @Synchronized
    fun acknowledge(eventId: String) {
        prefs.edit().putString("events", gson.toJson(pending().filterNot { it.eventId == eventId })).apply()
    }
}
