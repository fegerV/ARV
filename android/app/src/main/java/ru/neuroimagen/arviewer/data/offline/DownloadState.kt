package ru.neuroimagen.arviewer.data.offline

/**
 * State of a locally stored AR package. Persisted as JSON, so keep it stable.
 */
enum class DownloadStatus {
    QUEUED,
    DOWNLOADING,
    READY,
    FAILED,
    EXPIRED,
}

data class DownloadProgress(
    val status: DownloadStatus = DownloadStatus.QUEUED,
    val bytesReceived: Long = 0L,
    val totalBytes: Long? = null,
    val stage: DownloadStage = DownloadStage.CHECKING,
    val error: String? = null,
) {
    val percent: Int?
        get() = totalBytes?.takeIf { it > 0 }?.let { ((bytesReceived * 100) / it).toInt() }
}

enum class DownloadStage {
    CHECKING,
    MANIFEST,
    MARKER,
    VIDEO,
    VERIFYING,
    READY,
}

/**
 * A code saved by the user. No technical URL is stored in the user-visible name.
 */
data class SavedCode(
    val uniqueId: String,
    var displayName: String,
    val orderNumber: String? = null,
    val publicLink: String,
    val addedAtMillis: Long,
    var lastOpenedAtMillis: Long = 0L,
    var lastUpdatedAtMillis: Long = 0L,
    var isFavorite: Boolean = false,
    var status: DownloadStatus = DownloadStatus.QUEUED,
)

/**
 * Identity of a media component. Revisions, not URLs, are used as cache keys:
 * video_id stays the same when a video file is replaced on the server.
 */
data class MediaVersion(
    val revision: String?,
    val sizeBytes: Long? = null,
    val checksum: String? = null,
)
