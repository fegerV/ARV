package ru.neuroimagen.arviewer.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.google.gson.Gson
import dagger.hilt.android.lifecycle.HiltViewModel
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import ru.neuroimagen.arviewer.data.model.ViewerError
import ru.neuroimagen.arviewer.data.offline.DownloadProgress
import ru.neuroimagen.arviewer.data.offline.DownloadStage
import ru.neuroimagen.arviewer.data.offline.DownloadStatus
import ru.neuroimagen.arviewer.data.offline.EnsureResult
import ru.neuroimagen.arviewer.data.offline.OfflineContentRepository
import ru.neuroimagen.arviewer.data.offline.OfflinePackageVerifier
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

        val gen = ++generation
        activeJob?.cancel()
        progressJob?.cancel()
        offline.reset(id)
        _uiState.value = UiState.Preparing(id, DownloadStage.CHECKING, DownloadProgress())

        activeJob = viewModelScope.launch {
            progressJob = launch {
                offline.progress(id).collect { progress ->
                    if (gen == generation && isActive) {
                        _uiState.value = UiState.Preparing(id, progress.stage, progress)
                    }
                }
            }
            try {
                var serverError: ViewerError? = null
                val manifest = withContext(ioDispatcher) {
                    if (preferOffline) {
                        verifier.readManifest(id)
                    } else {
                        val result = repository.loadManifest(id, forceRefresh)
                        serverError = result.exceptionOrNull() as? ViewerError
                        result.getOrNull()
                    }
                }

                if (manifest == null) {
                    // A server-confirmed restriction must never be bypassed by
                    // an old local copy; only network/unknown failures fall back.
                    if (serverError is ViewerError.Unavailable) {
                        val reason = (serverError as ViewerError.Unavailable).reason
                        if (reason == ru.neuroimagen.arviewer.data.model.ContentUnavailableReason.SUBSCRIPTION_EXPIRED ||
                            reason == ru.neuroimagen.arviewer.data.model.ContentUnavailableReason.CONTENT_NOT_ACTIVE
                        ) {
                            savedCodes.setStatus(id, ru.neuroimagen.arviewer.data.offline.DownloadStatus.EXPIRED)
                            fail(gen, serverError!!, retryable = false, offlineAvailable = false)
                            return@launch
                        }
                    }
                    val verified = withContext(ioDispatcher) { offline.readyPackage(id) }
                    if (verified != null) {
                        proceed(id, verified.manifest, gen, fallbackUsed = true)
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
                    // Server-confirmed restriction must never be bypassed by cache.
                    fail(gen, ViewerError.Unavailable(
                        ru.neuroimagen.arviewer.data.model.ContentUnavailableReason.SUBSCRIPTION_EXPIRED,
                    ), retryable = false, offlineAvailable = false)
                    return@launch
                }

                proceed(id, manifest, gen, fallbackUsed = false)
            } finally {
                progressJob?.cancel()
            }
        }
    }

    private suspend fun proceed(id: String, manifest: ru.neuroimagen.arviewer.data.model.ViewerManifest, gen: Int, fallbackUsed: Boolean) {
        val result = withContext(ioDispatcher) {
            offline.ensureReady(manifest, id, force = lastForceDownload && !lastPreferOffline)
        }
        if (gen != generation || activeJob?.isActive != true) return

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
                if (lastDownloadOnly) {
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
                if (!result.offlineAvailable) {
                    savedCodes.setStatus(id, ru.neuroimagen.arviewer.data.offline.DownloadStatus.FAILED)
                }
                fail(
                    gen,
                    ViewerError.Network(result.reason),
                    retryable = !result.cancelled,
                    offlineAvailable = result.offlineAvailable,
                )
            }
        }
    }

    private fun fail(gen: Int, error: ViewerError, retryable: Boolean, offlineAvailable: Boolean) {
        if (gen != generation) return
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
        generation++
        activeJob?.cancel()
        progressJob?.cancel()
        _uiState.value = UiState.Input
    }

    fun retry() {
        val id = lastAttemptedUniqueId
        if (id.isNullOrBlank()) resetToInput()
        else prepare(id, forceRefresh = false, preferOffline = false, downloadOnly = lastDownloadOnly)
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
        //Activity compares the token; resetting state here is safe for stale ids too.
        progressJob?.cancel()
        _uiState.value = UiState.Input
    }
}
