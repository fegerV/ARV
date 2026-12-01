package ru.neuroimagen.arviewer.data.offline

import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import ru.neuroimagen.arviewer.data.model.ViewerManifest
import ru.neuroimagen.arviewer.data.model.ViewerManifestVideo
import java.awt.image.BufferedImage
import java.io.ByteArrayOutputStream
import java.io.File
import javax.imageio.ImageIO

@OptIn(ExperimentalCoroutinesApi::class)
class OfflineContentRepositoryImplTest {

    @get:Rule val temporaryFolder = TemporaryFolder()

    @Test
    fun `failed forced refresh keeps the verified package and its manifest`() = runTest {
        val setup = Setup(temporaryFolder.newFolder("fallback"))
        val old = setup.publish(revision = "old", marker = setup.markerBytes, video = "old-video".toByteArray())
        val fresh = setup.manifest(
            revision = "new",
            marker = "new-marker".toByteArray(),
            video = "new-video".toByteArray(),
        )
        val repo = setup.repository { _, _, _ -> false }

        val result = repo.ensureReady(fresh, "id", force = true)

        assertTrue(result is EnsureResult.Ready)
        assertEquals("old", (result as EnsureResult.Ready).pkg.manifest.markerRevision)
        assertEquals(old.first.readBytes().asList(), setup.files.markerFile("id", "old").readBytes().asList())
        assertEquals(old.second.readBytes().asList(), setup.files.videoFile("id", "old").readBytes().asList())
        assertEquals("old", setup.files.readManifest("id")?.markerRevision)
        assertFalse(setup.files.previewFile("id", "new").exists())
    }

    @Test
    fun `successful forced refresh publishes atomically and generates a preview`() = runTest {
        val setup = Setup(temporaryFolder.newFolder("publish"))
        setup.publish(revision = "old", marker = setup.markerBytes, video = "old-video".toByteArray())
        val newMarker = setup.markerBytes
        val newVideo = "new-video".toByteArray()
        val fresh = setup.manifest(revision = "new", marker = newMarker, video = newVideo)
        val repo = setup.repository { target, _, _ ->
            target.writeBytes(if (target.name.startsWith("marker_")) newMarker else newVideo)
            true
        }

        val result = repo.ensureReady(fresh, "id", force = true)

        assertTrue(result is EnsureResult.Ready)
        val manifest = setup.files.readManifest("id")
        assertEquals("new", manifest?.markerRevision)
        assertFalse(setup.files.markerFile("id", "old").exists())
        assertFalse(setup.files.videoFile("id", "old").exists())
        assertNotNull(setup.files.previewFile("id", "new").takeIf { it.exists() && it.length() > 0 })
    }

    @Test
    fun `progress combines bytes from both files`() = runTest {
        val setup = Setup(temporaryFolder.newFolder("progress"))
        val marker = setup.markerBytes
        val video = "video".toByteArray()
        val manifest = setup.manifest(revision = "r1", marker = marker, video = video)
        val repo = setup.repository { target, onProgress, _ ->
            val bytes = if (target.name.startsWith("marker_")) marker else video
            target.writeBytes(bytes)
            for (chunk in 1..4) onProgress(bytes.size.toLong() * chunk / 4, bytes.size.toLong())
            true
        }
        val observed = mutableListOf<DownloadProgress>()
        val collector = launch { repo.progress("id").collect { observed += it } }

        val result = repo.ensureReady(manifest, "id")
        collector.cancel()

        assertTrue(result is EnsureResult.Ready)
        val final = repo.progress("id").value
        assertEquals(marker.size.toLong() + video.size, final.bytesReceived)
        assertEquals(marker.size.toLong() + video.size, final.totalBytes)
        assertEquals(100, final.percent)
        assertTrue(observed.any { it.stage == DownloadStage.VIDEO && it.bytesReceived > marker.size })
    }

    @Test
    fun `cancellation during video leaves the published files untouched`() = runTest {
        val setup = Setup(temporaryFolder.newFolder("cancel"))
        val oldMarker = setup.markerBytes
        val oldVideo = "old-video".toByteArray()
        setup.publish(revision = "old", marker = oldMarker, video = oldVideo)
        val fresh = setup.manifest(
            revision = "new",
            marker = "new-marker".toByteArray(),
            video = "new-video".toByteArray(),
        )
        lateinit var repo: OfflineContentRepositoryImpl
        repo = setup.repository { target, _, _ ->
            if (target.name.startsWith("video_")) repo.cancel("id")
            true
        }

        val result = repo.ensureReady(fresh, "id", force = true)

        assertTrue(result is EnsureResult.Failed)
        assertTrue((result as EnsureResult.Failed).cancelled)
        assertEquals(oldMarker.asList(), setup.files.markerFile("id", "old").readBytes().asList())
        assertEquals(oldVideo.asList(), setup.files.videoFile("id", "old").readBytes().asList())
        assertEquals("old", setup.files.readManifest("id")?.markerRevision)
    }

    private class Setup(root: File) {
        val files = OfflineFileStore(root)
        val markerBytes: ByteArray = smallPng()
        var previewCalls = 0
        val previews = object : MarkerPreviews {
            override suspend fun ensure(uniqueId: String, revision: String?, pruneStale: Boolean): File? {
                previewCalls++
                val target = files.previewFile(uniqueId, revision)
                target.writeBytes(byteArrayOf(1, 2, 3))
                return target
            }
            override suspend fun backfill(uniqueId: String): File? = null
        }

        fun publish(revision: String, marker: ByteArray, video: ByteArray): Pair<File, File> {
            val markerFile = files.markerFile("id", revision).apply { writeBytes(marker) }
            val videoFile = files.videoFile("id", revision).apply { writeBytes(video) }
            files.writeManifest("id", manifest(revision, marker, video))
            return markerFile to videoFile
        }

        fun manifest(revision: String, marker: ByteArray, video: ByteArray) = ViewerManifest(
            manifestVersion = "1.0",
            uniqueId = "id",
            orderNumber = "42",
            markerImageUrl = "https://example.com/marker.jpg",
            photoUrl = "https://example.com/photo.jpg",
            video = ViewerManifestVideo(
                id = 1,
                title = "Demo",
                videoUrl = "https://example.com/video.mp4",
                videoRevision = revision,
                videoSizeBytes = video.size.toLong(),
                videoChecksum = OfflineFileStore.sha256Bytes(video),
            ),
            expiresAt = "2099-01-01T00:00:00",
            status = "active",
            markerRevision = revision,
            markerSizeBytes = marker.size.toLong(),
            markerChecksum = OfflineFileStore.sha256Bytes(marker),
        )

        fun repository(handler: suspend (File, (Long, Long?) -> Unit, () -> Boolean) -> Boolean) =
            OfflineContentRepositoryImpl(
                files = files,
                downloader = object : FileDownloader {
                    override suspend fun download(
                        initialUrl: String,
                        target: File,
                        expectedSize: Long?,
                        expectedChecksum: String?,
                        part: File,
                        onProgress: (Long, Long?) -> Unit,
                        isCancelled: () -> Boolean,
                        refreshUrl: suspend () -> String?,
                        maxAttempts: Int,
                    ): Boolean = handler(target, onProgress, isCancelled)
                },
                verifier = OfflinePackageVerifier(files),
                previews = previews,
                refreshManifest = { null },
            )

        private fun smallPng(): ByteArray {
            val image = BufferedImage(16, 16, BufferedImage.TYPE_INT_RGB)
            val out = ByteArrayOutputStream()
            ImageIO.write(image, "png", out)
            return out.toByteArray()
        }
    }
}
