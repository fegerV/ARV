package ru.neuroimagen.arviewer.data.offline

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import ru.neuroimagen.arviewer.data.model.ViewerManifest
import java.io.File

/**
 * Coordinates a complete offline package for one AR object.
 *
 * One mutex per UUID prevents parallel downloads of the same object. Progress
 * is exposed as StateFlow so the UI can show real bytes/percentages.
 */
interface OfflineContentRepository {
    fun progress(uniqueId: String): StateFlow<DownloadProgress>
    suspend fun ensureReady(manifest: ViewerManifest, uniqueId: String, force: Boolean = false): Boolean
    suspend fun readyVideoFile(uniqueId: String, revision: String?): File?
    fun cancel(uniqueId: String)
}

class OfflineContentRepositoryImpl(
    private val files: OfflineFileStore,
    private val downloader: FullFileDownloader,
    private val refreshManifest: suspend (String) -> ViewerManifest?,
) : OfflineContentRepository {

    private val locks = mutableMapOf<String, Mutex>()
    private val progress = mutableMapOf<String, MutableStateFlow<DownloadProgress>>()
    private val cancelled = mutableSetOf<String>()

    override fun progress(uniqueId: String): StateFlow<DownloadProgress> =
        progress.getOrPut(uniqueId) { MutableStateFlow(DownloadProgress()) }

    override fun cancel(uniqueId: String) {
        cancelled.add(uniqueId)
        emit(uniqueId, DownloadStatus.FAILED, DownloadStage.CHECKING, error = "cancelled")
    }

    override suspend fun readyVideoFile(uniqueId: String, revision: String?): File? {
        val file = files.videoFile(uniqueId, revision)
        return file.takeIf { it.exists() }
    }

    override suspend fun ensureReady(
        manifest: ViewerManifest,
        uniqueId: String,
        force: Boolean,
    ): Boolean {
        val lock = locks.getOrPut(uniqueId) { Mutex() }
        return lock.withLock {
            cancelled.remove(uniqueId)
            val markerRevision = manifest.markerRevision
            val videoRevision = manifest.video.videoRevision
            val marker = files.markerFile(uniqueId, markerRevision)
            val video = files.videoFile(uniqueId, videoRevision)

            if (force) {
                files.discard(marker)
                files.discard(video)
                marker.delete()
                video.delete()
            }

            if (marker.exists() && video.exists()) {
                emit(uniqueId, DownloadStatus.READY, DownloadStage.READY)
                return@withLock true
            }

            emit(uniqueId, DownloadStatus.DOWNLOADING, DownloadStage.MARKER)
            if (!marker.exists()) {
                val ok = downloader.download(
                    initialUrl = manifest.markerImageUrl,
                    target = marker,
                    expectedSize = manifest.markerSizeBytes,
                    expectedChecksum = manifest.markerChecksum,
                    isCancelled = { uniqueId in cancelled },
                    refreshUrl = { refreshManifest(uniqueId)?.markerImageUrl },
                    onProgress = { received, total -> updateBytes(uniqueId, received, total) },
                )
                if (!ok) {
                    emit(uniqueId, DownloadStatus.FAILED, DownloadStage.MARKER, error = "marker")
                    return@withLock false
                }
            }

            emit(uniqueId, DownloadStatus.DOWNLOADING, DownloadStage.VIDEO)
            if (!video.exists()) {
                val ok = downloader.download(
                    initialUrl = manifest.video.videoUrl,
                    target = video,
                    expectedSize = manifest.video.videoSizeBytes,
                    expectedChecksum = manifest.video.videoChecksum,
                    isCancelled = { uniqueId in cancelled },
                    refreshUrl = { refreshManifest(uniqueId)?.video?.videoUrl },
                    onProgress = { received, total -> updateBytes(uniqueId, received, total) },
                )
                if (!ok) {
                    emit(uniqueId, DownloadStatus.FAILED, DownloadStage.VIDEO, error = "video")
                    return@withLock false
                }
            }

            emit(uniqueId, DownloadStatus.READY, DownloadStage.READY)
            true
        }
    }

    private fun emit(
        uniqueId: String,
        status: DownloadStatus,
        stage: DownloadStage,
        error: String? = null,
    ) {
        val flow = progress.getOrPut(uniqueId) { MutableStateFlow(DownloadProgress()) }
        flow.value = DownloadProgress(status = status, stage = stage, error = error)
    }

    private fun updateBytes(uniqueId: String, received: Long, total: Long?) {
        val flow = progress.getOrPut(uniqueId) { MutableStateFlow(DownloadProgress()) }
        val current = flow.value
        flow.value = current.copy(bytesReceived = received, totalBytes = total)
    }
}
