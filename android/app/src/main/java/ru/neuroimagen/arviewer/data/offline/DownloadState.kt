package ru.neuroimagen.arviewer.data.offline

import com.google.gson.annotations.SerializedName

/**
 * State of a locally stored AR package. Persisted as JSON, so keep it stable.
 */
enum class DownloadStatus {
    QUEUED,
    DOWNLOADING,
    READY,
    FAILED,
    EXPIRED,
    CANCELLED,
}

data class DownloadProgress(
    val status: DownloadStatus = DownloadStatus.QUEUED,
    val stage: DownloadStage = DownloadStage.CHECKING,
    val markerReceived: Long = 0L,
    val markerTotal: Long? = null,
    val videoReceived: Long = 0L,
    val videoTotal: Long? = null,
    val error: String? = null,
) {
    /** Combined across both files — never resets to zero when video starts. */
    val bytesReceived: Long get() = markerReceived + videoReceived
    val totalBytes: Long? get() =
        if (markerTotal != null && videoTotal != null) markerTotal!! + videoTotal!! else null
    val percent: Int?
        get() = totalBytes?.takeIf { it > 0 }
            ?.let { ((bytesReceived * 100) / it).toInt().coerceIn(0, 100) }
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
    @SerializedName(value = "uniqueId", alternate = ["a"]) val uniqueId: String,
    @SerializedName(value = "displayName", alternate = ["b"]) var displayName: String,
    @SerializedName(value = "orderNumber", alternate = ["c"]) val orderNumber: String? = null,
    @SerializedName(value = "publicLink", alternate = ["d"]) val publicLink: String,
    @SerializedName(value = "addedAtMillis", alternate = ["e"]) val addedAtMillis: Long,
    @SerializedName(value = "lastOpenedAtMillis", alternate = ["f"]) var lastOpenedAtMillis: Long = 0L,
    @SerializedName(value = "lastUpdatedAtMillis", alternate = ["g"]) var lastUpdatedAtMillis: Long = 0L,
    @SerializedName(value = "isFavorite", alternate = ["h"]) var isFavorite: Boolean = false,
    @SerializedName(value = "status", alternate = ["i"]) var status: DownloadStatus = DownloadStatus.QUEUED,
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
