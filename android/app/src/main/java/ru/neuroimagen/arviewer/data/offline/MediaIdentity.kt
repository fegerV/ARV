package ru.neuroimagen.arviewer.data.offline

import ru.neuroimagen.arviewer.data.model.ViewerManifest

/** Missing revisions and matching URLs/sizes alone cannot establish byte identity. */
internal object MediaIdentity {
    private fun same(a: String?, b: String?, ah: String?, bh: String?, az: Long?, bz: Long?): Boolean {
        if (az != null && bz != null && az != bz) return false
        if (!ah.isNullOrBlank() && !bh.isNullOrBlank()) return ah.equals(bh, ignoreCase = true)
        return !a.isNullOrBlank() && a == b
    }

    fun marker(a: ViewerManifest, b: ViewerManifest): Boolean = a.uniqueId == b.uniqueId &&
        same(a.markerRevision, b.markerRevision, a.markerChecksum, b.markerChecksum, a.markerSizeBytes, b.markerSizeBytes)

    fun video(a: ViewerManifest, b: ViewerManifest): Boolean = a.uniqueId == b.uniqueId && a.video.id == b.video.id &&
        same(a.video.videoRevision, b.video.videoRevision, a.video.videoChecksum, b.video.videoChecksum,
            a.video.videoSizeBytes, b.video.videoSizeBytes)
}
