package ru.neuroimagen.arviewer.di

import android.content.Context
import dagger.Module
import dagger.Provides
import dagger.hilt.InstallIn
import dagger.hilt.android.qualifiers.ApplicationContext
import dagger.hilt.components.SingletonComponent
import okhttp3.OkHttpClient
import ru.neuroimagen.arviewer.data.offline.FullFileDownloader
import ru.neuroimagen.arviewer.data.offline.OfflineContentRepository
import ru.neuroimagen.arviewer.data.offline.OfflineContentRepositoryImpl
import ru.neuroimagen.arviewer.data.offline.OfflineFileStore
import ru.neuroimagen.arviewer.data.offline.SavedCodeStore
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
    fun provideFullFileDownloader(client: OkHttpClient): FullFileDownloader =
        FullFileDownloader(client)

    @Provides
    @Singleton
    fun provideOfflineContentRepository(
        files: OfflineFileStore,
        downloader: FullFileDownloader,
        manifestLoader: ManifestLoader,
    ): OfflineContentRepository = OfflineContentRepositoryImpl(
        files = files,
        downloader = downloader,
        refreshManifest = { uniqueId ->
            manifestLoader.loadManifest(uniqueId, forceRefresh = true).getOrNull()
        },
    )
}
