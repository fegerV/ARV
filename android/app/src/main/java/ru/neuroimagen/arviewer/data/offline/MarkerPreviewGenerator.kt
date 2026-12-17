package ru.neuroimagen.arviewer.data.offline

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import androidx.exifinterface.media.ExifInterface
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlin.math.ceil
import kotlin.math.max
import java.io.File

/** Test seam around Android bitmap APIs. */
interface MarkerPreviews {
    suspend fun ensure(uniqueId: String, revision: String?, pruneStale: Boolean = false): File?
    suspend fun backfill(uniqueId: String): File?
}

/**
 * Builds a small gallery thumbnail from a locally stored AR marker.
 *
 * No network is ever used. Decoding is bounds-first and sampled, so a large
 * marker never becomes a full-size bitmap in memory. Publishing is atomic via
 * [OfflineFileStore.commit].
 */
class MarkerPreviewGenerator(
    private val files: OfflineFileStore,
    private val downloader: FileDownloader,
    private val manifests: ru.neuroimagen.arviewer.data.repository.ManifestLoader,
    private val legacyMarkerDirectory: File? = null,
) : MarkerPreviews {
    private val lock = kotlinx.coroutines.sync.Mutex()

    /** Returns the preview for this marker revision, generating it if absent. */
    override suspend fun ensure(
        uniqueId: String,
        revision: String?,
        pruneStale: Boolean,
    ): File? = withContext(Dispatchers.IO) {
        // The gallery backfill can run while a download finishes; both would
        // otherwise write the same preview_*.webp.part file.
        lock.lock()
        try {
            val marker = files.markerFile(uniqueId, revision).takeIf { it.exists() }
                ?: newestMarker(uniqueId)
                ?: return@withContext null
            val preview = files.previewFile(uniqueId, revision)
            generate(uniqueId, marker, preview, pruneStale)
        } finally {
            lock.unlock()
        }
    }

    /** Backfills 1.1.0 records that have a marker but no thumbnail yet. */
    override suspend fun backfill(uniqueId: String): File? = withContext(Dispatchers.IO) {
        lock.lock()
        try {
            val stored = files.readManifest(uniqueId)
            // A preview for the current marker revision is always preferred.
            val expected = stored?.let { files.previewFile(uniqueId, it.markerRevision) }
                ?.takeIf { it.isFile && it.length() > 0 }
            if (expected != null) return@withContext expected

            val local = stored?.let { files.markerForManifest(uniqueId, it) }?.takeIf { it.isFile }
                ?: newestMarker(uniqueId)
                ?: legacyMarkerDirectory?.let { directory ->
                    File(directory, uniqueId.replace(Regex("[^a-zA-Z0-9_-]"), "_").take(64) + ".bin").takeIf { it.isFile }
                }
            if (local != null) {
                generate(
                    uniqueId,
                    local,
                    expected ?: files.previewFile(uniqueId, stored?.markerRevision),
                    false,
                )?.let { return@withContext it }
            }

            // Without a local marker an older preview is still better than a
            // placeholder; the next successful download replaces it.
            files.packageDir(uniqueId).listFiles()?.filter {
                it.isFile && it.name.startsWith("preview_") && it.extension == "webp" && it.length() > 0
            }?.maxByOrNull { it.lastModified() }?.let { return@withContext it }

            val manifest = stored ?: manifests.loadManifest(uniqueId, false).getOrNull() ?: return@withContext null
            val source = File(files.packageDir(uniqueId), "preview_source.bin")
            try {
                if (!downloader.download(manifest.markerImageUrl, source, manifest.markerSizeBytes,
                        manifest.markerChecksum, maxAttempts = 1)) return@withContext null
                generate(uniqueId, source, files.previewFile(uniqueId, manifest.markerRevision), false)
            } finally {
                source.delete()
                files.partFile(source).delete()
            }
        } finally {
            lock.unlock()
        }
    }

    private fun generate(
        uniqueId: String,
        marker: File,
        preview: File,
        pruneStale: Boolean,
    ): File? {
        if (!pruneStale && preview.exists() && preview.length() > 0) return preview

        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(marker.absolutePath, bounds)
        val longestSide = max(bounds.outWidth, bounds.outHeight)
        if (longestSide <= 0) return null

        val sample = ceil(longestSide.toFloat() / MAX_SIDE).toInt().coerceAtLeast(1)
        val decoded = BitmapFactory.decodeFile(
            marker.absolutePath,
            BitmapFactory.Options().apply {
                inSampleSize = sample
                inPreferredConfig = Bitmap.Config.RGB_565
                inScaled = false
            },
        ) ?: return null

        val orientation = runCatching {
            ExifInterface(marker.absolutePath).getAttributeInt(
                ExifInterface.TAG_ORIENTATION,
                ExifInterface.ORIENTATION_NORMAL,
            )
        }.getOrDefault(ExifInterface.ORIENTATION_NORMAL)

        val oriented = rotate(decoded, orientation)
        val final = fit(oriented)
        if (final !== oriented) oriented.recycle()

        val part = files.partFile(preview)
        try {
            part.outputStream().use { out ->
                if (!final.compress(Bitmap.CompressFormat.WEBP, WEBP_QUALITY, out)) return null
            }
            // Pixels are already upright: prevent double-rotation on display.
            runCatching {
                ExifInterface(part.absolutePath).apply {
                    setAttribute(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL.toString())
                    saveAttributes()
                }
            }
            if (!files.commit(part, preview)) {
                part.delete()
                return null
            }
        } finally {
            final.recycle()
            part.delete()
        }

        if (pruneStale) {
            files.packageDir(uniqueId).listFiles { file ->
                file.name.startsWith("preview_") && file.name != preview.name
            }?.forEach { it.delete() }
        }
        return preview
    }

    private fun rotate(source: Bitmap, orientation: Int): Bitmap {
        val matrix = Matrix()
        when (orientation) {
            ExifInterface.ORIENTATION_FLIP_HORIZONTAL -> matrix.setScale(-1f, 1f)
            ExifInterface.ORIENTATION_FLIP_VERTICAL -> matrix.setScale(1f, -1f)
            ExifInterface.ORIENTATION_ROTATE_90 -> matrix.setRotate(90f)
            ExifInterface.ORIENTATION_ROTATE_180 -> matrix.setRotate(180f)
            ExifInterface.ORIENTATION_ROTATE_270 -> matrix.setRotate(270f)
            ExifInterface.ORIENTATION_TRANSPOSE -> { matrix.setRotate(90f); matrix.postScale(-1f, 1f) }
            ExifInterface.ORIENTATION_TRANSVERSE -> { matrix.setRotate(270f); matrix.postScale(-1f, 1f) }
            else -> return source
        }
        val rotated = Bitmap.createBitmap(source, 0, 0, source.width, source.height, matrix, true)
        if (rotated !== source) source.recycle()
        return rotated
    }

    /** Downscales further if sampling alone left the image above 480 px. */
    private fun fit(source: Bitmap): Bitmap {
        val longest = max(source.width, source.height)
        if (longest <= MAX_SIDE) return source
        val scale = MAX_SIDE.toFloat() / longest
        return Bitmap.createScaledBitmap(
            source,
            max(1, (source.width * scale).toInt()),
            max(1, (source.height * scale).toInt()),
            true,
        )
    }

    private fun newestMarker(uniqueId: String): File? =
        files.packageDir(uniqueId).walkTopDown()
            .filter { it.isFile && it.name.startsWith("marker_") && it.name.endsWith(".bin") }
            .maxByOrNull { it.lastModified() }

    private companion object {
        const val MAX_SIDE = 480
        const val WEBP_QUALITY = 80
    }
}
