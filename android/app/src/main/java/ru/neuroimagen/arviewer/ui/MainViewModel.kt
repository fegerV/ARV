package ru.neuroimagen.arviewer.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.google.gson.Gson
import dagger.hilt.android.lifecycle.HiltViewModel
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Job
import kotlinx.coroutines.isActive
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import ru.neuroimagen.arviewer.data.model.ViewerError
import ru.neuroimagen.arviewer.data.offline.DownloadProgress
import ru.neuroimagen.arviewer.data.offline.DownloadStage
import ru.neuroimagen.arviewer.data.offline.DownloadStatus
import ru.neuroimagen.arviewer.data.offline.EnsureResult
import ru.neuroimagen.arviewer.data.offline.OfflineContentRepository
import ru.neuroimagen.arviewer.data.offline.OfflinePackageVerifier
import ru.neuroimagen.arviewer.data.offline.REASON_NO_SPACE
import ru.neuroimagen.arviewer.data.offline.SavedCode
import ru.neuroimagen.arviewer.data.offline.SavedCodeStore
import ru.neuroimagen.arviewer.data.repository.ManifestLoader
import ru.neuroimagen.arviewer.di.IoDispatcher
import ru.neuroimagen.arviewer.util.CrashLogger
import ru.neuroimagen.arviewer.util.LogRedactor
import ru.neuroimagen.arviewer.util.PublicLinks
import javax.inject.Inject

/** One lifecycle-aware owner for every way of opening AR content. */
@HiltViewModel
class MainViewModel @Inject constructor(
    private val repository: ManifestLoader,
    private val offline: OfflineContentRepository,
    private val verifier: OfflinePackageVerifier,
    private val savedCodes: SavedCodeStore,
    private val gson: Gson,
    private val crashLogger: CrashLogger,
    @IoDispatcher private val ioDispatcher: CoroutineDispatcher,
) : ViewModel() {

    sealed interface UiState {
        data object Input : UiState

        /** Manifest / storage check / real download progress. */
        data class Preparing(
            val uniqueId: String,
            val stage: DownloadStage,
            val progress: DownloadProgress,
            val fallbackUsed: Boolean = false,
        ) : UiState

        data class Error(
            val viewerError: ViewerError?,
            val throwable: Throwable?,
            val retryable: Boolean,
            val offlineAvailable: Boolean,
        ) : UiState

        /** One-shot, tokenised navigation event; stale tokens must be ignored. */
        data class NavigateToAr(
            val manifestJson: String,
            val uniqueId: String,
            val eventId: Long,
        ) : UiState

        data class Downloaded(val uniqueId: String) : UiState
    }

    private val _uiState = MutableStateFlow<UiState>(UiState.Input)
    val uiState: StateFlow<UiState> = _uiState.asStateFlow()

    var lastAttemptedUniqueId: String? = null
        private set

    private var activeJob: Job? = null
    private var progressJob: Job? = null
    private var generation = 0
    private var eventCounter = 0L
    private var lastForceRefresh = false
    private var lastPreferOffline = false
    private var lastDownloadOnly = false
    private var lastForceDownload = false

    /**
     * Request parameters are captured per preparation. Reading the mutable
     * "last*" fields from a coroutine lets a newer request silently change the
     * behaviour of an older one that is still finishing.
     */
    private data class Request(
        val forceRefresh: Boolean,
        val preferOffline: Boolean,
        val downloadOnly: Boolean,
        val forceDownload: Boolean,
    )

    /**
     * Entry point used by QR scan, deep link, saved code, retry and update.
     * Navigation is emitted only after a complete, verified package exists.
     */
    fun prepare(
        uniqueId: String,
        forceRefresh: Boolean = false,
        preferOffline: Boolean = false,
        downloadOnly: Boolean = false,
        forceDownload: Boolean = false,
    ) {
        lastAttemptedUniqueId?.let { offline.cancel(it) }
        activeJob?.cancel()
        progressJob?.cancel()
        val gen = ++generation
        val id = uniqueId.trim()
        if (id.isBlank()) {
            _uiState.value = UiState.Error(
                viewerError = ViewerError.Unavailable(
                    ru.neuroimagen.arviewer.data.model.ContentUnavailableReason.INVALID_UNIQUE_ID,
                ),
                throwable = null,
                retryable = false,
                offlineAvailable = false,
            )
            return
        }
        lastAttemptedUniqueId = id
        lastForceRefresh = forceRefresh
        lastPreferOffline = preferOffline
        lastDownloadOnly = downloadOnly
        lastForceDownload = forceDownload
        val request = Request(forceRefresh, preferOffline, downloadOnly, forceDownload)

        activeJob?.cancel()
        progressJob?.cancel()
        offline.reset(id)
        _uiState.value = UiState.Preparing(id, DownloadStage.MANIFEST, DownloadProgress(stage = DownloadStage.MANIFEST))

        activeJob = viewModelScope.launch {
            val collector = launch {
                offline.progress(id).collect { progress ->
                    // Terminal states (READY/FAILED/CANCELLED) must not replace
                    // the navigation or error screen that is being prepared.
                    if (gen == generation && isActive && progress.status == DownloadStatus.DOWNLOADING) {
                        _uiState.value = UiState.Preparing(id, progress.stage, progress)
                    }
                }
            }
            progressJob = collector
            try {
                var serverError: ViewerError? = null
                val manifest = withContext(ioDispatcher) {
                    if (request.preferOffline) {
                        offline.readyPackage(id)?.manifest
                    } else {
                        val result = withTimeoutOrNull(8_000L) {
                            repository.loadManifest(id, request.forceRefresh)
                        } ?: Result.failure(ViewerError.Network("manifest timeout"))
                        serverError = result.exceptionOrNull() as? ViewerError
                        result.getOrNull()?.takeUnless { verifier.isExpiredOrDeactivated(it) }?.let {
                            verifier.allowAfterServerConfirmation(id)
                        }
                        result.getOrNull()
                    }
                }

                if (manifest == null) {
                    // A server-confirmed restriction must never be bypassed by
                    // an old local copy; only network/unknown failures fall back.
                    if (serverError is ViewerError.Unavailable) {
                        val reason = (serverError as ViewerError.Unavailable).reason
                        if (reason == ru.neuroimagen.arviewer.data.model.ContentUnavailableReason.SUBSCRIPTION_EXPIRED ||
                            reason == ru.neuroimagen.arviewer.data.model.ContentUnavailableReason.CONTENT_NOT_ACTIVE ||
                            reason == ru.neuroimagen.arviewer.data.model.ContentUnavailableReason.NOT_FOUND
                        ) {
                            withContext(ioDispatcher) { verifier.revoke(id) }
                            savedCodes.setStatus(id, ru.neuroimagen.arviewer.data.offline.DownloadStatus.EXPIRED)
                            fail(gen, serverError!!, retryable = false, offlineAvailable = false)
                            return@launch
                        }
                    }
                    val verified = withContext(ioDispatcher) { offline.readyPackage(id) }
                    if (verified != null) {
                        proceed(id, verified.manifest, gen, fallbackUsed = true, request = request)
                    } else {
                        fail(
                            gen,
                            serverError ?: ViewerError.Network("offline"),
                            retryable = true,
                            offlineAvailable = false,
                        )
                    }
                    return@launch
                }

                if (verifier.isExpiredOrDeactivated(manifest)) {
                    withContext(ioDispatcher) { verifier.revoke(id) }
                    // Server-confirmed restriction must never be bypassed by cache.
                    fail(gen, ViewerError.Unavailable(
                        if (ru.neuroimagen.arviewer.data.offline.OfflineValidity().hasPlayableStatus(manifest))
                            ru.neuroimagen.arviewer.data.model.ContentUnavailableReason.SUBSCRIPTION_EXPIRED
                        else ru.neuroimagen.arviewer.data.model.ContentUnavailableReason.CONTENT_NOT_ACTIVE,
                    ), retryable = false, offlineAvailable = false)
                    return@launch
                }

                proceed(id, manifest, gen, fallbackUsed = false, request = request)
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                val available = withContext(ioDispatcher) { offline.readyPackage(id) != null }
                fail(gen, ViewerError.Network("preparation"), retryable = true, offlineAvailable = available)
            } finally {
                collector.cancel()
            }
        }
    }

    private suspend fun proceed(
        id: String,
        manifest: ru.neuroimagen.arviewer.data.model.ViewerManifest,
        gen: Int,
        fallbackUsed: Boolean,
        request: Request,
    ) {
        val result = withContext(ioDispatcher) {
            offline.ensureReady(
                manifest,
                id,
                force = request.forceDownload && !request.preferOffline && !fallbackUsed,
            )
        }
        if (gen != generation || activeJob?.isActive != true) return
        progressJob?.cancel()

        when (result) {
            is EnsureResult.Ready -> {
                val verified = result.pkg
                val status = if (verifier.isExpiredOrDeactivated(verified.manifest)) {
                    ru.neuroimagen.arviewer.data.offline.DownloadStatus.EXPIRED
                } else {
                    ru.neuroimagen.arviewer.data.offline.DownloadStatus.READY
                }
                savedCodes.save(
                    SavedCode(
                        uniqueId = id,
                        // Blank title is resolved by the gallery to the neutral
                        // "AR-история" label — never expose the order number here.
                        displayName = savedCodes.find(id)?.displayName.orEmpty(),
                        orderNumber = verified.manifest.orderNumber,
                        publicLink = PublicLinks.forUniqueId(id),
                        addedAtMillis = savedCodes.find(id)?.addedAtMillis ?: System.currentTimeMillis(),
                        lastOpenedAtMillis = System.currentTimeMillis(),
                        lastUpdatedAtMillis = System.currentTimeMillis(),
                        isFavorite = savedCodes.find(id)?.isFavorite ?: false,
                        status = status,
                    ),
                )
                if (request.downloadOnly) {
                    _uiState.value = UiState.Downloaded(id)
                } else {
                    _uiState.value = UiState.NavigateToAr(
                        manifestJson = gson.toJson(verified.manifest),
                        uniqueId = id,
                        eventId = ++eventCounter,
                    )
                }
            }
            is EnsureResult.Failed -> {
                val expired = result.reason == "expired"
                val noSpace = result.reason == REASON_NO_SPACE
                if (!result.offlineAvailable) {
                    savedCodes.setStatus(
                        id,
                        if (expired) {
                            ru.neuroimagen.arviewer.data.offline.DownloadStatus.EXPIRED
                        } else {
                            ru.neuroimagen.arviewer.data.offline.DownloadStatus.FAILED
                        },
                    )
                }
                fail(
                    gen,
                    when {
                        expired -> ViewerError.Unavailable(
                            ru.neuroimagen.arviewer.data.model.ContentUnavailableReason.SUBSCRIPTION_EXPIRED,
                        )
                        // A full volume is a device condition, not a subscription
                        // problem: say exactly what is missing and how to fix it.
                        noSpace -> ViewerError.Storage(
                            requiredBytes = result.requiredBytes ?: 0L,
                            availableBytes = result.availableBytes ?: 0L,
                        )
                        else -> ViewerError.Network(result.reason)
                    },
                    retryable = !result.cancelled && !expired,
                    offlineAvailable = result.offlineAvailable,
                )
            }
        }
    }

    private fun fail(gen: Int, error: ViewerError, retryable: Boolean, offlineAvailable: Boolean) {
        if (gen != generation) return
        progressJob?.cancel()
        crashLogger.log("prepare failed for id=${LogRedactor.redactForLog(lastAttemptedUniqueId.orEmpty())}: ${error.javaClass.simpleName}")
        _uiState.value = UiState.Error(
            viewerError = error,
            throwable = null,
            retryable = retryable,
            offlineAvailable = offlineAvailable,
        )
    }

    /** Compatibility wrapper used by QR/deep-link call sites. */
    fun loadManifest(uniqueId: String, forceRefresh: Boolean = false) =
        prepare(uniqueId, forceRefresh = forceRefresh)

    fun setLoading() {
        _uiState.value = UiState.Preparing(
            lastAttemptedUniqueId.orEmpty(),
            DownloadStage.CHECKING,
            DownloadProgress(),
        )
    }

    fun resetToInput() {
        lastAttemptedUniqueId?.let { offline.cancel(it) }
        lastAttemptedUniqueId = null
        generation++
        activeJob?.cancel()
        progressJob?.cancel()
        _uiState.value = UiState.Input
    }

    fun retry() {
        val id = lastAttemptedUniqueId
        if (id.isNullOrBlank()) resetToInput()
        else prepare(id, forceRefresh = lastForceRefresh, preferOffline = lastPreferOffline,
            downloadOnly = lastDownloadOnly, forceDownload = lastForceDownload)
    }

    fun useOffline() {
        val id = lastAttemptedUniqueId
        if (id.isNullOrBlank()) resetToInput()
        else prepare(id, preferOffline = true)
    }

    fun cancelPreparation() {
        generation++
        activeJob?.cancel()
        progressJob?.cancel()
        lastAttemptedUniqueId?.let { offline.cancel(it) }
        resetToInput()
    }

    fun onNavigated(eventId: Long) {
        if ((_uiState.value as? UiState.NavigateToAr)?.eventId != eventId) return
        progressJob?.cancel()
        _uiState.value = UiState.Input
    }
}
