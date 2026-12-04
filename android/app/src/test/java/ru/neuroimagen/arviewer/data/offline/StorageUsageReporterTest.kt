package ru.neuroimagen.arviewer.data.offline

import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class StorageUsageReporterTest {

    @get:Rule val temporaryFolder = TemporaryFolder()

    private fun setup(): Triple<OfflineFileStore, SavedCodeStore, File> {
        val files = OfflineFileStore(temporaryFolder.newFolder("offline"))
        val store = SavedCodeStore(files.indexFile())
        store.save(SavedCode(uniqueId = "a", displayName = "", publicLink = "/view/a",
            addedAtMillis = 1L, status = DownloadStatus.READY))
        store.save(SavedCode(uniqueId = "b", displayName = "Story B", publicLink = "/view/b",
            addedAtMillis = 2L, status = DownloadStatus.QUEUED))
        return Triple(files, store, files.directory)
    }

    @Test
    fun `reports codes, packages and caches as separate numbers`() = runTest {
        val (files, store, _) = setup()
        File(files.packageDir("a"), "video_a.mp4").writeBytes(ByteArray(2 * 1024 * 1024))
        File(files.packageDir("b"), "preview_b.webp").writeBytes(ByteArray(1024))
        val cache = temporaryFolder.newFolder("cache")
        File(cache, "junk.bin").writeBytes(ByteArray(4096))
        val mediaCache = temporaryFolder.newFolder("video_cache")
        File(mediaCache, "chunk").writeBytes(ByteArray(8192))

        val usage = StorageUsageReporter(files, store, listOf(cache), mediaCache)
            .snapshot("AR-история")

        assertEquals(2, usage.codeCount)
        assertEquals(2L * 1024 * 1024 + 1024L, usage.offlineBytes)
        assertEquals(4096L + 8192L, usage.cacheBytes)
        // Largest first, and an empty title falls back to the neutral label.
        assertEquals("a", usage.stories.first().uniqueId)
        assertEquals("AR-история", usage.stories.first().name)
        assertEquals("Story B", usage.stories.last().name)
        assertTrue(usage.stories.first().downloaded)
    }

    @Test
    fun `clearing the cache keeps packages and the media cache`() = runTest {
        val (files, store, _) = setup()
        val video = File(files.packageDir("a"), "video_a.mp4").apply { writeBytes(ByteArray(2048)) }
        val cache = temporaryFolder.newFolder("cache")
        val junk = File(cache, "junk.bin").apply { writeBytes(ByteArray(4096)) }
        val mediaCache = temporaryFolder.newFolder("video_cache")
        val chunk = File(mediaCache, "chunk").apply { writeBytes(ByteArray(8192)) }

        val freed = StorageUsageReporter(files, store, listOf(cache), mediaCache).clearCache()

        assertEquals(4096L, freed)
        assertFalse(junk.exists())
        assertTrue("Media3 cache is managed by the player", chunk.exists())
        assertTrue("downloaded stories are never deleted here", video.exists())
        assertTrue(files.packageDir("a").isDirectory)
    }

    @Test
    fun `missing directories count as zero`() = runTest {
        val (files, store, _) = setup()
        val usage = StorageUsageReporter(
            files,
            store,
            listOf(File(temporaryFolder.root, "never-created")),
        ).snapshot("AR-история")
        assertEquals(0L, usage.cacheBytes)
        assertEquals(0L, usage.offlineBytes)
    }
}
