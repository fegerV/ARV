package ru.neuroimagen.arviewer.data.offline

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import ru.neuroimagen.arviewer.data.model.ViewerManifest
import java.io.File

/** Typed outcome of a package preparation attempt. */
sealed interface EnsureResult {
    data class Ready(val pkg: OfflinePackageVerifier.Verified, val fromCache: Boolean = false) : EnsureResult
    data class Failed(
        val stage: DownloadStage,
        val reason: String,
        val cancelled: Boolean = false,
        val offlineAvailable: Boolean = false,
    ) : EnsureResult
}

interface OfflineContentRepository {
    fun progress(uniqueId: String): StateFlow<DownloadProgress>
    suspend fun ensureReady(manifest: ViewerManifest, uniqueId: String, force: Boolean = false): EnsureResult
    suspend fun readyPackage(uniqueId: String): OfflinePackageVerifier.Verified?
    suspend fun readyVideoFile(uniqueId: String, revision: String?): File?
    fun reset(uniqueId: String)
    fun cancel(uniqueId: String)
}

/**
 * Coordinates a complete offline package for one AR object. A previously
 * published package is never deleted until the replacement is verified and
 * its manifest has been durably written.
 */
class OfflineContentRepositoryImpl(
    private val files: OfflineFileStore,
    private val downloader: FileDownloader,
    private val verifier: OfflinePackageVerifier,
    private val previews: MarkerPreviews,
    private val refreshManifest: suspend (String) -> ViewerManifest?,
) : OfflineContentRepository {

    private val locks = java.util.concurrent.ConcurrentHashMap<String, Mutex>()
    private val progress = java.util.concurrent.ConcurrentHashMap<String, MutableStateFlow<DownloadProgress>>()
    private val cancelled = java.util.concurrent.ConcurrentHashMap.newKeySet<String>()

    override fun progress(uniqueId: String): StateFlow<DownloadProgress> =
        progress.getOrPut(uniqueId) { MutableStateFlow(DownloadProgress()) }

    override fun reset(uniqueId: String) {
        cancelled.remove(uniqueId)
        progress.getOrPut(uniqueId) { MutableStateFlow(DownloadProgress()) }.value = DownloadProgress()
    }

    override fun cancel(uniqueId: String) {
        cancelled.add(uniqueId)
        emit(uniqueId, DownloadStatus.CANCELLED, progress(uniqueId).value.stage, error = "cancelled")
    }

    override suspend fun readyPackage(uniqueId: String): OfflinePackageVerifier.Verified? = verifier.verifiedPackage(uniqueId)

    override suspend fun readyVideoFile(uniqueId: String, revision: String?): File? {
        val verified = readyPackage(uniqueId) ?: return null
        return verified.video.takeIf { revision == null || revision == verified.manifest.video.videoRevision }
    }

    override suspend fun ensureReady(
        manifest: ViewerManifest,
        uniqueId: String,
        force: Boolean,
    ): EnsureResult {
        val lock = locks.getOrPut(uniqueId) { Mutex() }
        return lock.withLock {
            reset(uniqueId)
            emit(uniqueId, DownloadStatus.DOWNLOADING, DownloadStage.CHECKING)

            val old = verifier.verifiedPackage(uniqueId)
            if (verifier.isExpiredOrDeactivated(manifest)) {
                emit(uniqueId, DownloadStatus.FAILED, DownloadStage.CHECKING, error = "expired")
                return@withLock EnsureResult.Failed(DownloadStage.CHECKING, "expired")
            }
            val sameMarker = old != null && MediaIdentity.marker(old.manifest, manifest)
            val sameVideo = old != null && MediaIdentity.video(old.manifest, manifest)
            val sameRevision = sameMarker && sameVideo

            if (!force && sameRevision && old!!.manifest.markerRevision == manifest.markerRevision &&
                old.manifest.video.videoRevision == manifest.video.videoRevision) {
                val renewed = manifest.copy(localGeneration = old!!.manifest.localGeneration,
                    markerSizeBytes = old.manifest.markerSizeBytes,
                    markerChecksum = old.manifest.markerChecksum,
                    video = manifest.video.copy(videoSizeBytes = old.manifest.video.videoSizeBytes,
                        videoChecksum = old.manifest.video.videoChecksum))
                if (!verifier.publishManifest(uniqueId, renewed)) {
                    return@withLock failOrFallback(uniqueId, DownloadStage.CHECKING, "manifest", old)
                }
                // Legacy records may have a marker but no thumbnail yet. A
                // thumbnail failure must never invalidate an otherwise ready package.
                ensurePreview(uniqueId, manifest.markerRevision, pruneStale = false)
                emit(uniqueId, DownloadStatus.READY, DownloadStage.READY)
                return@withLock EnsureResult.Ready(old.copy(manifest = renewed), fromCache = true)
            }

            // Both files are immutable until one atomic manifest switch publishes them.
            // Even a replacement with the same server revision cannot overwrite old media.
            var candidate = manifest.copy(localGeneration = java.util.UUID.randomUUID().toString())
            val markerTarget = files.markerForManifest(uniqueId, candidate)
            val videoTarget = files.videoForManifest(uniqueId, candidate)
            try {
            if (!force && sameMarker) old!!.marker.copyTo(markerTarget, overwrite = true)
            if (!force && sameVideo) old!!.video.copyTo(videoTarget, overwrite = true)
            progress.getValue(uniqueId).value = DownloadProgress(
                status = DownloadStatus.DOWNLOADING,
                markerTotal = manifest.markerSizeBytes?.takeIf { it > 0 },
                videoTotal = manifest.video.videoSizeBytes?.takeIf { it > 0 },
            )

            emit(uniqueId, DownloadStatus.DOWNLOADING, DownloadStage.MARKER)
            if (!OfflineFileStore.matches(markerTarget, manifest.markerSizeBytes, manifest.markerChecksum)) {
                val ok = downloader.download(
                    initialUrl = manifest.markerImageUrl,
                    target = markerTarget,
                    expectedSize = manifest.markerSizeBytes,
                    expectedChecksum = manifest.markerChecksum,
                    isCancelled = { uniqueId in cancelled },
                    refreshUrl = { refreshManifest(uniqueId)?.takeIf {
                        !verifier.isExpiredOrDeactivated(it) && MediaIdentity.marker(manifest, it)
                    }?.markerImageUrl },
                    onProgress = { received, total -> updateBytes(uniqueId, DownloadStage.MARKER, received, total) },
                )
                if (!ok) return@withLock failOrFallback(uniqueId, DownloadStage.MARKER, "marker", old)
            }
            updateBytes(uniqueId, DownloadStage.MARKER, markerTarget.length(), markerTarget.length())
            currentCoroutineContext().ensureActive()
            if (uniqueId in cancelled) {
                return@withLock failOrFallback(uniqueId, DownloadStage.MARKER, "cancelled", old)
            }

            emit(uniqueId, DownloadStatus.DOWNLOADING, DownloadStage.VIDEO)
            if (!OfflineFileStore.matches(videoTarget, manifest.video.videoSizeBytes, manifest.video.videoChecksum)) {
                val ok = downloader.download(
                    initialUrl = manifest.video.videoUrl,
                    target = videoTarget,
                    expectedSize = manifest.video.videoSizeBytes,
                    expectedChecksum = manifest.video.videoChecksum,
                    isCancelled = { uniqueId in cancelled },
                    refreshUrl = { refreshManifest(uniqueId)?.takeIf {
                        !verifier.isExpiredOrDeactivated(it) && MediaIdentity.video(manifest, it)
                    }?.video?.videoUrl },
                    onProgress = { received, total -> updateBytes(uniqueId, DownloadStage.VIDEO, received, total) },
                )
                if (!ok) return@withLock failOrFallback(uniqueId, DownloadStage.VIDEO, "video", old)
            }
            updateBytes(uniqueId, DownloadStage.VIDEO, videoTarget.length(), videoTarget.length())
            currentCoroutineContext().ensureActive()
            if (uniqueId in cancelled) {
                return@withLock failOrFallback(uniqueId, DownloadStage.VIDEO, "cancelled", old)
            }

            emit(uniqueId, DownloadStatus.DOWNLOADING, DownloadStage.VERIFYING)
            val marker = markerTarget
            val video = videoTarget
            if (!OfflineFileStore.matches(marker, manifest.markerSizeBytes, manifest.markerChecksum) ||
                !OfflineFileStore.matches(video, manifest.video.videoSizeBytes, manifest.video.videoChecksum)) {
                return@withLock failOrFallback(uniqueId, DownloadStage.VERIFYING, "integrity", old)
            }
            candidate = candidate.copy(
                markerSizeBytes = marker.length(), markerChecksum = OfflineFileStore.sha256(marker),
                video = candidate.video.copy(videoSizeBytes = video.length(), videoChecksum = OfflineFileStore.sha256(video)),
            )
            val verified = verifier.verifiedPackage(uniqueId, candidate)
                ?: return@withLock failOrFallback(uniqueId, DownloadStage.VERIFYING, "integrity", old)
            if (uniqueId in cancelled) {
                return@withLock failOrFallback(uniqueId, DownloadStage.VERIFYING, "cancelled", old)
            }
            currentCoroutineContext().ensureActive()
            if (!verifier.publishManifest(uniqueId, candidate)) {
                return@withLock failOrFallback(uniqueId, DownloadStage.VERIFYING, "manifest", old)
            }
            // Only now, after the new marker is committed and verified, refresh the thumbnail.
            ensurePreview(uniqueId, candidate.markerRevision, pruneStale = true)
            verifier.deleteObsolete(
                uniqueId,
                keep = setOf(files.manifestFile(uniqueId).name),
            )

            emit(uniqueId, DownloadStatus.READY, DownloadStage.READY)
            EnsureResult.Ready(verified, fromCache = false)
            } finally {
                if (files.readManifest(uniqueId)?.localGeneration != candidate.localGeneration) {
                    files.mediaDir(uniqueId, candidate.localGeneration).deleteRecursively()
                }
            }
        }
    }

    /** A gallery thumbnail is an optimization; never fail playback because of it. */
    private suspend fun ensurePreview(uniqueId: String, revision: String?, pruneStale: Boolean) {
        try {
            previews.ensure(uniqueId, revision, pruneStale)
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            // Backfill retries from the gallery when the user opens it.
        }
    }

    private fun failOrFallback(
        uniqueId: String,
        stage: DownloadStage,
        reason: String,
        old: OfflinePackageVerifier.Verified?,
    ): EnsureResult {
        val usableOld = old != null &&
            !verifier.isRevoked(uniqueId) &&
            !verifier.isExpiredOrDeactivated(old.manifest)
        if (uniqueId in cancelled) {
            emit(uniqueId, DownloadStatus.CANCELLED, stage, error = "cancelled")
            return EnsureResult.Failed(stage, "cancelled", cancelled = true, offlineAvailable = usableOld)
        }
        if (usableOld) {
            emit(uniqueId, DownloadStatus.READY, DownloadStage.READY)
            return EnsureResult.Ready(old!!.copy(fallbackUsed = true), fromCache = true)
        }
        emit(uniqueId, DownloadStatus.FAILED, stage, error = reason)
        return EnsureResult.Failed(stage, reason, offlineAvailable = usableOld)
    }

    private fun emit(uniqueId: String, status: DownloadStatus, stage: DownloadStage, error: String? = null) {
        val flow = progress.getOrPut(uniqueId) { MutableStateFlow(DownloadProgress()) }
        flow.value = flow.value.copy(status = status, stage = stage, error = error)
    }

    private fun updateBytes(uniqueId: String, stage: DownloadStage, received: Long, total: Long?) {
        val flow = progress.getOrPut(uniqueId) { MutableStateFlow(DownloadProgress()) }
        val current = flow.value
        flow.value = if (stage == DownloadStage.MARKER) {
            current.copy(status = DownloadStatus.DOWNLOADING, stage = stage, markerReceived = received, markerTotal = current.markerTotal ?: total)
        } else {
            current.copy(status = DownloadStatus.DOWNLOADING, stage = stage, videoReceived = received, videoTotal = current.videoTotal ?: total)
        }
    }
}
