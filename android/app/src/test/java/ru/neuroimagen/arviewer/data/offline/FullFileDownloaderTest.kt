package ru.neuroimagen.arviewer.data.offline

import kotlinx.coroutines.test.runTest
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.security.MessageDigest

class FullFileDownloaderTest {

    @get:Rule
    val temp = TemporaryFolder()

    private fun sha(value: String): String =
        MessageDigest.getInstance("SHA-256").digest(value.toByteArray())
            .joinToString("") { "%02x".format(it) }

    @Test
    fun `downloads streams verifies and atomically renames`() = runTest {
        val server = MockWebServer()
        server.enqueue(MockResponse().setBody("hello"))
        server.start()
        try {
            val target = File(temp.root, "video.mp4")
            val ok = FullFileDownloader(OkHttpClient()).downloadDefault(
                initialUrl = server.url("/v").toString(),
                target = target,
                expectedSize = 5L,
                expectedChecksum = sha("hello"),
            )
            assertTrue(ok)
            assertEquals("hello", target.readText())
            assertFalse(File(temp.root, "video.mp4.part").exists())
        } finally {
            server.shutdown()
        }
    }

    @Test
    fun `refreshes expired url once`() = runTest {
        val server = MockWebServer()
        server.enqueue(MockResponse().setResponseCode(403))
        server.enqueue(MockResponse().setBody("fresh"))
        server.start()
        try {
            val target = File(temp.root, "refresh.mp4")
            var refreshed = false
            val ok = FullFileDownloader(OkHttpClient()).downloadDefault(
                initialUrl = server.url("/expired").toString(),
                target = target,
                expectedSize = 5L,
                expectedChecksum = null,
                refreshUrl = { refreshed = true; server.url("/fresh").toString() },
            )
            assertTrue(ok)
            assertTrue(refreshed)
            assertEquals("fresh", target.readText())
        } finally {
            server.shutdown()
        }
    }

    @Test
    fun `resumes from part file with range response`() = runTest {
        val server = MockWebServer()
        server.enqueue(
            MockResponse()
                .setResponseCode(206)
                .setHeader("Content-Range", "bytes 3-4/5")
                .setBody("lo"),
        )
        server.start()
        try {
            val target = File(temp.root, "resume.mp4")
            val part = File(temp.root, "resume.mp4.part")
            part.writeText("hel")
            val ok = FullFileDownloader(OkHttpClient()).downloadDefault(
                initialUrl = server.url("/v").toString(),
                target = target,
                expectedSize = 5L,
                expectedChecksum = sha("hello"),
                part = part,
            )
            assertTrue(ok)
            assertEquals("hello", target.readText())
            val range = server.takeRequest().getHeader("Range")
            assertEquals("bytes=3-", range)
        } finally {
            server.shutdown()
        }
    }

    @Test
    fun `cancellation does not publish a file`() = runTest {
        val server = MockWebServer()
        server.enqueue(MockResponse().setBody("hello"))
        server.start()
        try {
            val target = File(temp.root, "cancel.mp4")
            val ok = FullFileDownloader(OkHttpClient()).downloadDefault(
                initialUrl = server.url("/v").toString(),
                target = target,
                expectedSize = 5L,
                expectedChecksum = null,
                isCancelled = { true },
            )
            assertFalse(ok)
            assertFalse(target.exists())
        } finally {
            server.shutdown()
        }
    }

    @Test
    fun `size mismatch never becomes ready`() = runTest {
        val server = MockWebServer()
        server.enqueue(MockResponse().setBody("hello"))
        server.start()
        try {
            val target = File(temp.root, "bad.mp4")
            val ok = FullFileDownloader(OkHttpClient()).downloadDefault(
                initialUrl = server.url("/v").toString(),
                target = target,
                expectedSize = 99L,
                expectedChecksum = null,
            )
            assertFalse(ok)
            assertFalse(target.exists())
        } finally {
            server.shutdown()
        }
    }
}

/** Keeps the original default-argument call style while the production class
 * implements a parameter-complete [FileDownloader] interface. */
private suspend fun FullFileDownloader.downloadDefault(
    initialUrl: String,
    target: File,
    expectedSize: Long?,
    expectedChecksum: String?,
    part: File = File(target.parentFile, "${target.name}.part"),
    onProgress: (Long, Long?) -> Unit = { _, _ -> },
    isCancelled: () -> Boolean = { false },
    refreshUrl: suspend () -> String? = { null },
    maxAttempts: Int = 3,
): Boolean = download(
    initialUrl, target, expectedSize, expectedChecksum,
    part, onProgress, isCancelled, refreshUrl, maxAttempts,
)
