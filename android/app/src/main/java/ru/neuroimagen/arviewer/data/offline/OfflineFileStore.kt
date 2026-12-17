package ru.neuroimagen.arviewer.data.offline

import com.google.gson.Gson
import ru.neuroimagen.arviewer.data.model.ViewerManifest
import java.io.File
import java.io.IOException
import java.security.MessageDigest

/**
 * App-specific persistent layout for offline AR packages.
 *
 * `filesDir` is used (never `cacheDir` as the only location). Physical media is
 * kept on disk, metadata in a small JSON index managed by [SavedCodeStore].
 */
class OfflineFileStore(private val root: File, private val gson: Gson = Gson()) {

    init {
        root.mkdirs()
    }

    /** Volume that holds every package; used for the free-space preflight. */
    val directory: File get() = root

    fun packageDir(uniqueId: String): File = File(root, keyFor(uniqueId)).apply { mkdirs() }

    fun markerFile(uniqueId: String, revision: String?): File =
        File(mediaDir(uniqueId, readManifest(uniqueId)?.takeIf { it.markerRevision == revision }?.localGeneration), "marker_${safeRevision(revision)}.bin")

    fun previewFile(uniqueId: String, revision: String?): File =
        File(packageDir(uniqueId), "preview_${safeRevision(revision)}.webp")

    fun videoFile(uniqueId: String, revision: String?): File =
        File(mediaDir(uniqueId, readManifest(uniqueId)?.takeIf { it.video.videoRevision == revision }?.localGeneration), "video_${safeRevision(revision)}.mp4")

    fun mediaDir(uniqueId: String, generation: String?): File =
        if (generation == null) packageDir(uniqueId)
        else File(packageDir(uniqueId), "generation_${safeRevision(generation)}").apply { mkdirs() }

    fun markerForManifest(uniqueId: String, manifest: ViewerManifest): File =
        File(mediaDir(uniqueId, manifest.localGeneration), "marker_${safeRevision(manifest.markerRevision)}.bin")

    fun videoForManifest(uniqueId: String, manifest: ViewerManifest): File =
        File(mediaDir(uniqueId, manifest.localGeneration), "video_${safeRevision(manifest.video.videoRevision)}.mp4")

    fun partFile(target: File): File = File(target.parentFile, "${target.name}.part")

    fun manifestFile(uniqueId: String): File = File(packageDir(uniqueId), "manifest.json")

    fun indexFile(): File = File(root, "saved_codes.json")

    fun stagingDir(uniqueId: String): File = File(packageDir(uniqueId), "staging").apply { mkdirs() }

    fun stagingMarkerFile(uniqueId: String, revision: String?): File =
        File(stagingDir(uniqueId), "marker_${safeRevision(revision)}.bin")

    fun stagingVideoFile(uniqueId: String, revision: String?): File =
        File(stagingDir(uniqueId), "video_${safeRevision(revision)}.mp4")

    fun clearStaging(uniqueId: String) {
        stagingDir(uniqueId).deleteRecursively()
    }

    fun writeTextAtomic(target: File, text: String): Boolean {
        val part = partFile(target)
        return try {
            java.io.FileOutputStream(part).use { output ->
                output.write(text.toByteArray(Charsets.UTF_8))
                output.fd.sync()
            }
            commit(part, target)
        } catch (_: IOException) {
            part.delete()
            false
        }
    }

    fun readManifest(uniqueId: String): ViewerManifest? = try {
        val file = manifestFile(uniqueId)
        val backup = File(file.parentFile, "${file.name}.old")
        val source = file.takeIf { it.isFile } ?: backup.takeIf { it.isFile }
        source?.let { gson.fromJson(it.readText(), ViewerManifest::class.java) }
    } catch (_: Exception) {
        null
    }

    fun writeManifest(uniqueId: String, manifest: ViewerManifest): Boolean =
        writeTextAtomic(manifestFile(uniqueId), gson.toJson(manifest))

    fun hasCompletePackage(uniqueId: String, manifest: ViewerManifest): Boolean =
        matches(markerFile(uniqueId, manifest.markerRevision), manifest.markerSizeBytes, manifest.markerChecksum) &&
            matches(videoFile(uniqueId, manifest.video.videoRevision), manifest.video.videoSizeBytes, manifest.video.videoChecksum)

    /** Removes superseded media but always preserves preview files for the gallery. */
    fun deleteHeavyMedia(uniqueId: String, leases: PlaybackLeases? = null) {
        packageDir(uniqueId).listFiles()?.forEach { file ->
            // Never delete what a live playback session is reading.
            if (leases != null && isPlaying(uniqueId, file, leases)) return@forEach
            if (file.isDirectory) {
                file.deleteRecursively()
            } else if (!file.name.startsWith("preview_") && file.name != "manifest.json" && file.name != "revoked") {
                file.delete()
            }
        }
    }

    /**
     * True when [file] belongs to a generation that a playback session still
     * reads. Files directly in the package directory are the legacy layout,
     * which is addressed as the `null` generation.
     */
    fun isPlaying(uniqueId: String, file: File, leases: PlaybackLeases): Boolean {
        if (!file.isDirectory) return leases.isLeased(uniqueId, null)
        val leased = leases.leasedGenerations(uniqueId)
        if (leased.isEmpty()) return false
        val name = file.name.removePrefix("generation_")
        return leased.any { it != null && safeRevision(it) == name }
    }

    /**
     * Completes a download atomically: rename only after full verification.
     * `File.renameTo` is available on API 24; Java NIO Files.move is not.
     * Deleting the target is a last-resort fallback only — a failed rename
     * would otherwise destroy the previously published file.
     */
    fun commit(part: File, target: File): Boolean {
        if (!part.exists()) return false
        if (part.renameTo(target)) return true
        // Some filesystems refuse rename over an existing file. Preserve the
        // old file until the replacement is in place, then swap via a backup.
        val backup = File(target.parentFile, "${target.name}.old")
        if (target.exists()) {
            if (backup.exists() && !backup.delete()) return false
            if (!target.renameTo(backup)) return false
        }
        if (!part.renameTo(target)) {
            if (backup.exists()) backup.renameTo(target)
            return false
        }
        if (backup.exists()) backup.delete()
        return true
    }

    fun discard(target: File) {
        partFile(target).delete()
    }

    fun deletePackage(uniqueId: String) {
        packageDir(uniqueId).deleteRecursively()
    }

    fun totalBytes(): Long = root.walkTopDown().filter { it.isFile }.sumOf { it.length() }

    companion object {
        /** UUID path segment hashed so arbitrary input can never escape root. */
        fun keyFor(uniqueId: String): String {
            val digest = MessageDigest.getInstance("SHA-256").digest(uniqueId.toByteArray())
            return digest.joinToString("") { "%02x".format(it) }.take(32)
        }

        fun safeRevision(revision: String?): String {
            if (revision.isNullOrBlank()) return "legacy"
            val digest = MessageDigest.getInstance("SHA-256").digest(revision.toByteArray())
            return digest.joinToString("") { "%02x".format(it) }.take(16)
        }

        fun sha256Bytes(bytes: ByteArray): String =
            MessageDigest.getInstance("SHA-256").digest(bytes)
                .joinToString("") { "%02x".format(it) }

        fun sha256(file: File): String =
            MessageDigest.getInstance("SHA-256").let { md ->
                file.inputStream().use { input ->
                    val buffer = ByteArray(64 * 1024)
                    while (true) {
                        val read = input.read(buffer)
                        if (read <= 0) break
                        md.update(buffer, 0, read)
                    }
                }
                md.digest().joinToString("") { "%02x".format(it) }
            }

        fun matches(file: File, expectedSize: Long?, expectedChecksum: String?): Boolean = try {
            file.isFile && file.canRead() && file.length() > 0 &&
                (expectedSize == null || expectedSize <= 0 || file.length() == expectedSize) &&
                (expectedChecksum.isNullOrBlank() ||
                sha256(file).equals(expectedChecksum, ignoreCase = true)
                )
        } catch (_: IOException) {
            false
        } catch (_: SecurityException) {
            false
        }
    }
}
