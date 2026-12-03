package ru.neuroimagen.arviewer.data.offline

import ru.neuroimagen.arviewer.data.model.ViewerManifest
import java.io.File

/** Single source of truth for whether a persisted offline package is usable. */
class OfflinePackageVerifier(
    private val files: OfflineFileStore,
    private val validity: OfflineValidity = OfflineValidity(),
    private val legacyManifestDirectory: File? = null,
) {
    data class Verified(
        val manifest: ViewerManifest,
        val marker: File,
        val video: File,
        val fallbackUsed: Boolean = false,
    )

    fun readManifest(uniqueId: String): ViewerManifest? {
        files.readManifest(uniqueId)?.let { return it }
        // Cache freshness (24h) is not the playback licence. Promote the 1.1.0
        // manifest only when its own deadline and both original files verify.
        val directory = legacyManifestDirectory ?: return null
        val name = uniqueId.replace(Regex("[^a-zA-Z0-9_-]"), "_").take(64)
        return runCatching {
            val legacy = com.google.gson.Gson().fromJson(File(directory, "$name.json").readText(), ViewerManifest::class.java)
            if (legacy.uniqueId != uniqueId || isRevoked(uniqueId) || isExpiredOrDeactivated(legacy) ||
                !files.hasCompletePackage(uniqueId, legacy)) return null
            val marker = files.markerFile(uniqueId, legacy.markerRevision)
            val video = files.videoFile(uniqueId, legacy.video.videoRevision)
            val durable = legacy.copy(localGeneration = null, markerSizeBytes = marker.length(),
                markerChecksum = OfflineFileStore.sha256(marker), video = legacy.video.copy(
                    videoSizeBytes = video.length(), videoChecksum = OfflineFileStore.sha256(video)))
            durable.takeIf { files.writeManifest(uniqueId, it) }
        }.getOrNull()
    }

    fun revoke(uniqueId: String) {
        files.writeTextAtomic(File(files.packageDir(uniqueId), "revoked"), "true")
    }

    fun allowAfterServerConfirmation(uniqueId: String) {
        File(files.packageDir(uniqueId), "revoked").delete()
    }

    fun isRevoked(uniqueId: String): Boolean = File(files.packageDir(uniqueId), "revoked").exists()

    fun isExpiredOrDeactivated(manifest: ViewerManifest): Boolean = !validity.isUsable(manifest)

    fun verifiedPackage(
        uniqueId: String,
        manifest: ViewerManifest? = readManifest(uniqueId),
    ): Verified? {
        if (isRevoked(uniqueId) || manifest == null || manifest.uniqueId != uniqueId || isExpiredOrDeactivated(manifest)) return null
        val marker = files.markerForManifest(uniqueId, manifest)
        val video = files.videoForManifest(uniqueId, manifest)
        if (!OfflineFileStore.matches(marker, manifest.markerSizeBytes, manifest.markerChecksum)) return null
        if (!OfflineFileStore.matches(video, manifest.video.videoSizeBytes, manifest.video.videoChecksum)) return null
        return Verified(manifest, marker, video)
    }

    fun publishManifest(uniqueId: String, manifest: ViewerManifest): Boolean =
        files.writeManifest(uniqueId, manifest)

    fun deleteObsolete(uniqueId: String, keep: Set<String>) {
        files.packageDir(uniqueId).listFiles()?.forEach { file ->
            if (!file.isDirectory && file.name !in keep && file.name != "revoked" && !file.name.startsWith("preview_")) file.delete()
            val generation = files.readManifest(uniqueId)?.localGeneration
            if (file.isDirectory && file.name.startsWith("generation_") &&
                file != files.mediaDir(uniqueId, generation)) file.deleteRecursively()
        }
        files.clearStaging(uniqueId)
    }
}
