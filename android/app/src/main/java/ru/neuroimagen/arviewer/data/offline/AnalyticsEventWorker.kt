package ru.neuroimagen.arviewer.data.offline

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import com.google.gson.Gson
import okhttp3.OkHttpClient
import retrofit2.Retrofit
import retrofit2.converter.gson.GsonConverterFactory
import ru.neuroimagen.arviewer.BuildConfig
import ru.neuroimagen.arviewer.data.api.ViewerApi
import java.util.concurrent.TimeUnit

class AnalyticsEventWorker(
    context: Context,
    params: WorkerParameters,
) : CoroutineWorker(context, params) {

    override suspend fun doWork(): Result {
        val queue = AnalyticsEventQueue(applicationContext)
        val client = OkHttpClient.Builder()
            .connectTimeout(10, TimeUnit.SECONDS)
            .readTimeout(15, TimeUnit.SECONDS)
            .build()
        val base = BuildConfig.API_BASE_URL.let { if (it.endsWith("/")) it else "$it/" }
        val api = Retrofit.Builder()
            .baseUrl(base)
            .client(client)
            .addConverterFactory(GsonConverterFactory.create(Gson()))
            .build()
            .create(ViewerApi::class.java)

        for (event in queue.pending()) {
            val payload = buildMap {
                put("event_id", event.eventId)
                put("event_type", event.eventType)
                event.uniqueId?.let { put("ar_content_unique_id", it) }
                event.sessionId?.let { put("session_id", it) }
            }
            try {
                val response = api.recordAnalyticsEvent(payload)
                val code: Int = response.raw().code
                if (response.isSuccessful || code == 400) {
                    queue.acknowledge(event.eventId)
                } else if (code >= 500) {
                    return Result.retry()
                }
            } catch (_: Exception) {
                return Result.retry()
            }
        }
        return Result.success()
    }
}
