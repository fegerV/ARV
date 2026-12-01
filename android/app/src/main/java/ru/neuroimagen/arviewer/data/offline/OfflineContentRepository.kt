package ru.neuroimagen.arviewer.data.offline

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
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

    private val locks = mutableMapOf<String, Mutex>()
    private val progress = mutableMapOf<String, MutableStateFlow<DownloadProgress>>()
    private val cancelled = mutableSetOf<String>()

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
        val effective = revision ?: verifier.readManifest(uniqueId)?.video?.videoRevision
        val file = files.videoFile(uniqueId, effective)
        val manifest = verifier.readManifest(uniqueId)
        val valid = if (manifest?.video?.videoRevision == effective) {
            files.matches(file, manifest.video.videoSizeBytes, manifest.video.videoChecksum)
        } else {
            file.exists()
        }
        return file.takeIf { valid }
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
            val sameRevision = old != null &&
                old.manifest.markerRevision == manifest.markerRevision &&
                old.manifest.video.videoRevision == manifest.video.videoRevision

            if (!force && sameRevision && files.hasCompletePackage(uniqueId, manifest)) {
                // Legacy records may have a marker but no thumbnail yet.
                previews.ensure(uniqueId, manifest.markerRevision, pruneStale = false)
                emit(uniqueId, DownloadStatus.READY, DownloadStage.READY)
                return@withLock EnsureResult.Ready(old, fromCache = true)
            }

            if (verifier.isExpiredOrDeactivated(manifest)) {
                emit(uniqueId, DownloadStatus.FAILED, DownloadStage.CHECKING, error = "expired")
                return@withLock EnsureResult.Failed(DownloadStage.CHECKING, "expired", offlineAvailable = old != null)
            }

            // New revisions are written to staging next to the published files.
            val markerTarget = if (force) files.stagingMarkerFile(uniqueId, manifest.markerRevision)
            else files.markerFile(uniqueId, manifest.markerRevision)
            val videoTarget = if (force) files.stagingVideoFile(uniqueId, manifest.video.videoRevision)
            else files.videoFile(uniqueId, manifest.video.videoRevision)

            emit(uniqueId, DownloadStatus.DOWNLOADING, DownloadStage.MARKER)
            if (!files.matches(markerTarget, manifest.markerSizeBytes, manifest.markerChecksum)) {
                val ok = downloader.download(
                    initialUrl = manifest.markerImageUrl,
                    target = markerTarget,
                    expectedSize = manifest.markerSizeBytes,
                    expectedChecksum = manifest.markerChecksum,
                    isCancelled = { uniqueId in cancelled },
                    refreshUrl = { refreshManifest(uniqueId)?.markerImageUrl },
                    onProgress = { received, total -> updateBytes(uniqueId, DownloadStage.MARKER, received, total) },
                )
                if (!ok) return@withLock failOrFallback(uniqueId, DownloadStage.MARKER, "marker", old)
            }
            if (uniqueId in cancelled) {
                return@withLock failOrFallback(uniqueId, DownloadStage.MARKER, "cancelled", old)
            }

            emit(uniqueId, DownloadStatus.DOWNLOADING, DownloadStage.VIDEO)
            if (!files.matches(videoTarget, manifest.video.videoSizeBytes, manifest.video.videoChecksum)) {
                val ok = downloader.download(
                    initialUrl = manifest.video.videoUrl,
                    target = videoTarget,
                    expectedSize = manifest.video.videoSizeBytes,
                    expectedChecksum = manifest.video.videoChecksum,
                    isCancelled = { uniqueId in cancelled },
                    refreshUrl = { refreshManifest(uniqueId)?.video?.videoUrl },
                    onProgress = { received, total -> updateBytes(uniqueId, DownloadStage.VIDEO, received, total) },
                )
                if (!ok) return@withLock failOrFallback(uniqueId, DownloadStage.VIDEO, "video", old)
            }
            if (uniqueId in cancelled) {
                return@withLock failOrFallback(uniqueId, DownloadStage.VIDEO, "cancelled", old)
            }

            emit(uniqueId, DownloadStatus.DOWNLOADING, DownloadStage.VERIFYING)
            val marker = files.markerFile(uniqueId, manifest.markerRevision)
            val video = files.videoFile(uniqueId, manifest.video.videoRevision)
            if (force) {
                if (!files.commit(markerTarget, marker) || !files.commit(videoTarget, video)) {
                    return@withLock failOrFallback(uniqueId, DownloadStage.VERIFYING, "publish", old)
                }
            }
            val verified = verifier.verifiedPackage(uniqueId, manifest)
                ?: return@withLock failOrFallback(uniqueId, DownloadStage.VERIFYING, "integrity", old)
            if (uniqueId in cancelled) {
                return@withLock failOrFallback(uniqueId, DownloadStage.VERIFYING, "cancelled", old)
            }
            if (!verifier.publishManifest(uniqueId, manifest)) {
                return@withLock failOrFallback(uniqueId, DownloadStage.VERIFYING, "manifest", old)
            }
            // Only now, after the new marker is committed and verified, refresh the thumbnail.
            previews.ensure(uniqueId, manifest.markerRevision, pruneStale = true)
            verifier.deleteObsolete(
                uniqueId,
                keep = setOf(marker.name, video.name, files.manifestFile(uniqueId).name),
            )

            emit(uniqueId, DownloadStatus.READY, DownloadStage.READY)
            EnsureResult.Ready(verified, fromCache = false)
        }
    }

    private fun failOrFallback(
        uniqueId: String,
        stage: DownloadStage,
        reason: String,
        old: OfflinePackageVerifier.Verified?,
    ): EnsureResult {
        if (uniqueId in cancelled) {
            emit(uniqueId, DownloadStatus.CANCELLED, stage, error = "cancelled")
            return EnsureResult.Failed(stage, "cancelled", cancelled = true, offlineAvailable = old != null)
        }
        if (old != null && !verifier.isExpiredOrDeactivated(old.manifest)) {
            emit(uniqueId, DownloadStatus.READY, DownloadStage.READY)
            return EnsureResult.Ready(old.copy(fallbackUsed = true), fromCache = true)
        }
        emit(uniqueId, DownloadStatus.FAILED, stage, error = reason)
        return EnsureResult.Failed(stage, reason, offlineAvailable = old != null)
    }

    private fun emit(uniqueId: String, status: DownloadStatus, stage: DownloadStage, error: String? = null) {
        val flow = progress.getOrPut(uniqueId) { MutableStateFlow(DownloadProgress()) }
        flow.value = flow.value.copy(status = status, stage = stage, error = error)
    }

    private fun updateBytes(uniqueId: String, stage: DownloadStage, received: Long, total: Long?) {
        val flow = progress.getOrPut(uniqueId) { MutableStateFlow(DownloadProgress()) }
        val current = flow.value
        flow.value = if (stage == DownloadStage.MARKER) {
            current.copy(status = DownloadStatus.DOWNLOADING, stage = stage, markerReceived = received, markerTotal = total)
        } else {
            current.copy(status = DownloadStatus.DOWNLOADING, stage = stage, videoReceived = received, videoTotal = total)
        }
    }
}
