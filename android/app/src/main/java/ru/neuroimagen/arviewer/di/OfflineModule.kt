package ru.neuroimagen.arviewer.di

import android.content.Context
import dagger.Module
import dagger.Provides
import dagger.hilt.InstallIn
import dagger.hilt.android.qualifiers.ApplicationContext
import dagger.hilt.components.SingletonComponent
import okhttp3.OkHttpClient
import ru.neuroimagen.arviewer.data.offline.FileDownloader
import ru.neuroimagen.arviewer.data.offline.FullFileDownloader
import ru.neuroimagen.arviewer.data.offline.OfflineContentRepository
import ru.neuroimagen.arviewer.data.offline.OfflineContentRepositoryImpl
import ru.neuroimagen.arviewer.data.offline.OfflineFileStore
import ru.neuroimagen.arviewer.data.offline.OfflinePackageVerifier
import ru.neuroimagen.arviewer.data.offline.PlaybackLeases
import ru.neuroimagen.arviewer.data.offline.MarkerPreviews
import ru.neuroimagen.arviewer.data.offline.MarkerPreviewGenerator
import ru.neuroimagen.arviewer.data.offline.SavedCodeStore
import ru.neuroimagen.arviewer.data.offline.StorageUsageReporter
import ru.neuroimagen.arviewer.data.repository.ManifestLoader
import java.io.File
import javax.inject.Singleton

@Module
@InstallIn(SingletonComponent::class)
object OfflineModule {

    @Provides
    @Singleton
    fun provideOfflineFileStore(@ApplicationContext context: Context): OfflineFileStore =
        OfflineFileStore(File(context.filesDir, "offline"))

    @Provides
    @Singleton
    fun provideSavedCodeStore(store: OfflineFileStore): SavedCodeStore =
        SavedCodeStore(store.indexFile())

    @Provides
    @Singleton
    fun provideFullFileDownloader(client: OkHttpClient): FileDownloader =
        FullFileDownloader(client)

    @Provides
    @Singleton
    fun providePlaybackLeases(): PlaybackLeases = PlaybackLeases()

    @Provides
    @Singleton
    fun provideOfflinePackageVerifier(
        files: OfflineFileStore,
        leases: PlaybackLeases,
        @ApplicationContext context: Context,
    ): OfflinePackageVerifier =
        OfflinePackageVerifier(files, legacyManifestDirectory = File(context.cacheDir, "manifest_cache"), leases = leases)

    @Provides
    @Singleton
    fun provideMarkerPreviewGenerator(files: OfflineFileStore, downloader: FileDownloader, manifests: ManifestLoader,
        @ApplicationContext context: Context): MarkerPreviews =
        MarkerPreviewGenerator(files, downloader, manifests, File(context.cacheDir, "marker_cache"))

    @Provides
    @Singleton
    fun provideStorageUsageReporter(
        files: OfflineFileStore,
        codes: SavedCodeStore,
        @ApplicationContext context: Context,
    ): StorageUsageReporter = StorageUsageReporter(
        files = files,
        codes = codes,
        cacheDirs = listOf(
            File(context.cacheDir, "manifest_cache"),
            File(context.cacheDir, "marker_cache"),
        ),
        mediaCacheDir = File(context.cacheDir, "video_cache"),
    )

    @Provides
    @Singleton
    fun provideOfflineContentRepository(
        files: OfflineFileStore,
        downloader: FileDownloader,
        verifier: OfflinePackageVerifier,
        previews: MarkerPreviews,
        manifestLoader: ManifestLoader,
    ): OfflineContentRepository = OfflineContentRepositoryImpl(
        files = files,
        downloader = downloader,
        verifier = verifier,
        previews = previews,
        refreshManifest = { uniqueId ->
            val result = manifestLoader.loadManifest(uniqueId, forceRefresh = true)
            val failure = result.exceptionOrNull() as? ru.neuroimagen.arviewer.data.model.ViewerError.Unavailable
            if (failure?.reason == ru.neuroimagen.arviewer.data.model.ContentUnavailableReason.SUBSCRIPTION_EXPIRED ||
                failure?.reason == ru.neuroimagen.arviewer.data.model.ContentUnavailableReason.CONTENT_NOT_ACTIVE ||
                failure?.reason == ru.neuroimagen.arviewer.data.model.ContentUnavailableReason.NOT_FOUND ||
                result.getOrNull()?.let { verifier.isExpiredOrDeactivated(it) } == true) {
                verifier.revoke(uniqueId)
                null
            } else result.getOrNull()
        },
    )
}
