package ru.neuroimagen.arviewer.data.offline

import ru.neuroimagen.arviewer.data.model.ViewerManifest
import java.io.File

/** Single source of truth for whether a persisted offline package is usable. */
class OfflinePackageVerifier(
    private val files: OfflineFileStore,
    private val validity: OfflineValidity = OfflineValidity(),
) {
    data class Verified(
        val manifest: ViewerManifest,
        val marker: File,
        val video: File,
        val fallbackUsed: Boolean = false,
    )

    fun readManifest(uniqueId: String): ViewerManifest? = files.readManifest(uniqueId)

    fun isExpiredOrDeactivated(manifest: ViewerManifest): Boolean = !validity.isUsable(manifest)

    fun verifiedPackage(
        uniqueId: String,
        manifest: ViewerManifest? = readManifest(uniqueId),
    ): Verified? {
        if (manifest == null || isExpiredOrDeactivated(manifest)) return null
        val marker = files.markerFile(uniqueId, manifest.markerRevision)
        val video = files.videoFile(uniqueId, manifest.video.videoRevision)
        if (!files.matches(marker, manifest.markerSizeBytes, manifest.markerChecksum)) return null
        if (!files.matches(video, manifest.video.videoSizeBytes, manifest.video.videoChecksum)) return null
        return Verified(manifest, marker, video)
    }

    fun publishManifest(uniqueId: String, manifest: ViewerManifest): Boolean =
        files.writeManifest(uniqueId, manifest)

    fun deleteObsolete(uniqueId: String, keep: Set<String>) {
        files.packageDir(uniqueId).listFiles()?.forEach { file ->
            if (!file.isDirectory && file.name !in keep && !file.name.startsWith("preview_")) file.delete()
        }
        files.clearStaging(uniqueId)
    }
}
