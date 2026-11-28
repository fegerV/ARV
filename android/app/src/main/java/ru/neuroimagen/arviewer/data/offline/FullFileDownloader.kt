package ru.neuroimagen.arviewer.data.offline

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.io.FileOutputStream
import java.io.IOException

/**
 * Streams a complete file to a `.part` file and atomically renames it only
 * after size/checksum verification. Supports HTTP Range resume and cancellation.
 */
class FullFileDownloader(private val client: OkHttpClient) {

    suspend fun download(
        initialUrl: String,
        target: File,
        expectedSize: Long?,
        expectedChecksum: String?,
        part: File = File(target.parentFile, "${target.name}.part"),
        onProgress: (bytesReceived: Long, totalBytes: Long?) -> Unit = { _, _ -> },
        isCancelled: () -> Boolean = { false },
        refreshUrl: suspend () -> String? = { null },
        maxAttempts: Int = 3,
    ): Boolean = withContext(Dispatchers.IO) {
        var url = initialUrl
        var refreshed = false

        repeat(maxAttempts) { attempt ->
            if (isCancelled()) return@withContext false
            try {
                val offset = if (part.exists()) part.length() else 0L
                val request = Request.Builder()
                    .url(url)
                    .apply { if (offset > 0) header("Range", "bytes=$offset-") }
                    .build()

                client.newCall(request).execute().use { response ->
                    when (response.code) {
                        403 -> {
                            if (!refreshed) {
                                refreshUrl()?.let { fresh ->
                                    url = fresh
                                    refreshed = true
                                    return@use
                                }
                            }
                            return@withContext false
                        }
                        200, 206 -> {
                            val body = response.body ?: return@withContext false
                            val append = response.code == 206 && offset > 0
                            val contentLength = body.contentLength().takeIf { it > 0 }?.let {
                                if (append) offset + it else it
                            }
                            if (!append && part.exists() && !part.delete()) return@withContext false

                            FileOutputStream(part, append).use { output ->
                                val buffer = ByteArray(64 * 1024)
                                var received = if (append) offset else 0L
                                body.byteStream().use { input ->
                                    while (true) {
                                        if (isCancelled()) return@withContext false
                                        val read = input.read(buffer)
                                        if (read <= 0) break
                                        output.write(buffer, 0, read)
                                        received += read
                                        onProgress(received, contentLength)
                                    }
                                }
                                output.flush()
                            }
                        }
                        else -> {
                            if (attempt == maxAttempts - 1) return@withContext false
                            return@use
                        }
                    }
                }

                if (!OfflineFileStore.matches(part, expectedSize, expectedChecksum)) return@withContext false
                return@withContext OfflineFileStore(root = target.parentFile!!).commit(part, target)
            } catch (cause: IOException) {
                if (attempt == maxAttempts - 1) return@withContext false
                delay(300L * (attempt + 1))
            }
        }
        false
    }
}
