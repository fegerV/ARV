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

/**
 * Uploads queued diagnostics one by one. Analytics never blocks AR playback:
 * failures simply retry with WorkManager backoff and keep events on disk.
 */
class DeviceDiagnosticWorker(
    context: Context,
    params: WorkerParameters,
) : CoroutineWorker(context, params) {

    override suspend fun doWork(): Result {
        val queue = DeviceDiagnosticQueue(applicationContext)
        val client = OkHttpClient.Builder()
            .connectTimeout(10, TimeUnit.SECONDS)
            .readTimeout(15, TimeUnit.SECONDS)
            .build()
        val gson = Gson()
        val base = BuildConfig.API_BASE_URL.let { if (it.endsWith("/")) it else "$it/" }
        val api = Retrofit.Builder()
            .baseUrl(base)
            .client(client)
            .addConverterFactory(GsonConverterFactory.create(gson))
            .build()
            .create(ViewerApi::class.java)

        var uploaded = 0
        for (event in queue.pending()) {
            try {
                val response = api.recordDeviceDiagnostic(event)
                val code: Int = response.raw().code
                if (response.isSuccessful) {
                    queue.acknowledge(event.eventId)
                    uploaded++
                } else if (code >= 500) {
                    return Result.retry()
                } else {
                    // Permanent rejection: drop it so the queue cannot stall.
                    queue.acknowledge(event.eventId)
                }
            } catch (_: Exception) {
                return Result.retry()
            }
        }
        return if (uploaded > 0 || queue.pending().isEmpty()) Result.success() else Result.retry()
    }
}
