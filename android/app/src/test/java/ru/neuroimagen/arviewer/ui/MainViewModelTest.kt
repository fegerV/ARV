package ru.neuroimagen.arviewer.ui

import com.google.gson.Gson
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import ru.neuroimagen.arviewer.data.model.ContentUnavailableReason
import ru.neuroimagen.arviewer.data.model.ViewerError
import ru.neuroimagen.arviewer.data.model.ViewerManifest
import ru.neuroimagen.arviewer.data.model.ViewerManifestVideo
import ru.neuroimagen.arviewer.data.offline.DownloadProgress
import ru.neuroimagen.arviewer.data.offline.DownloadStage
import ru.neuroimagen.arviewer.data.offline.EnsureResult
import ru.neuroimagen.arviewer.data.offline.OfflineContentRepository
import ru.neuroimagen.arviewer.data.offline.OfflineFileStore
import ru.neuroimagen.arviewer.data.offline.OfflinePackageVerifier
import ru.neuroimagen.arviewer.data.offline.SavedCodeStore
import ru.neuroimagen.arviewer.data.repository.ManifestLoader
import ru.neuroimagen.arviewer.util.CrashLogger
import java.io.File

@OptIn(ExperimentalCoroutinesApi::class)
class MainViewModelTest {

    @get:Rule val temporaryFolder = TemporaryFolder()

    private val dispatcher = StandardTestDispatcher()

    @Test
    fun `ordinary saved opening checks server but explicit offline opening does not`() = runTest {
        val manifest = sampleManifest("saved")
        val offline = FakeOfflineRepository(EnsureResult.Ready(verified(manifest)), local = verified(manifest))
        val loader = FakeManifestLoader { _, _ -> Result.success(manifest.copy(status = "ready")) }
        val vm = viewModel(loader, offline)
        vm.prepare("saved")
        advanceUntilIdle()
        assertEquals(1, loader.calls.size)
        assertTrue(vm.uiState.value is MainViewModel.UiState.NavigateToAr)
        vm.prepare("saved", preferOffline = true)
        advanceUntilIdle()
        assertEquals(1, loader.calls.size)
        assertTrue(vm.uiState.value is MainViewModel.UiState.NavigateToAr)
    }

    @Test
    fun `manifest timeout falls back to verified saved content`() = runTest {
        val manifest = sampleManifest("saved")
        val offline = FakeOfflineRepository(EnsureResult.Ready(verified(manifest)), local = verified(manifest))
        val loader = FakeManifestLoader { _, _ -> CompletableDeferred<Result<ViewerManifest>>().await() }
        val vm = viewModel(loader, offline)
        vm.prepare("saved")
        advanceUntilIdle()
        assertTrue(vm.uiState.value is MainViewModel.UiState.NavigateToAr)
        assertEquals(1, loader.calls.size)
    }

    @Test
    fun `confirmed deletion blocks local content but generic HTTP 404 permits fallback`() = runTest {
        val manifest = sampleManifest("saved")
        for (error in listOf(ViewerError.Unavailable(ContentUnavailableReason.NOT_FOUND), ViewerError.Server(404))) {
            val offline = FakeOfflineRepository(EnsureResult.Ready(verified(manifest)), local = verified(manifest))
            val vm = viewModel(FakeManifestLoader { _, _ -> Result.failure(error) }, offline)
            vm.prepare("saved")
            advanceUntilIdle()
            if (error is ViewerError.Unavailable) {
                assertTrue(vm.uiState.value is MainViewModel.UiState.Error)
                assertEquals(0, offline.ensureCalls)
            } else assertTrue(vm.uiState.value is MainViewModel.UiState.NavigateToAr)
        }
    }

    @Before
    fun setUp() {
        Dispatchers.setMain(dispatcher)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    @Test
    fun `prepare navigates only after the package is ready`() = runTest {
        val manifest = sampleManifest("abc-123")
        val offline = FakeOfflineRepository(EnsureResult.Ready(verified(manifest)))
        val viewModel = viewModel(FakeManifestLoader { _, _ -> Result.success(manifest) }, offline)

        viewModel.prepare("abc-123")
        assertTrue(viewModel.uiState.value is MainViewModel.UiState.Preparing)
        advanceUntilIdle()

        val state = viewModel.uiState.value as MainViewModel.UiState.NavigateToAr
        assertEquals("abc-123", state.uniqueId)
        assertTrue(state.manifestJson.contains("\"unique_id\":\"abc-123\""))
        assertEquals("abc-123", viewModel.lastAttemptedUniqueId)
        assertEquals(1, offline.ensureCalls)
    }

    @Test
    fun `cancel drops a late ready result and never navigates`() = runTest {
        val pending = CompletableDeferred<EnsureResult>()
        val offline = FakeOfflineRepository(pending = pending)
        val viewModel = viewModel(
            FakeManifestLoader { _, _ -> Result.success(sampleManifest("late-id")) },
            offline,
        )

        viewModel.prepare("late-id")
        advanceUntilIdle()
        viewModel.cancelPreparation()
        pending.complete(EnsureResult.Ready(verified(sampleManifest("late-id"))))
        advanceUntilIdle()

        assertTrue(viewModel.uiState.value is MainViewModel.UiState.Input)
        assertFalse(viewModel.uiState.value is MainViewModel.UiState.NavigateToAr)
    }

    @Test
    fun `download only never emits a navigation event`() = runTest {
        val manifest = sampleManifest("save-id")
        val offline = FakeOfflineRepository(EnsureResult.Ready(verified(manifest)))
        val viewModel = viewModel(FakeManifestLoader { _, _ -> Result.success(manifest) }, offline)

        viewModel.prepare("save-id", downloadOnly = true, forceDownload = true)
        advanceUntilIdle()

        assertTrue(viewModel.uiState.value is MainViewModel.UiState.Downloaded)
        assertTrue(offline.lastForce!!)
    }

    @Test
    fun `story update keeps user name favorite and added date`() = runTest {
        val uniqueId = "story-update"
        val root = temporaryFolder.newFolder("vm-update")
        val store = SavedCodeStore(File(root, "saved_codes.json"))
        store.save(
            ru.neuroimagen.arviewer.data.offline.SavedCode(
                uniqueId = uniqueId,
                displayName = "My story",
                orderNumber = "42",
                publicLink = "https://ar.neuroimagen.ru/view/$uniqueId",
                addedAtMillis = 111L,
                isFavorite = true,
                status = ru.neuroimagen.arviewer.data.offline.DownloadStatus.READY,
            ),
        )
        // A schedule change selects a new video revision for the same AR story.
        val updated = sampleManifest(uniqueId).copy(
            markerRevision = "m1",
            video = sampleManifest(uniqueId).video.copy(videoRevision = "v2"),
        )
        val offline = FakeOfflineRepository(EnsureResult.Ready(verified(updated)))
        val viewModel = viewModel(
            FakeManifestLoader { _, _ -> Result.success(updated) },
            offline,
            savedCodes = store,
        )

        viewModel.prepare(uniqueId, downloadOnly = true, forceDownload = true)
        advanceUntilIdle()

        assertTrue(viewModel.uiState.value is MainViewModel.UiState.Downloaded)
        assertTrue("explicit update must force a new generation", offline.lastForce == true)
        assertEquals(updated, offline.lastManifest)
        val saved = store.find(uniqueId)!!
        assertEquals("My story", saved.displayName)
        assertTrue(saved.isFavorite)
        assertEquals(111L, saved.addedAtMillis)
        assertEquals(ru.neuroimagen.arviewer.data.offline.DownloadStatus.READY, saved.status)
        assertTrue(saved.lastUpdatedAtMillis >= 111L)
    }

    @Test
    fun `retry reuses the last id and offline mode skips the network`() = runTest {
        var attempts = 0
        val loader = FakeManifestLoader { _, _ ->
            attempts += 1
            if (attempts == 1) Result.failure(ViewerError.Network("offline"))
            else Result.success(sampleManifest("retry-id"))
        }
        val offline = FakeOfflineRepository(EnsureResult.Ready(verified(sampleManifest("retry-id"))))
        val viewModel = viewModel(loader, offline)

        viewModel.prepare("retry-id")
        advanceUntilIdle()
        assertTrue(viewModel.uiState.value is MainViewModel.UiState.Error)

        viewModel.retry()
        advanceUntilIdle()
        assertTrue(viewModel.uiState.value is MainViewModel.UiState.NavigateToAr)
        assertEquals(listOf("retry-id:false", "retry-id:false"), loader.calls)

        val callsBeforeOffline = loader.calls.size
        viewModel.useOffline()
        advanceUntilIdle()
        assertEquals(callsBeforeOffline, loader.calls.size)
    }

    @Test
    fun `network failure without a verified package is a retryable error`() = runTest {
        val viewModel = viewModel(
            FakeManifestLoader { _, _ -> Result.failure(ViewerError.Network("offline")) },
            FakeOfflineRepository(EnsureResult.Ready(verified(sampleManifest()))),
        )

        viewModel.prepare("offline-id")
        advanceUntilIdle()

        val state = viewModel.uiState.value as MainViewModel.UiState.Error
        assertTrue(state.retryable)
        assertFalse(state.offlineAvailable)
        assertEquals("offline-id", viewModel.lastAttemptedUniqueId)
    }

    @Test
    fun `server confirmed expiry never uses the offline fallback`() = runTest {
        val offline = FakeOfflineRepository(EnsureResult.Ready(verified(sampleManifest("expired-id"))))
        val viewModel = viewModel(
            FakeManifestLoader { _, _ ->
                Result.failure(ViewerError.Unavailable(ContentUnavailableReason.SUBSCRIPTION_EXPIRED))
            },
            offline,
        )

        viewModel.prepare("expired-id")
        advanceUntilIdle()

        val state = viewModel.uiState.value as MainViewModel.UiState.Error
        assertFalse(state.retryable)
        assertFalse(state.offlineAvailable)
        assertEquals(0, offline.ensureCalls)
    }

    @Test
    fun `reset helpers return to input`() = runTest {
        val offline = FakeOfflineRepository(EnsureResult.Ready(verified(sampleManifest())))
        val viewModel = viewModel(
            FakeManifestLoader { _, _ -> Result.success(sampleManifest()) },
            offline,
        )

        viewModel.prepare("demo-id")
        advanceUntilIdle()
        val nav = viewModel.uiState.value as MainViewModel.UiState.NavigateToAr
        viewModel.onNavigated(nav.eventId)
        assertTrue(viewModel.uiState.value is MainViewModel.UiState.Input)

        viewModel.setLoading()
        assertTrue(viewModel.uiState.value is MainViewModel.UiState.Preparing)
        viewModel.resetToInput()
        assertTrue(viewModel.uiState.value is MainViewModel.UiState.Input)

        viewModel.retry()
        assertTrue(viewModel.uiState.value is MainViewModel.UiState.Input)
    }

    private fun verified(manifest: ViewerManifest) =
        OfflinePackageVerifier.Verified(manifest, File("marker.bin"), File("video.mp4"))

    private fun viewModel(
        loader: ManifestLoader,
        offline: OfflineContentRepository,
        savedCodes: SavedCodeStore? = null,
    ): MainViewModel {
        val root = temporaryFolder.newFolder("vm-${System.nanoTime()}")
        return MainViewModel(
            repository = loader,
            offline = offline,
            verifier = OfflinePackageVerifier(OfflineFileStore(root)),
            savedCodes = savedCodes ?: SavedCodeStore(File(root, "saved_codes.json")),
            gson = Gson(),
            crashLogger = FakeCrashLogger(),
            ioDispatcher = dispatcher,
        )
    }

    private fun sampleManifest(uniqueId: String = "demo-id") = ViewerManifest(
        manifestVersion = "1.0",
        uniqueId = uniqueId,
        orderNumber = "42",
        markerImageUrl = "https://example.com/marker.jpg",
        photoUrl = "https://example.com/photo.jpg",
        video = ViewerManifestVideo(
            id = 7,
            title = "Demo",
            videoUrl = "https://example.com/video.mp4",
        ),
        expiresAt = "2099-01-01T00:00:00",
        status = "active",
    )

    private class FakeManifestLoader(
        private val block: suspend (String, Boolean) -> Result<ViewerManifest>,
    ) : ManifestLoader {
        val calls = mutableListOf<String>()
        override suspend fun loadManifest(uniqueId: String, forceRefresh: Boolean): Result<ViewerManifest> {
            calls += "$uniqueId:$forceRefresh"
            return block(uniqueId, forceRefresh)
        }
    }

    private class FakeOfflineRepository(
        private val result: EnsureResult? = null,
        private val pending: CompletableDeferred<EnsureResult>? = null,
        private val local: OfflinePackageVerifier.Verified? = null,
    ) : OfflineContentRepository {
        private val state = MutableStateFlow(DownloadProgress())
        var ensureCalls = 0
        var lastForce: Boolean? = null
        var lastManifest: ViewerManifest? = null

        override fun progress(uniqueId: String): StateFlow<DownloadProgress> = state

        override suspend fun ensureReady(
            manifest: ViewerManifest,
            uniqueId: String,
            force: Boolean,
        ): EnsureResult {
            ensureCalls++
            lastForce = force
            lastManifest = manifest
            state.value = DownloadProgress(stage = DownloadStage.VERIFYING)
            return pending?.await() ?: result!!
        }

        override suspend fun readyPackage(uniqueId: String) = local
        override suspend fun readyVideoFile(uniqueId: String, revision: String?) = null
        override fun reset(uniqueId: String) {
            state.value = DownloadProgress()
        }
        override fun cancel(uniqueId: String) = Unit
    }

    private class FakeCrashLogger : CrashLogger {
        override fun log(message: String) = Unit
        override fun recordException(throwable: Throwable) = Unit
    }
}
