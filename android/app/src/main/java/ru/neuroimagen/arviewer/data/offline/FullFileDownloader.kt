package ru.neuroimagen.arviewer.data.offline

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.launch
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import java.io.File
import java.io.FileOutputStream
import java.io.IOException

/**
 * Streams a complete file to a `.part` file and atomically renames it only
 * after size/checksum verification. Supports HTTP Range resume and cancellation.
 */
interface FileDownloader {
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
    ): Boolean
}

class FullFileDownloader(private val client: OkHttpClient) : FileDownloader {

    private sealed interface Outcome {
        /** Body completely written to the part file; safe to verify and publish. */
        data class Written(val total: Long?) : Outcome
        /** URL expired: refresh succeeded, retry with a clean part. */
        data class Refresh(val url: String) : Outcome
        /** Transient failure: bounded retry with backoff. */
        data object Retry : Outcome
        /** Range response unusable: drop .part and restart from byte 0. */
        data object Restart : Outcome
        /** Permanent failure: no publish, no further requests. */
        data object Fatal : Outcome
    }

    override suspend fun download(
        initialUrl: String,
        target: File,
        expectedSize: Long?,
        expectedChecksum: String?,
        part: File,
        onProgress: (bytesReceived: Long, totalBytes: Long?) -> Unit,
        isCancelled: () -> Boolean,
        refreshUrl: suspend () -> String?,
        maxAttempts: Int,
    ): Boolean = withContext(Dispatchers.IO) {
        var url = initialUrl
        var refreshed = false
        var discardPartNext = false
        var requests = 0

        downloadLoop@ while (requests < maxAttempts) {
            currentCoroutineContext().ensureActive()
            if (isCancelled()) return@withContext false

            if (discardPartNext) {
                discardPartNext = false
                if (part.exists() && !part.delete()) return@withContext false
            }

            val offset = if (part.exists()) part.length() else 0L
            requests++

            val outcome: Outcome = try {
                requestOnce(
                    url = url,
                    part = part,
                    offset = offset,
                    expectedSize = expectedSize,
                    onProgress = onProgress,
                    isCancelled = isCancelled,
                    canRefresh = !refreshed,
                    refreshUrl = refreshUrl,
                )
            } catch (_: IOException) {
                Outcome.Retry
            }

            when (outcome) {
                is Outcome.Written -> {
                    currentCoroutineContext().ensureActive()
                    if (isCancelled()) return@withContext false
                    if (!OfflineFileStore.matches(part, expectedSize, expectedChecksum)) {
                        part.delete()
                        return@withContext false
                    }
                    return@withContext OfflineFileStore(root = target.parentFile!!)
                        .commit(part, target)
                }

                is Outcome.Refresh -> {
                    if (refreshed) return@withContext false
                    refreshed = true
                    url = outcome.url
                    discardPartNext = true
                    continue@downloadLoop
                }

                Outcome.Retry -> {
                    if (requests >= maxAttempts) return@withContext false
                    delay(300L * requests)
                }

                Outcome.Restart -> {
                    if (part.exists() && !part.delete()) return@withContext false
                    if (requests >= maxAttempts) return@withContext false
                }

                Outcome.Fatal -> return@withContext false
            }
        }
        false
    }

    private suspend fun requestOnce(
        url: String,
        part: File,
        offset: Long,
        expectedSize: Long?,
        onProgress: (Long, Long?) -> Unit,
        isCancelled: () -> Boolean,
        canRefresh: Boolean,
        refreshUrl: suspend () -> String?,
    ): Outcome {
        val request = Request.Builder()
            .url(url)
            .apply { if (offset > 0) header("Range", "bytes=$offset-") }
            .build()

        val call = client.newCall(request)
        // Keep cancellation attached while a blocking response body is being read,
        // not just until response headers arrive.
        val cancellation = CoroutineScope(currentCoroutineContext()).launch(start = CoroutineStart.UNDISPATCHED) {
            try { awaitCancellation() } finally { call.cancel() }
        }
        try {
        val response = suspendCancellableCoroutine<Response> { continuation ->
            continuation.invokeOnCancellation { call.cancel() }
            call.enqueue(object : okhttp3.Callback {
                override fun onFailure(call: okhttp3.Call, e: IOException) {
                    if (continuation.isActive) continuation.resumeWithException(e)
                }
                override fun onResponse(call: okhttp3.Call, response: Response) {
                    continuation.resume(response) { _, value, _ -> value.close() }
                }
            })
        }
        response.use {
            when (response.code) {
                401, 403 -> {
                    if (!canRefresh) return Outcome.Fatal
                    val fresh = refreshUrl() ?: return Outcome.Fatal
                    return Outcome.Refresh(fresh)
                }

                429, in 500..599 -> return Outcome.Retry

                200 -> {
                    if (part.exists() && !part.delete()) return Outcome.Fatal
                    return write(response, part, 0L, false, onProgress, isCancelled)
                }

                206 -> {
                    val (start, end, total) = response.header("Content-Range")
                        ?.let(::parseContentRange)
                        ?: return Outcome.Restart
                    val bodyLength = response.body?.contentLength()?.takeIf { it >= 0 }

                    if (start != offset) return Outcome.Restart
                    if (bodyLength != null && end - start + 1L != bodyLength) return Outcome.Restart
                    if (expectedSize != null && total > 0 && total != expectedSize) return Outcome.Fatal

                    val append = start > 0
                    if (!append && part.exists() && !part.delete()) return Outcome.Fatal
                    return write(response, part, start, append, onProgress, isCancelled)
                }

                else -> return Outcome.Fatal
            }
        }
        } finally {
            cancellation.cancel()
        }
    }

    private suspend fun write(
        response: Response,
        part: File,
        startAt: Long,
        append: Boolean,
        onProgress: (Long, Long?) -> Unit,
        isCancelled: () -> Boolean,
    ): Outcome {
        val body = response.body ?: return Outcome.Fatal
        val knownLength = body.contentLength().takeIf { it >= 0 }
        val total = if (knownLength != null) startAt + knownLength else null

        FileOutputStream(part, append).use { output ->
            body.byteStream().use { input ->
                val buffer = ByteArray(64 * 1024)
                var received = startAt
                while (true) {
                    currentCoroutineContext().ensureActive()
                    if (isCancelled()) return Outcome.Fatal
                    val read = input.read(buffer)
                    if (read < 0) break
                    if (read == 0) continue
                    output.write(buffer, 0, read)
                    received += read
                    onProgress(received, total)
                }
            }
            output.flush()
        }
        return Outcome.Written(total)
    }

    private companion object {
        private val CONTENT_RANGE =
            Regex("^bytes\\s+(\\d+)-(\\d+)/(\\d+|\\*)$", RegexOption.IGNORE_CASE)

        private fun parseContentRange(header: String): Triple<Long, Long, Long>? {
            val match = CONTENT_RANGE.matchEntire(header.trim()) ?: return null
            val start = match.groupValues[1].toLong()
            val end = match.groupValues[2].toLong()
            if (end < start) return null
            val total = if (match.groupValues[3] == "*") -1L else match.groupValues[3].toLong()
            return Triple(start, end, total)
        }
    }
}
