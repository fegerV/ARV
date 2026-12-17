package ru.neuroimagen.arviewer.data.offline

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File

/** What the device currently holds: saved codes, their media and regenerable caches. */
data class StorageUsage(
    val codeCount: Int,
    val offlineBytes: Long,
    val cacheBytes: Long,
    val stories: List<StoryUsage>,
) {
    data class StoryUsage(
        val uniqueId: String,
        val name: String,
        val bytes: Long,
        val downloaded: Boolean,
    )
}

internal fun formatMb(bytes: Long): String =
    String.format(java.util.Locale.US, "%.1f МБ", bytes / (1024.0 * 1024.0))

/**
 * Reads storage facts and clears only regenerable caches.
 *
 * Downloaded packages live in [OfflineFileStore] and are never touched here:
 * deleting them is an explicit per-code action that keeps the preview.
 */
class StorageUsageReporter(
    private val files: OfflineFileStore,
    private val codes: SavedCodeStore,
    private val cacheDirs: List<File>,
    /**
     * Media3's cache is reported but not cleared: it is an LRU bounded by the
     * player, and deleting files under an open SimpleCache corrupts its index.
     */
    private val mediaCacheDir: File? = null,
) {

    suspend fun snapshot(fallbackName: String): StorageUsage = withContext(Dispatchers.IO) {
        val all = codes.all()
        val stories = all.map { code ->
            StorageUsage.StoryUsage(
                uniqueId = code.uniqueId,
                name = code.displayName.ifBlank { fallbackName },
                bytes = sizeOf(files.packageDir(code.uniqueId)),
                downloaded = code.status == DownloadStatus.READY,
            )
        }.sortedByDescending { it.bytes }
        StorageUsage(
            codeCount = all.size,
            offlineBytes = stories.sumOf { it.bytes },
            cacheBytes = cacheDirs.sumOf(::sizeOf) + (mediaCacheDir?.let(::sizeOf) ?: 0L),
            stories = stories,
        )
    }

    /** Returns the number of bytes freed. Saved packages are not modified. */
    suspend fun clearCache(): Long = withContext(Dispatchers.IO) {
        val freed = cacheDirs.sumOf(::sizeOf)
        cacheDirs.forEach { dir ->
            dir.listFiles()?.forEach { it.deleteRecursively() }
        }
        freed
    }

    private fun sizeOf(dir: File): Long =
        if (!dir.exists()) 0L else dir.walkTopDown().filter { it.isFile }.sumOf { it.length() }
}
