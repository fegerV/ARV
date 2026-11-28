package ru.neuroimagen.arviewer.data.offline

import android.content.Context
import com.google.gson.Gson
import com.google.gson.reflect.TypeToken
import ru.neuroimagen.arviewer.data.model.DeviceDiagnosticPayload
import java.util.UUID

/**
 * Persists diagnostic events locally so offline users are not blocked and
 * nothing is lost before a successful upload.
 */
class DeviceDiagnosticQueue(context: Context) {
    private val prefs = context.getSharedPreferences("device_diagnostics", Context.MODE_PRIVATE)
    private val gson = Gson()
    private val type = object : TypeToken<MutableList<DeviceDiagnosticPayload>>() {}.type

    val installationId: String by lazy {
        val stored = prefs.getString("installation_id", null)
        if (stored != null) stored else {
            val fresh = UUID.randomUUID().toString()
            prefs.edit().putString("installation_id", fresh).apply()
            fresh
        }
    }

    @Synchronized
    fun enqueue(payload: DeviceDiagnosticPayload) {
        val all = pending()
        if (all.any { it.eventId == payload.eventId }) return
        all.add(payload)
        prefs.edit().putString("events", gson.toJson(all)).apply()
    }

    @Synchronized
    fun pending(): MutableList<DeviceDiagnosticPayload> {
        val raw = prefs.getString("events", null) ?: return mutableListOf()
        return try {
            gson.fromJson<MutableList<DeviceDiagnosticPayload>>(raw, type) ?: mutableListOf()
        } catch (_: Exception) {
            mutableListOf()
        }
    }

    @Synchronized
    fun acknowledge(eventId: String) {
        val remaining = pending().filterNot { it.eventId == eventId }
        prefs.edit().putString("events", gson.toJson(remaining)).apply()
    }
}
