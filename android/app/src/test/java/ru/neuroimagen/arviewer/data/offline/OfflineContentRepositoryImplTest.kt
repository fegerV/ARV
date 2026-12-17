package ru.neuroimagen.arviewer.data.offline

import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import ru.neuroimagen.arviewer.data.model.ViewerManifest
import ru.neuroimagen.arviewer.data.model.ViewerManifestVideo
import java.io.File

@OptIn(ExperimentalCoroutinesApi::class)
class OfflineContentRepositoryImplTest {

    @get:Rule val temporaryFolder = TemporaryFolder()

    @Test
    fun `new video reuses verified marker and metadata changes download nothing`() = runTest {
        val setup = Setup(temporaryFolder.newFolder("selective"))
        setup.publish("old", setup.markerBytes, "old-video".toByteArray())
        val fresh = setup.manifest("new", setup.markerBytes, "new-video".toByteArray())
            .copy(markerRevision = "old")
        var downloads = 0
        val repo = setup.repository { target, _, _ ->
            downloads++
            assertTrue(target.name.startsWith("video_"))
            target.writeBytes("new-video".toByteArray())
            true
        }
        assertTrue(repo.ensureReady(fresh, "id") is EnsureResult.Ready)
        assertEquals(1, downloads)
        assertTrue(repo.ensureReady(fresh.copy(orderNumber = "renamed"), "id") is EnsureResult.Ready)
        assertEquals(1, downloads)
    }

    @Test
    fun `missing revisions are not identity and different video IDs never match`() {
        val setup = Setup(temporaryFolder.newFolder("identity"))
        val original = setup.manifest("old", setup.markerBytes, "video".toByteArray())
        val legacy = original.copy(markerRevision = null, markerChecksum = null,
            video = original.video.copy(videoRevision = null, videoChecksum = null))
        assertFalse(MediaIdentity.marker(legacy, legacy))
        assertFalse(MediaIdentity.video(legacy, legacy))
        assertFalse(MediaIdentity.video(original, original.copy(video = original.video.copy(id = 2))))
        assertTrue(MediaIdentity.marker(original, original.copy(markerRevision = null)))
        assertFalse(MediaIdentity.marker(original, original.copy(markerChecksum = "different")))
    }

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
        val collector = backgroundScope.launch(UnconfinedTestDispatcher(testScheduler)) { repo.progress("id").collect { observed += it } }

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

    @Test
    fun `invalid replacement with identical revisions leaves old files intact`() = runTest {
        val setup = Setup(temporaryFolder.newFolder("same-revision"))
        val oldVideo = "old-video".toByteArray()
        setup.publish("r1", setup.markerBytes, oldVideo)
        val manifest = setup.manifest("r1", setup.markerBytes, "new-video".toByteArray())
        val repo = setup.repository { target, _, _ ->
            target.writeBytes(if (target.name.startsWith("marker_")) setup.markerBytes else byteArrayOf(0))
            true // Repository must verify independently of the downloader.
        }
        val result = repo.ensureReady(manifest, "id", force = true) as EnsureResult.Ready
        assertTrue(result.pkg.fallbackUsed)
        assertEquals(oldVideo.toList(), setup.files.videoFile("id", "r1").readBytes().toList())
        assertEquals(null, setup.files.readManifest("id")?.localGeneration)
    }

    @Test
    fun `same revision replacement switches both files only after verification`() = runTest {
        val setup = Setup(temporaryFolder.newFolder("same-success"))
        val oldVideo = "old-video".toByteArray()
        setup.publish("r1", setup.markerBytes, oldVideo)
        val newVideo = "new-video".toByteArray()
        val manifest = setup.manifest("r1", setup.markerBytes, newVideo)
        val repo = setup.repository { target, _, _ ->
            assertEquals(oldVideo.toList(), setup.files.videoFile("id", "r1").readBytes().toList())
            target.writeBytes(if (target.name.startsWith("marker_")) setup.markerBytes else newVideo)
            true
        }
        assertTrue(repo.ensureReady(manifest, "id", force = true) is EnsureResult.Ready)
        assertNotNull(setup.files.readManifest("id")?.localGeneration)
        assertEquals(newVideo.toList(), setup.files.videoFile("id", "r1").readBytes().toList())
        assertNotNull(OfflinePackageVerifier(setup.files).verifiedPackage("id"))
    }

    @Test
    fun `known combined total is available while downloading marker`() = runTest {
        val setup = Setup(temporaryFolder.newFolder("early-progress"))
        val video = ByteArray(1000) { 1 }
        lateinit var repo: OfflineContentRepositoryImpl
        repo = setup.repository { target, onProgress, _ ->
            val bytes = if (target.name.startsWith("marker_")) setup.markerBytes else video
            onProgress(1, null)
            assertEquals(setup.markerBytes.size.toLong() + video.size, repo.progress("id").value.totalBytes)
            target.writeBytes(bytes)
            true
        }
        repo.ensureReady(setup.manifest("r1", setup.markerBytes, video), "id")
    }

    @Test
    fun `server restriction wins over existing identical revision`() = runTest {
        val setup = Setup(temporaryFolder.newFolder("restricted"))
        setup.publish("r1", setup.markerBytes, byteArrayOf(1))
        val repo = setup.repository { _, _, _ -> error("Must not download") }
        val result = repo.ensureReady(setup.manifest("r1", setup.markerBytes, byteArrayOf(1)).copy(status = "inactive"), "id")
        assertTrue(result is EnsureResult.Failed)
        assertFalse((result as EnsureResult.Failed).offlineAvailable)
    }

    @Test
    fun `legacy cache past freshness TTL becomes durable only with a valid package`() {
        val setup = Setup(temporaryFolder.newFolder("legacy-cache"))
        val manifest = setup.manifest("old", setup.markerBytes, byteArrayOf(1, 2, 3))
        setup.publish("old", setup.markerBytes, byteArrayOf(1, 2, 3))
        setup.files.manifestFile("id").delete()
        val cache = temporaryFolder.newFolder("manifest_cache")
        File(cache, "id.json").apply {
            writeText(com.google.gson.Gson().toJson(manifest))
            setLastModified(1000L)
        }
        val verifier = OfflinePackageVerifier(setup.files, legacyManifestDirectory = cache)
        assertNotNull(verifier.verifiedPackage("id"))
        assertNotNull(setup.files.readManifest("id"))
        File(cache, "id.json").delete()
        assertNotNull(OfflinePackageVerifier(setup.files).verifiedPackage("id"))
    }

    @Test
    fun `legacy migration does not revive an expired package`() {
        val setup = Setup(temporaryFolder.newFolder("legacy-expired"))
        setup.publish("old", setup.markerBytes, byteArrayOf(1))
        setup.files.manifestFile("id").delete()
        val cache = temporaryFolder.newFolder("expired_cache")
        File(cache, "id.json").writeText(com.google.gson.Gson().toJson(
            setup.manifest("old", setup.markerBytes, byteArrayOf(1)).copy(expiresAt = "2000-01-01T00:00:00Z")))
        assertEquals(null, OfflinePackageVerifier(setup.files, legacyManifestDirectory = cache).verifiedPackage("id"))
        assertFalse(setup.files.manifestFile("id").exists())
    }

    @Test
    fun `insufficient space fails before writing and keeps the old package`() = runTest {
        val setup = Setup(temporaryFolder.newFolder("no-space"))
        setup.publish("old", setup.markerBytes, "old-video".toByteArray())
        var downloads = 0
        val repo = setup.repository(availableBytes = 1024L) { _, _, _ ->
            downloads++
            true
        }
        val result = repo.ensureReady(
            setup.manifest("new", setup.markerBytes, "much-longer-new-video".toByteArray()),
            "id",
        )
        assertTrue(result is EnsureResult.Failed)
        result as EnsureResult.Failed
        assertEquals(REASON_NO_SPACE, result.reason)
        assertTrue("the previous package stays playable", result.offlineAvailable)
        assertTrue((result.requiredBytes ?: 0L) > 1024L)
        assertEquals(1024L, result.availableBytes)
        assertEquals("nothing may be downloaded without room", 0, downloads)
        assertNotNull(setup.verifier.verifiedPackage("id"))
    }

    @Test
    fun `a generation still playing survives cleanup until the lease closes`() = runTest {
        val setup = Setup(temporaryFolder.newFolder("lease"))
        setup.publish("old", setup.markerBytes, "old-video".toByteArray())
        val legacyMarker = setup.files.markerFile("id", "old")
        assertTrue(legacyMarker.isFile)

        val lease = setup.leases.acquire("id", setup.files.readManifest("id")?.localGeneration)
        val repo = setup.repository { target, _, _ ->
            target.writeBytes(if (target.name.startsWith("marker_")) setup.markerBytes else "new-video".toByteArray())
            true
        }
        val updated = setup.manifest("new", setup.markerBytes, "new-video".toByteArray())
        assertTrue(repo.ensureReady(updated, "id") is EnsureResult.Ready)
        assertTrue("playing media must not be deleted", legacyMarker.isFile)

        lease.close()
        setup.verifier.deleteObsolete("id", keep = setOf(setup.files.manifestFile("id").name))
        assertFalse("released media is collected on the next pass", legacyMarker.isFile)
    }

    @Test
    fun `cleanup keeps a legacy package that has no generation yet`() {
        val setup = Setup(temporaryFolder.newFolder("legacy-keep"))
        setup.publish("old", setup.markerBytes, "old-video".toByteArray())
        val marker = setup.files.markerFile("id", "old")
        assertTrue(marker.isFile)
        setup.verifier.deleteObsolete("id", keep = setOf(setup.files.manifestFile("id").name))
        assertTrue("legacy media must not be swept before a replacement exists", marker.isFile)
        assertNotNull(setup.verifier.verifiedPackage("id"))
    }

    @Test
    fun `cleanup keeps the last good manifest backup`() {
        val setup = Setup(temporaryFolder.newFolder("manifest-backup"))
        setup.publish("old", setup.markerBytes, "old-video".toByteArray())
        val backup = File(setup.files.packageDir("id"), "manifest.json.old").apply {
            writeText(setup.files.manifestFile("id").readText())
        }
        setup.verifier.deleteObsolete("id", keep = setOf(setup.files.manifestFile("id").name))
        assertTrue("an interrupted atomic write must stay recoverable", backup.isFile)
    }

    @Test
    fun `110 flat package is promoted from legacy cache and reused without downloads`() = runTest {
        val setup = Setup(temporaryFolder.newFolder("upgrade-110"))
        val marker = setup.markerBytes
        val video = "legacy-110-video".toByteArray()
        val manifest = setup.manifest("r1", marker, video)
        // 1.1.0 layout: no manifest.json, flat revision-keyed files in the package dir.
        val flatMarker = setup.files.markerFile("id", "r1").apply { writeBytes(marker) }
        val flatVideo = setup.files.videoFile("id", "r1").apply { writeBytes(video) }
        val preview = setup.files.previewFile("id", "r1").apply { writeBytes(byteArrayOf(1, 2, 3)) }
        assertFalse(setup.files.manifestFile("id").exists())

        val cache = temporaryFolder.newFolder("legacy-110-cache")
        val cacheFile = File(cache, "id.json")
        cacheFile.writeText(com.google.gson.Gson().toJson(manifest))
        // 1.1.0 kept the only manifest in cacheDir, possibly older than the 24h TTL.
        cacheFile.setLastModified(1000L)
        val verifier = OfflinePackageVerifier(setup.files, legacyManifestDirectory = cache)

        var downloads = 0
        val repo = OfflineContentRepositoryImpl(
            files = setup.files,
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
                ): Boolean {
                    downloads++
                    return false
                }
            },
            verifier = verifier,
            previews = setup.previews,
            refreshManifest = { null },
        )

        val result = repo.ensureReady(manifest, "id")
        assertTrue(result is EnsureResult.Ready)
        assertTrue((result as EnsureResult.Ready).fromCache)
        assertEquals("upgrade must not re-download verified media", 0, downloads)
        assertNotNull("promotion writes a durable manifest", setup.files.readManifest("id"))
        assertEquals(null, setup.files.readManifest("id")?.localGeneration)
        assertEquals(marker.toList(), flatMarker.readBytes().toList())
        assertEquals(video.toList(), flatVideo.readBytes().toList())
        assertTrue("existing 1.1.0 preview is kept", preview.isFile)

        // The legacy cache is disposable once the durable manifest exists.
        cacheFile.delete()
        val durableOnly = OfflinePackageVerifier(setup.files)
        assertNotNull(durableOnly.verifiedPackage("id"))
        val again = OfflineContentRepositoryImpl(
            files = setup.files,
            downloader = object : FileDownloader {
                override suspend fun download(
                    initialUrl: String, target: File, expectedSize: Long?, expectedChecksum: String?,
                    part: File, onProgress: (Long, Long?) -> Unit, isCancelled: () -> Boolean,
                    refreshUrl: suspend () -> String?, maxAttempts: Int,
                ): Boolean = error("Must not download after promotion")
            },
            verifier = durableOnly,
            previews = setup.previews,
            refreshManifest = { null },
        )
        assertTrue(again.ensureReady(manifest, "id") is EnsureResult.Ready)
    }

    @Test
    fun `106 cache without durable files is ignored and a fresh package is downloaded`() = runTest {
        val root = temporaryFolder.newFolder("upgrade-106")
        val files = OfflineFileStore(root)
        val cache = temporaryFolder.newFolder("legacy-106-cache")
        // Exact 1.0.6 manifest JSON: no revisions, sizes or checksums.
        File(cache, "id.json").writeText(
            """{"manifest_version":"1.0","unique_id":"id","order_number":"42",
               "marker_image_url":"https://example.com/marker.jpg",
               "photo_url":"https://example.com/photo.jpg",
               "video":{"id":1,"title":"Demo","video_url":"https://example.com/video.mp4"},
               "expires_at":"2099-01-01T00:00:00","status":"active"}""".trimIndent(),
        )
        val verifier = OfflinePackageVerifier(files, legacyManifestDirectory = cache)
        assertTrue("1.0.6 had no persistent package to promote", verifier.verifiedPackage("id") == null)
        assertFalse("promotion must not write a manifest without verified files", files.manifestFile("id").exists())

        val setup = Setup(root)
        val marker = setup.markerBytes
        val video = "new-video".toByteArray()
        val manifest = setup.manifest("r1", marker, video)
        var downloads = 0
        val repo = OfflineContentRepositoryImpl(
            files = files,
            downloader = object : FileDownloader {
                override suspend fun download(
                    initialUrl: String, target: File, expectedSize: Long?, expectedChecksum: String?,
                    part: File, onProgress: (Long, Long?) -> Unit, isCancelled: () -> Boolean,
                    refreshUrl: suspend () -> String?, maxAttempts: Int,
                ): Boolean {
                    downloads++
                    target.writeBytes(if (target.name.startsWith("marker_")) marker else video)
                    return true
                }
            },
            verifier = verifier,
            previews = setup.previews,
            refreshManifest = { null },
        )

        val result = repo.ensureReady(manifest, "id")
        assertTrue(result is EnsureResult.Ready)
        assertEquals(2, downloads)
        assertNotNull(verifier.verifiedPackage("id"))
        assertTrue("1.0.6 cache is left untouched for rollback", File(cache, "id.json").isFile)
    }

    private class Setup(root: File) {
        val files = OfflineFileStore(root)
        val leases = PlaybackLeases()
        val verifier = OfflinePackageVerifier(files, leases = leases)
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

        fun repository(
            availableBytes: Long = Long.MAX_VALUE,
            handler: suspend (File, (Long, Long?) -> Unit, () -> Boolean) -> Boolean,
        ) =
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
                verifier = verifier,
                previews = previews,
                refreshManifest = { null },
                space = StorageSpace { availableBytes },
            )

        private fun smallPng(): ByteArray = java.util.Base64.getDecoder().decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aWQAAAABJRU5ErkJggg==",
        )
    }
}
