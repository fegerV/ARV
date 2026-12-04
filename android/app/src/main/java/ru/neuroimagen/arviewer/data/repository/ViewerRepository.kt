package ru.neuroimagen.arviewer.data.repository

import android.content.Context
import android.util.Log
import dagger.hilt.android.qualifiers.ApplicationContext
import retrofit2.HttpException
import ru.neuroimagen.arviewer.data.api.ViewerApi
import ru.neuroimagen.arviewer.data.cache.ManifestCache
import ru.neuroimagen.arviewer.data.model.ContentUnavailableReason
import ru.neuroimagen.arviewer.data.model.ViewerError
import ru.neuroimagen.arviewer.data.model.ViewerManifest
import ru.neuroimagen.arviewer.data.model.ViewerManifestVideo
import java.io.IOException
import javax.inject.Inject
import javax.inject.Singleton

/** Network manifest loader; verified persistent packages are selected by MainViewModel. */
@Singleton
class ViewerRepository @Inject constructor(
    private val api: ViewerApi,
    @ApplicationContext private val context: Context,
) : ManifestLoader {


    override suspend fun loadManifest(uniqueId: String, forceRefresh: Boolean): Result<ViewerManifest> {
        val start = System.currentTimeMillis()
        val trimmed = uniqueId.trim()
        if (trimmed.isBlank()) {
            return Result.failure(ViewerError.Unavailable(ContentUnavailableReason.INVALID_UNIQUE_ID))
        }

        Log.d(TAG, "Manifest cache MISS for $trimmed — full network fetch")
        val networkResult = fetchManifestFromNetwork(trimmed, forceRefresh)
        val elapsed = System.currentTimeMillis() - start
        networkResult.getOrNull()?.let { manifest ->
            ManifestCache.put(context, trimmed, manifest)
            Log.d(TAG, "Network manifest loaded in ${elapsed}ms for $trimmed")
            return Result.success(manifest)
        }
        Log.w(TAG, "Network manifest FAILED in ${elapsed}ms for $trimmed")
        return Result.failure(
            networkResult.exceptionOrNull() as? ViewerError
                ?: ViewerError.Network(msg = "Unknown error"),
        )
    }

    /**
     * Fetches manifest from API. Returns Result with proper error (Server/Unavailable/Network).
     */
    private suspend fun fetchManifestFromNetwork(uniqueId: String, observe: Boolean): Result<ViewerManifest> {
        return try {
            val checkResponse = api.checkContent(uniqueId)
            if (!checkResponse.isSuccessful) {
                return Result.failure(mapHttpToError(checkResponse.code(), checkResponse.message()))
            }
            val checkBody = checkResponse.body()
            if (checkBody == null || !checkBody.contentAvailable) {
                val reason = ContentUnavailableReason.fromApiValue(checkBody?.reason)
                return Result.failure(ViewerError.Unavailable(reason))
            }

            val manifestResponse = api.getManifest(uniqueId, observe)
            if (!manifestResponse.isSuccessful) {
                return Result.failure(mapHttpToError(manifestResponse.code(), manifestResponse.message()))
            }
            val manifest = manifestResponse.body()
                ?: return Result.failure(ViewerError.Server(manifestResponse.code(), msg = "Empty manifest"))
            Result.success(manifest)
        } catch (e: HttpException) {
            Result.failure(mapHttpToError(e.code(), e.message()))
        } catch (e: IOException) {
            Result.failure(ViewerError.Network(msg = e.message ?: e.javaClass.simpleName))
        }
    }

    /**
     * Fetches the current/next active video for rotation (e.g. after current video ends).
     * Does not increment view count.
     */
    suspend fun getActiveVideo(uniqueId: String): Result<ViewerManifestVideo> {
        val trimmed = uniqueId.trim()
        if (trimmed.isBlank()) {
            return Result.failure(ViewerError.Unavailable(ContentUnavailableReason.INVALID_UNIQUE_ID))
        }

        return try {
            val response = api.getActiveVideo(trimmed)
            if (!response.isSuccessful) {
                return Result.failure(mapHttpToError(response.code(), response.message()))
            }
            val video = response.body()
                ?: return Result.failure(ViewerError.Server(response.code(), msg = "Empty active video"))
            Result.success(video)
        } catch (e: IOException) {
            Result.failure(ViewerError.Network(msg = e.message))
        } catch (e: HttpException) {
            Result.failure(mapHttpToError(e.code(), e.message()))
        }
    }

    private fun mapHttpToError(code: Int, message: String?): ViewerError {
        return when (code) {
            // Only the typed /check response confirms a content restriction.
            // A proxy or missing media may also produce HTTP 403/404.
            403, 404 -> ViewerError.Server(code, msg = message)
            400 -> ViewerError.Server(code, msg = message)
            else -> ViewerError.Server(code, msg = message)
        }
    }

    companion object {
        private const val TAG = "ViewerRepository"
    }
}
