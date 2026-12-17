@file:OptIn(androidx.media3.common.util.UnstableApi::class)
package ru.neuroimagen.arviewer

import android.Manifest
import android.content.ContentValues
import android.content.Intent
import android.content.pm.PackageManager
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.net.Uri
import android.graphics.Bitmap
import android.opengl.GLSurfaceView
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import android.util.Log
import android.view.MenuItem
import android.view.MotionEvent
import android.view.PixelCopy
import android.widget.PopupMenu
import android.view.ScaleGestureDetector
import android.view.Surface
import android.view.TextureView
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.Button
import android.widget.FrameLayout
import android.widget.ImageButton
import android.widget.TextView
import android.widget.Toast
import androidx.core.view.ViewCompat
import androidx.core.view.forEach
import androidx.core.view.WindowInsetsCompat
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.annotation.OptIn
import androidx.appcompat.app.AppCompatActivity
import androidx.appcompat.view.ContextThemeWrapper
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.VideoSize
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.exoplayer.DefaultLoadControl
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.MediaSource
import androidx.media3.exoplayer.source.ProgressiveMediaSource
import com.google.ar.core.Session
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import ru.neuroimagen.arviewer.ar.ArCoreCheckResult
import ru.neuroimagen.arviewer.ar.ArRenderer
import ru.neuroimagen.arviewer.ar.ArSessionHelper
import ru.neuroimagen.arviewer.ar.ArSessionResult
import ru.neuroimagen.arviewer.ar.RecordableEGLConfigChooser
import ru.neuroimagen.arviewer.data.cache.VideoCache
import ru.neuroimagen.arviewer.data.model.ViewerManifest
import dagger.hilt.android.AndroidEntryPoint
import ru.neuroimagen.arviewer.ui.VPortalViewModel
import ru.neuroimagen.arviewer.util.CrashReporter
import ru.neuroimagen.arviewer.data.offline.OfflineFileStore
import ru.neuroimagen.arviewer.data.offline.PlaybackLeases
import ru.neuroimagen.arviewer.data.offline.AnalyticsEventQueue
import ru.neuroimagen.arviewer.data.offline.QueuedAnalyticsEvent
import java.util.UUID
import ru.neuroimagen.arviewer.recording.ArRecorder
import java.io.File
import java.io.FileInputStream
import java.io.OutputStream
import javax.inject.Inject

/**
 * AR viewer scene: camera, ARCore Augmented Image, video overlay,
 * photo capture, and video recording (with optional microphone audio).
 *
 * Manifest parsing and marker bitmap loading are delegated to [VPortalViewModel].
 * This activity manages the AR session, GL surface, ExoPlayer, and recording.
 *
 * Receives either [EXTRA_MANIFEST_JSON] (pre-loaded) or [EXTRA_UNIQUE_ID] (will load manifest).
 */
@AndroidEntryPoint
class VPortalActivity : AppCompatActivity() {

    private val viewModel: VPortalViewModel by viewModels()

    @Inject
    lateinit var offlineFileStore: OfflineFileStore

    @Inject
    lateinit var playbackLeases: PlaybackLeases

    private var playbackLease: PlaybackLeases.Lease? = null

    private var currentManifest: ViewerManifest? = null

    private fun track(eventType: String) {
        val uniqueId = currentManifest?.uniqueId ?: return
        AnalyticsEventQueue(this).enqueue(
            QueuedAnalyticsEvent(
                eventId = UUID.randomUUID().toString(),
                eventType = eventType,
                uniqueId = uniqueId,
            ),
        )
    }

    private var arSession: Session? = null
    private var exoPlayer: ExoPlayer? = null
    private var floatingVideoPlayer: ExoPlayer? = null
    private var arRenderer: ArRenderer? = null
    private var floatingVideoOverlay: TextureView? = null
    private var arVideoSurface: Surface? = null
    private var floatingVideoAspectRatio = DEFAULT_FLOATING_VIDEO_ASPECT_RATIO
    private var isMarkerTracking = false
    private var hasTrackedMarkerOnce = false
    // User choice for the current viewing session. Floating mode starts muted.
    private var floatingAudioEnabled = false
    private var recordButton: ImageButton? = null
    private var recordQualityButton: TextView? = null
    private var audioButton: ImageButton? = null
    private var recordingIndicator: TextView? = null
    private var recordingTimer: TextView? = null
    private var recordingHandler: Handler? = null
    private var recordingStartMillis = 0L
    private var recordingTimerRunnable: Runnable? = null
    private var currentZoom = 1.0f
    private var scaleDetector: ScaleGestureDetector? = null
    private var activityCreateTime = 0L
    private var availableRecordingConfigs: List<ArRecorder.RecordingConfig> = emptyList()
    private var selectedRecordingConfig: ArRecorder.RecordingConfig = ArRecorder.PRESET_HD_30

    // ── Loading tips ─────────────────────────────────────────────────
    private var tipsHandler: Handler? = null
    private var tipsRunnable: Runnable? = null
    private var currentTipIndex = 0

    // ── Camera permission fallback ───────────────────────────────────

    /**
     * Fallback launcher in case the user revoked camera permission
     * between MainActivity and this activity.
     */
    private val cameraPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) {
            tryStartArFromViewModelState()
        } else {
            Toast.makeText(this, R.string.error_camera_required, Toast.LENGTH_LONG).show()
            finish()
        }
    }

    // ── Lifecycle ────────────────────────────────────────────────────

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        activityCreateTime = System.currentTimeMillis()
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setContentView(R.layout.activity_ar_viewer)
        supportActionBar?.setDisplayHomeAsUpEnabled(true)

        startLoadingTipsCycle()
        observeUiState()

        viewModel.loadFromIntent(
            manifestJson = intent.getStringExtra(EXTRA_MANIFEST_JSON),
            uniqueId = intent.getStringExtra(EXTRA_UNIQUE_ID),
        )
    }

    override fun onResume() {
        super.onResume()
        arSession?.resume()
        exoPlayer?.takeIf { it.playbackState == Player.STATE_READY }?.playWhenReady = true
        applyAudioState()
    }

    override fun onPause() {
        super.onPause()
        stopRecordingIfActive()
        exoPlayer?.playWhenReady = false
        floatingVideoPlayer?.playWhenReady = false
        arSession?.pause()
    }

    override fun onDestroy() {
        stopLoadingTipsCycle()
        stopRecordingTimer()
        trackingPendingRunnable?.let { trackingHandler?.removeCallbacks(it) }
        stopRecordingIfActive()
        hideFloatingVideoOverlay()
        arVideoSurface?.release()
        arVideoSurface = null
        floatingVideoPlayer?.release()
        floatingVideoPlayer = null
        exoPlayer?.release()
        exoPlayer = null
        playbackLease?.close()
        playbackLease = null
        arSession?.close()
        arSession = null
        super.onDestroy()
    }

    override fun onSupportNavigateUp(): Boolean {
        onBackPressedDispatcher.onBackPressed()
        return true
    }

    // ── State observation ────────────────────────────────────────────

    private fun observeUiState() {
        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                viewModel.uiState.collect { state ->
                    when (state) {
                        is VPortalViewModel.UiState.Loading -> { /* tips are cycling */ }
                        is VPortalViewModel.UiState.Ready -> onManifestAndBitmapReady(
                            state.manifest,
                            state.markerBitmap,
                        )
                        is VPortalViewModel.UiState.MarkerLoadFailed -> {
                            Toast.makeText(this@VPortalActivity, R.string.error_marker_not_available, Toast.LENGTH_LONG).show()
                            finish()
                        }
                        is VPortalViewModel.UiState.ManifestLoadFailed -> {
                            Toast.makeText(this@VPortalActivity, R.string.error_unknown, Toast.LENGTH_LONG).show()
                            finish()
                        }
                    }
                }
            }
        }
    }

    // ── Manifest + bitmap ready ──────────────────────────────────────

    /**
     * Called when ViewModel has both manifest and marker bitmap.
     * Checks camera permission before starting AR.
     */
    private fun onManifestAndBitmapReady(manifest: ViewerManifest, bitmap: Bitmap) {
        if (isDestroyed) return
        if (arSession != null) return // AR already started
        Log.d(TAG, "⏱ Manifest+bitmap ready at +${System.currentTimeMillis() - activityCreateTime}ms")

        if (!hasPermission(Manifest.permission.CAMERA)) {
            cameraPermissionLauncher.launch(Manifest.permission.CAMERA)
            return
        }
        startArWithPermission(manifest, bitmap)
    }

    /**
     * Re-read manifest/bitmap from ViewModel state after permission grant.
     */
    private fun tryStartArFromViewModelState() {
        val state = viewModel.uiState.value
        if (state is VPortalViewModel.UiState.Ready) {
            startArWithPermission(state.manifest, state.markerBitmap)
        }
    }

    // ── Loading tips ─────────────────────────────────────────────────

    /**
     * Start cycling through AR tips on the loading screen.
     */
    private fun startLoadingTipsCycle() {
        val tipsArray = resources.getStringArray(R.array.ar_loading_tips)
        val tipTextView = findViewById<TextView>(R.id.text_loading_tip) ?: return
        if (tipsArray.isEmpty()) return

        currentTipIndex = 0
        tipTextView.text = tipsArray[0]

        val handler = Handler(Looper.getMainLooper())
        tipsHandler = handler
        val runnable = object : Runnable {
            override fun run() {
                currentTipIndex = (currentTipIndex + 1) % tipsArray.size
                tipTextView.animate()
                    .alpha(0f)
                    .setDuration(TIP_FADE_DURATION_MS)
                    .withEndAction {
                        tipTextView.text = tipsArray[currentTipIndex]
                        tipTextView.animate()
                            .alpha(1f)
                            .setDuration(TIP_FADE_DURATION_MS)
                            .start()
                    }
                    .start()
                handler.postDelayed(this, TIP_ROTATION_INTERVAL_MS)
            }
        }
        tipsRunnable = runnable
        handler.postDelayed(runnable, TIP_ROTATION_INTERVAL_MS)
    }

    private fun stopLoadingTipsCycle() {
        tipsRunnable?.let { tipsHandler?.removeCallbacks(it) }
        tipsHandler = null
        tipsRunnable = null
    }

    // ── AR scene setup ───────────────────────────────────────────────

    /**
     * Starts AR scene. Call only when camera permission is granted.
     *
     * Uses granular [ArCoreCheckResult] and [ArSessionResult] to provide
     * clear, device-specific error messages instead of generic Toasts.
     *
     * Both ARCore check and session creation run on the **main thread**
     * as required by the ARCore SDK.  The `addImage` call typically takes
     * ~300 ms for a 1024 px marker, which is fast enough to avoid ANR.
     */
    private fun startArWithPermission(manifest: ViewerManifest, bitmap: Bitmap) {
        if (isDestroyed) return

        // ── Step 1: Check & install ARCore (fast, needs Activity) ───
        when (val checkResult = ArSessionHelper.checkAndInstallArCore(this)) {
            is ArCoreCheckResult.Ready -> { /* proceed */ }

            is ArCoreCheckResult.DeviceNotSupported -> {
                showArError(getString(R.string.error_device_not_supported), showDeviceListButton = true)
                return
            }
            is ArCoreCheckResult.InstallRequested -> {
                showArError(getString(R.string.error_arcore_install_requested))
                return
            }
            is ArCoreCheckResult.UserDeclinedInstall -> {
                showArError(getString(R.string.error_arcore_user_declined))
                return
            }
            is ArCoreCheckResult.SdkTooOld -> {
                showArError(getString(R.string.error_arcore_sdk_too_old))
                return
            }
            is ArCoreCheckResult.Unknown -> {
                showArError(getString(R.string.error_arcore_session))
                return
            }
        }

        if (isDestroyed) return

        // ── Step 2: Create session on main thread (ARCore requirement) ──
        val sessionResult = ArSessionHelper.createSession(this, bitmap, manifest)

        if (isDestroyed) return

        val session = when (sessionResult) {
            is ArSessionResult.Success -> sessionResult.session
            is ArSessionResult.DeviceNotCompatible -> {
                showArError(getString(R.string.error_device_not_supported), showDeviceListButton = true)
                return
            }
            is ArSessionResult.ArCoreNotInstalled -> {
                showArError(getString(R.string.error_arcore_install_requested))
                return
            }
            is ArSessionResult.UserDeclined -> {
                showArError(getString(R.string.error_arcore_user_declined))
                return
            }
            is ArSessionResult.SdkTooOld -> {
                showArError(getString(R.string.error_arcore_sdk_too_old))
                return
            }
            is ArSessionResult.ImageQualityInsufficient -> {
                showArError(getString(R.string.error_marker_quality))
                return
            }
            is ArSessionResult.Failed -> {
                Log.e(TAG, "AR session failed: ${sessionResult.message}")
                showArError(getString(R.string.error_arcore_session))
                return
            }
        }

        arSession = session
        Log.d(TAG, "⏱ AR session ready at +${System.currentTimeMillis() - activityCreateTime}ms — loading complete")

        stopLoadingTipsCycle()

        setupArScene(session, manifest)
    }

    /**
     * Initialise GL surface, renderer, and UI controls after a successful
     * ARCore session creation.  Must be called on the main thread.
     */
    private fun setupArScene(session: Session, manifest: ViewerManifest) {
        currentManifest = manifest
        // Hold the generation we are about to play: a concurrent update from
        // the gallery must not delete the files under the running player.
        playbackLease?.close()
        playbackLease = playbackLeases.acquire(manifest.uniqueId, manifest.localGeneration)
        floatingVideoAspectRatio = resolveVideoAspectRatio(manifest)
        val renderer = ArRenderer(
            appContext = applicationContext,
            session = session,
            manifest = manifest,
            onVideoSurfaceReady = { surface -> prepareVideoPlayer(surface, manifest) },
            onMarkerTrackingChanged = { isTracking -> onMarkerTrackingChanged(isTracking) },
            onRecordingConfigFallback = { fallback -> onRecordingConfigFallback(fallback) },
            getDisplayRotation = {
                @Suppress("DEPRECATION")
                windowManager.defaultDisplay.rotation
            },
        )
        arRenderer = renderer

        scaleDetector = ScaleGestureDetector(
            this,
            object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
                override fun onScale(detector: ScaleGestureDetector): Boolean {
                    currentZoom *= detector.scaleFactor
                    currentZoom = currentZoom.coerceIn(MIN_ZOOM, MAX_ZOOM)
                    arRenderer?.setZoomLevel(currentZoom)
                    return true
                }
            }
        )

        val root = layoutInflater.inflate(R.layout.activity_ar_viewer_gl, null)
        val glView = root.findViewById<GLSurfaceView>(R.id.ar_gl_surface).apply {
            setEGLContextClientVersion(2)
            setEGLConfigChooser(RecordableEGLConfigChooser())
            preserveEGLContextOnPause = true
            setRenderer(renderer)
            setOnTouchListener { _, event -> onGlSurfaceTouch(event) }
        }
        floatingVideoOverlay = root.findViewById<TextureView>(R.id.floating_video_overlay).apply {
            surfaceTextureListener = object : TextureView.SurfaceTextureListener {
                override fun onSurfaceTextureAvailable(surface: android.graphics.SurfaceTexture, width: Int, height: Int) {
                    if (hasTrackedMarkerOnce && !isMarkerTracking) {
                        showFloatingVideoOverlay()
                    }
                }

                override fun onSurfaceTextureSizeChanged(surface: android.graphics.SurfaceTexture, width: Int, height: Int) = Unit

                override fun onSurfaceTextureDestroyed(surface: android.graphics.SurfaceTexture): Boolean = true

                override fun onSurfaceTextureUpdated(surface: android.graphics.SurfaceTexture) = Unit
            }
        }
        root.findViewById<ImageButton>(R.id.button_ar_back).setOnClickListener {
            stopAllVideoPlayback()
            finish()
        }
        root.findViewById<ImageButton>(R.id.button_capture_photo).setOnClickListener {
            capturePhoto(glView)
        }
        recordButton = root.findViewById<ImageButton>(R.id.button_record_video).apply {
            setOnClickListener { toggleRecording() }
        }
        recordQualityButton = root.findViewById<TextView>(R.id.button_record_quality).apply {
            setOnClickListener { showRecordingQualityMenu(this) }
        }
        audioButton = root.findViewById<ImageButton>(R.id.button_audio).apply {
            setOnClickListener {
                floatingAudioEnabled = !floatingAudioEnabled
                if (floatingAudioEnabled) track("floating_audio_enabled")
                updateAudioButtonIcon()
                applyAudioState()
            }
        }
        recordingIndicator = root.findViewById(R.id.text_recording_indicator)
        recordingTimer = root.findViewById(R.id.text_recording_timer)

        // Respect system/navigation bars and display cutouts on small screens.
        val bottomBar = root.findViewById<View>(R.id.ar_bottom_bar)
        ViewCompat.setOnApplyWindowInsetsListener(bottomBar) { view, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            view.setPadding(
                view.paddingStart,
                view.paddingTop,
                view.paddingEnd,
                bars.bottom + (8 * resources.displayMetrics.density).toInt(),
            )
            insets
        }
        initRecordingQuality()
        setContentView(root)
    }

    // ── Photo capture ────────────────────────────────────────────────

    private fun capturePhoto(glView: GLSurfaceView) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) {
            Toast.makeText(this, R.string.photo_save_failed, Toast.LENGTH_SHORT).show()
            return
        }
        val bitmap = Bitmap.createBitmap(glView.width, glView.height, Bitmap.Config.ARGB_8888)
        PixelCopy.request(glView, bitmap, { result ->
            runOnUiThread {
                if (result == PixelCopy.SUCCESS) {
                    if (saveBitmapToMediaStore(bitmap)) {
                        Toast.makeText(this, R.string.photo_saved, Toast.LENGTH_SHORT).show()
                    } else {
                        Toast.makeText(this, R.string.photo_save_failed, Toast.LENGTH_SHORT).show()
                    }
                } else {
                    Toast.makeText(this, R.string.photo_save_failed, Toast.LENGTH_SHORT).show()
                }
                bitmap.recycle()
            }
        }, Handler(Looper.getMainLooper()))
    }

    /**
     * Save bitmap to device gallery via MediaStore.
     */
    private fun saveBitmapToMediaStore(bitmap: Bitmap): Boolean {
        return try {
            val filename = "AR_${System.currentTimeMillis()}.jpg"
            val contentValues = ContentValues().apply {
                put(MediaStore.MediaColumns.DISPLAY_NAME, filename)
                put(MediaStore.MediaColumns.MIME_TYPE, "image/jpeg")
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    put(MediaStore.Images.Media.RELATIVE_PATH, "Pictures/AR Viewer")
                }
            }
            val uri = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                contentResolver.insert(
                    MediaStore.Images.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY),
                    contentValues
                )
            } else {
                @Suppress("DEPRECATION")
                contentResolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, contentValues)
            } ?: return false
            contentResolver.openOutputStream(uri)?.use { out: OutputStream ->
                bitmap.compress(Bitmap.CompressFormat.JPEG, 90, out)
            }
            true
        } catch (e: Exception) {
            Log.e(TAG, "Failed to save photo to MediaStore", e)
            false
        }
    }

    // ── Video recording ──────────────────────────────────────────────

    /**
     * Toggle recording on/off. Uses microphone audio if permission was granted.
     */
    private fun toggleRecording() {
        val renderer = arRenderer ?: return
        if (renderer.isRecording) {
            stopRecordingIfActive()
        } else {
            val enableAudio = hasPermission(Manifest.permission.RECORD_AUDIO)
            doStartRecording(renderer, enableAudio)
        }
    }

    private fun doStartRecording(renderer: ArRenderer, enableAudio: Boolean) {
        val tempFile = File(cacheDir, "ar_record_${System.currentTimeMillis()}.mp4")
        recordButton?.contentDescription = getString(R.string.stop_recording)
        recordQualityButton?.isEnabled = false
        recordQualityButton?.alpha = 0.7f
        recordingIndicator?.visibility = View.VISIBLE
        recordingTimer?.visibility = View.VISIBLE
        recordingStartMillis = System.currentTimeMillis()
        startRecordingTimer()
        renderer.startRecording(tempFile, selectedRecordingConfig, enableAudio) { outputPath ->
            stopRecordingTimer()
            recordButton?.contentDescription = getString(R.string.record_video)
            updateRecordingQualityButton()
            recordingIndicator?.visibility = View.GONE
            recordingTimer?.visibility = View.GONE
            if (outputPath != null) {
                track("recording_completed")
                saveVideoToGallery(File(outputPath))
            } else {
                Toast.makeText(this, R.string.video_save_failed, Toast.LENGTH_SHORT).show()
            }
        }
    }

    private fun startRecordingTimer() {
        val handler = Handler(mainLooper).also { recordingHandler = it }
        val runnable = object : Runnable {
            override fun run() {
                val seconds = (System.currentTimeMillis() - recordingStartMillis) / 1000
                recordingTimer?.text = String.format("%02d:%02d", seconds / 60, seconds % 60)
                handler.postDelayed(this, 1000)
            }
        }
        recordingTimerRunnable = runnable
        handler.post(runnable)
    }

    private fun stopRecordingTimer() {
        recordingTimerRunnable?.let { recordingHandler?.removeCallbacks(it) }
        recordingTimerRunnable = null
        recordingHandler = null
    }

    private fun stopRecordingIfActive() {
        val renderer = arRenderer ?: return
        if (renderer.isRecording) {
            renderer.stopRecording()
        }
    }

    /**
     * Copy the recorded MP4 from cache to the device gallery via MediaStore.
     */
    private fun saveVideoToGallery(sourceFile: File) {
        lifecycleScope.launch {
            val saved = withContext(Dispatchers.IO) {
                try {
                    val filename = "AR_${System.currentTimeMillis()}.mp4"
                    val contentValues = ContentValues().apply {
                        put(MediaStore.MediaColumns.DISPLAY_NAME, filename)
                        put(MediaStore.MediaColumns.MIME_TYPE, "video/mp4")
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                            put(MediaStore.Video.Media.RELATIVE_PATH, "Movies/AR Viewer")
                            put(MediaStore.Video.Media.IS_PENDING, 1)
                        }
                    }
                    val uri = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                        contentResolver.insert(
                            MediaStore.Video.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY),
                            contentValues
                        )
                    } else {
                        @Suppress("DEPRECATION")
                        contentResolver.insert(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, contentValues)
                    } ?: return@withContext false

                    contentResolver.openOutputStream(uri)?.use { out ->
                        FileInputStream(sourceFile).use { input ->
                            input.copyTo(out, bufferSize = 8192)
                        }
                    }

                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                        val update = ContentValues().apply {
                            put(MediaStore.Video.Media.IS_PENDING, 0)
                        }
                        contentResolver.update(uri, update, null, null)
                    }
                    sourceFile.delete()
                    true
                } catch (e: Exception) {
                    Log.e(TAG, "Failed to save video to gallery", e)
                    false
                }
            }
            if (saved) {
                Toast.makeText(this@VPortalActivity, R.string.video_saved, Toast.LENGTH_SHORT).show()
            } else {
                Toast.makeText(this@VPortalActivity, R.string.video_save_failed, Toast.LENGTH_SHORT).show()
            }
        }
    }

    // ── Video player ─────────────────────────────────────────────────

    /**
     * Prepare Media3 player but do NOT start playback.
     * Video will begin playing when the marker is first recognized.
     *
     * Uses a stable cache key based on [ViewerManifest.uniqueId] and
     * [ViewerManifestVideo.id] so that the video remains cached even when
     * Yandex Disk generates a different temporary download URL each time.
     */
    @OptIn(UnstableApi::class)
    private fun prepareVideoPlayer(surface: Surface, manifest: ViewerManifest) {
        exoPlayer?.release()
        floatingVideoPlayer?.release()
        arVideoSurface?.release()
        arVideoSurface = surface

        val player = ExoPlayer.Builder(this)
            .setLoadControl(
                DefaultLoadControl.Builder()
                    .setBufferDurationsMs(
                        /* minBufferMs = */ 15_000,
                        /* maxBufferMs = */ 60_000,
                        /* bufferForPlaybackMs = */ 2_500,
                        /* bufferForPlaybackAfterRebufferMs = */ 5_000,
                    )
                    .build()
            )
            .build()
        exoPlayer = player

        player.repeatMode = Player.REPEAT_MODE_ALL
        player.addListener(object : Player.Listener {
            override fun onVideoSizeChanged(videoSize: VideoSize) {
                updateFloatingVideoAspectRatio(videoSize)
            }

            override fun onPlaybackStateChanged(playbackState: Int) {
                val stateName = when (playbackState) {
                    Player.STATE_IDLE -> "IDLE"
                    Player.STATE_BUFFERING -> "BUFFERING"
                    Player.STATE_READY -> "READY"
                    Player.STATE_ENDED -> "ENDED"
                    else -> "UNKNOWN($playbackState)"
                }
                Log.d(TAG, "Media3 player state: $stateName")
                arRenderer?.setVideoReady(playbackState == Player.STATE_READY)
            }

            override fun onPlayerError(error: PlaybackException) {
                track("video_playback_failed")
                Log.e(TAG, "Media3 player error: ${error.errorCodeName}", error)
                CrashReporter.log("Media3 player error: ${error.errorCodeName}")
                CrashReporter.recordException(error)
                runOnUiThread {
                    Toast.makeText(
                        this@VPortalActivity,
                        getString(R.string.error_video_playback),
                        Toast.LENGTH_LONG
                    ).show()
                }
            }
        })

        val videoUrl = manifest.video.videoUrl
        player.setMediaSource(buildVideoMediaSource(manifest))
        player.setVideoSurface(surface)
        player.volume = 0f
        player.prepare()
        player.playWhenReady = false

        floatingVideoPlayer = ExoPlayer.Builder(this).build().apply {
            repeatMode = Player.REPEAT_MODE_ALL
            volume = 0f
            addListener(object : Player.Listener {
                override fun onVideoSizeChanged(videoSize: VideoSize) {
                    updateFloatingVideoAspectRatio(videoSize)
                }
            })
            setMediaSource(buildVideoMediaSource(manifest))
            floatingVideoOverlay?.takeIf { it.isAvailable }?.let { setVideoTextureView(it) }
            prepare()
            playWhenReady = false
        }
        Log.d(TAG, "Video player prepared (source: ${if (videoUrl.startsWith("asset://")) "asset" else "cache"}, waiting for marker)")
    }

    private fun buildVideoMediaSource(manifest: ViewerManifest): MediaSource {
        val videoUrl = manifest.video.videoUrl
        // A verified, fully downloaded file wins over the network cache. This
        // is what makes playback work after the internet is disconnected.
        val localVideo = offlineFileStore.videoFile(manifest.uniqueId, manifest.video.videoRevision)
            .takeIf {
                it.exists() && OfflineFileStore.matches(
                    it,
                    manifest.video.videoSizeBytes,
                    manifest.video.videoChecksum,
                )
            }
        if (localVideo != null) {
            track("offline_playback_started")
            val localItem = MediaItem.Builder().setUri(android.net.Uri.fromFile(localVideo)).build()
            return ProgressiveMediaSource.Factory(DefaultDataSource.Factory(this))
                .createMediaSource(localItem)
        }

        val assetUri = when {
            videoUrl.startsWith("asset://") -> {
                val path = videoUrl.removePrefix("asset://").trimStart('/')
                android.net.Uri.parse("asset:///$path")
            }
            else -> android.net.Uri.parse(videoUrl)
        }

        val mediaItem = if (videoUrl.startsWith("asset://")) {
            MediaItem.Builder().setUri(assetUri).build()
        } else {
            MediaItem.Builder()
                .setUri(assetUri)
                .setCustomCacheKey("${manifest.uniqueId}_video_${manifest.video.id}")
                .build()
        }

        val dataSourceFactory = if (videoUrl.startsWith("asset://")) {
            DefaultDataSource.Factory(this)
        } else {
            VideoCache.getDataSourceFactory(this)
        }
        return ProgressiveMediaSource.Factory(dataSourceFactory)
            .createMediaSource(mediaItem)
    }

    /**
     * Called from ArRenderer when marker tracking starts or stops.
     * Keeps playback running across tracking loss so renderer can switch
     * between marker-attached and floating screen-centered modes.
     */
    private fun onMarkerTrackingChanged(isTracking: Boolean) {
        // Hysteresis: unstable tracking must not flicker the overlay/audio.
        trackingPendingRunnable?.let { trackingHandler?.removeCallbacks(it) }
        val runnable = Runnable { applyMarkerTracking(isTracking) }
        trackingPendingRunnable = runnable
        trackingHandler = Handler(mainLooper)
        trackingHandler?.postDelayed(runnable, 250L)
    }

    private var trackingHandler: Handler? = null
    private var trackingPendingRunnable: Runnable? = null

    private fun applyMarkerTracking(isTracking: Boolean) {
        val player = exoPlayer ?: return
        isMarkerTracking = isTracking
        if (isTracking) {
            if (!hasTrackedMarkerOnce) track("marker_detected")
            else track("marker_tracking_recovered")
            hasTrackedMarkerOnce = true
            hideFloatingVideoOverlay()
            arVideoSurface?.let { player.setVideoSurface(it) }
            applyAudioState()
            player.playWhenReady = true
            Log.d(TAG, "Marker tracked — video playing, unmuted")
        } else {
            if (!hasTrackedMarkerOnce) {
                return
            }
            track("marker_tracking_lost")
            showFloatingVideoOverlay()
            applyAudioState()
            player.playWhenReady = true
            Log.d(TAG, "Marker lost — video continues muted in floating mode")
        }
    }

    private fun showFloatingVideoOverlay() {
        val mainPlayer = exoPlayer ?: return
        val overlayPlayer = floatingVideoPlayer ?: return
        val overlay = floatingVideoOverlay ?: return
        updateFloatingVideoOverlaySize(overlay)
        overlay.visibility = View.VISIBLE
        if (!overlay.isAvailable) return
        overlayPlayer.setVideoTextureView(overlay)
        overlayPlayer.seekTo(mainPlayer.currentPosition)
        overlayPlayer.playWhenReady = true
        track("floating_mode_entered")
        audioButton?.visibility = View.VISIBLE
        updateAudioButtonIcon()
        applyAudioState()
    }

    private fun hideFloatingVideoOverlay() {
        floatingVideoPlayer?.apply {
            exoPlayer?.seekTo(currentPosition)
            playWhenReady = false
        }
        floatingVideoOverlay?.visibility = View.GONE
        audioButton?.visibility = View.GONE
        applyAudioState()
    }

    /** Exactly one player may be audible; the floating choice persists in-session. */
    private fun applyAudioState() {
        val floatingVisible = floatingVideoOverlay?.visibility == View.VISIBLE
        exoPlayer?.volume = if (floatingVisible) 0f else 1f
        floatingVideoPlayer?.volume = if (floatingVisible && floatingAudioEnabled) 1f else 0f
    }

    private fun updateAudioButtonIcon() {
        val button = audioButton ?: return
        button.setImageResource(
            if (floatingAudioEnabled) R.drawable.ic_volume_on else R.drawable.ic_volume_off,
        )
        button.contentDescription = getString(
            if (floatingAudioEnabled) R.string.audio_disable else R.string.audio_enable,
        )
    }

    private fun resolveVideoAspectRatio(manifest: ViewerManifest): Float {
        val width = manifest.video.width ?: 0
        val height = manifest.video.height ?: 0
        if (width > 0 && height > 0) {
            return width.toFloat() / height.toFloat()
        }
        return DEFAULT_FLOATING_VIDEO_ASPECT_RATIO
    }

    private fun updateFloatingVideoAspectRatio(videoSize: VideoSize) {
        if (videoSize.width <= 0 || videoSize.height <= 0) return
        val pixelRatio = videoSize.pixelWidthHeightRatio.takeIf { it > 0f } ?: 1f
        val aspectRatio = (videoSize.width.toFloat() * pixelRatio) / videoSize.height.toFloat()
        floatingVideoAspectRatio = aspectRatio
        floatingVideoOverlay?.takeIf { it.visibility == View.VISIBLE }?.let { overlay ->
            updateFloatingVideoOverlaySize(overlay)
        }
    }

    private fun updateFloatingVideoOverlaySize(overlay: TextureView) {
        val root = overlay.parent as? View ?: return
        val availableWidth = root.width.takeIf { it > 0 } ?: resources.displayMetrics.widthPixels
        val availableHeight = root.height.takeIf { it > 0 } ?: resources.displayMetrics.heightPixels
        val horizontalMargin = (availableWidth * FLOATING_VIDEO_HORIZONTAL_MARGIN_RATIO).toInt()
        val verticalMargin = (availableHeight * FLOATING_VIDEO_VERTICAL_MARGIN_RATIO).toInt()
        val maxWidth = (availableWidth - horizontalMargin * 2).coerceAtLeast(MIN_FLOATING_VIDEO_EDGE_PX)
        val maxHeight = (availableHeight - verticalMargin * 2).coerceAtLeast(MIN_FLOATING_VIDEO_EDGE_PX)
        val aspectRatio = floatingVideoAspectRatio.coerceIn(
            MIN_FLOATING_VIDEO_ASPECT_RATIO,
            MAX_FLOATING_VIDEO_ASPECT_RATIO,
        )

        var targetWidth = maxWidth
        var targetHeight = (targetWidth / aspectRatio).toInt()
        if (targetHeight > maxHeight) {
            targetHeight = maxHeight
            targetWidth = (targetHeight * aspectRatio).toInt()
        }

        val params = (overlay.layoutParams as? FrameLayout.LayoutParams)
            ?: FrameLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT)
        if (params.width == targetWidth && params.height == targetHeight) return
        params.width = targetWidth
        params.height = targetHeight
        params.gravity = android.view.Gravity.CENTER
        overlay.layoutParams = params
    }

    private fun stopAllVideoPlayback() {
        exoPlayer?.apply {
            volume = 0f
            playWhenReady = false
            pause()
        }
        floatingVideoPlayer?.apply {
            volume = 0f
            playWhenReady = false
            pause()
        }
    }

    // ── Utilities ────────────────────────────────────────────────────

    private fun hasPermission(permission: String): Boolean =
        ContextCompat.checkSelfPermission(this, permission) == PackageManager.PERMISSION_GRANTED

    private fun initRecordingQuality() {
        val maxSupportedFps = minOf(detectMaxBackCameraFps(), arSession?.cameraConfig?.fpsRange?.upper ?: 30)
        availableRecordingConfigs = buildSupportedConfigs(maxSupportedFps)
        if (availableRecordingConfigs.isEmpty()) {
            recordButton?.isEnabled = false
            recordQualityButton?.setText(R.string.record_quality_unavailable)
            recordQualityButton?.isEnabled = false
            return
        }
        val preferredDefault = if (maxSupportedFps >= 60) ArRecorder.PRESET_FHD_60 else ArRecorder.PRESET_FHD_30
        val stored = getSharedPreferences(PREFS_RECORDING, MODE_PRIVATE).getString(
            PREF_RECORDING_QUALITY,
            preferredDefault.key
        )
        selectedRecordingConfig = availableRecordingConfigs.firstOrNull { it.key == stored }
            ?: availableRecordingConfigs.last()
        if (selectedRecordingConfig.key != stored) {
            // A stored 60 FPS choice on a 30 FPS device must not be restored again.
            getSharedPreferences(PREFS_RECORDING, MODE_PRIVATE)
                .edit()
                .putString(PREF_RECORDING_QUALITY, selectedRecordingConfig.key)
                .apply()
        }

        if (stored == ArRecorder.PRESET_FHD_60.key && maxSupportedFps < 60) {
            Toast.makeText(
                this,
                getString(R.string.record_quality_unsupported_fallback, qualityLabel(selectedRecordingConfig)),
                Toast.LENGTH_SHORT
            ).show()
        }
        updateRecordingQualityButton()
    }

    private fun buildSupportedConfigs(maxFps: Int): List<ArRecorder.RecordingConfig> {
        val configs = mutableListOf(
            ArRecorder.PRESET_HD_30,
            ArRecorder.PRESET_FHD_30
        )
        if (maxFps >= 60) {
            configs.add(ArRecorder.PRESET_FHD_60)
        }
        val metrics = resources.displayMetrics
        return configs.filter { config ->
            val scale = minOf(1f, config.maxLongEdge.toFloat() / maxOf(metrics.widthPixels, metrics.heightPixels))
            val width = ((metrics.widthPixels * scale).toInt() / 2) * 2
            val height = ((metrics.heightPixels * scale).toInt() / 2) * 2
            runCatching {
                android.media.MediaCodecList(android.media.MediaCodecList.REGULAR_CODECS).codecInfos.any { codec ->
                    codec.isEncoder && codec.supportedTypes.any { it.equals("video/avc", true) } &&
                        runCatching {
                            val capabilities = codec.getCapabilitiesForType("video/avc")
                            capabilities.colorFormats.contains(android.media.MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface) &&
                                capabilities.videoCapabilities.areSizeAndRateSupported(width, height, config.frameRate.toDouble()) &&
                                capabilities.videoCapabilities.bitrateRange.contains(config.videoBitRate)
                        }.getOrDefault(false)
                }
            }.getOrDefault(false)
        }
    }

    private fun detectMaxBackCameraFps(): Int {
        return try {
            val cameraManager = getSystemService(CameraManager::class.java) ?: return 30
            var maxFps = 30
            for (cameraId in cameraManager.cameraIdList) {
                val chars = cameraManager.getCameraCharacteristics(cameraId)
                val lensFacing = chars.get(CameraCharacteristics.LENS_FACING)
                if (lensFacing != CameraCharacteristics.LENS_FACING_BACK) continue
                val ranges = chars.get(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES) ?: continue
                for (range in ranges) {
                    if (range.upper > maxFps) {
                        maxFps = range.upper
                    }
                }
            }
            maxFps
        } catch (e: Exception) {
            Log.w(TAG, "Failed to detect camera FPS capabilities", e)
            30
        }
    }

    /** Compact popup listing only modes this device can actually record. */
    private fun showRecordingQualityMenu(anchor: View) {
        if (arRenderer?.isRecording == true || availableRecordingConfigs.isEmpty()) return
        val themedContext = ContextThemeWrapper(this, R.style.Theme_VPortal_RecordingQualityMenu)
        val popup = PopupMenu(themedContext, anchor).apply {
            menuInflater.inflate(R.menu.menu_record_quality, menu)
            menu.setGroupCheckable(0, true, true)
        }
        val supported = availableRecordingConfigs.map { it.key }.toSet()
        popup.menu.forEach { item: MenuItem ->
            item.isVisible = item.itemId.menuKey() in supported
            item.isChecked = item.itemId.menuKey() == selectedRecordingConfig.key
        }
        popup.setOnMenuItemClickListener { item ->
            val config = availableRecordingConfigs.firstOrNull { it.key == item.itemId.menuKey() }
            if (config == null || arRenderer?.isRecording == true) {
                return@setOnMenuItemClickListener false
            }
            selectRecordingQuality(config)
            true
        }
        popup.show()
    }

    private fun Int.menuKey(): String = when (this) {
        R.id.menu_quality_hd30 -> ArRecorder.PRESET_HD_30.key
        R.id.menu_quality_fhd30 -> ArRecorder.PRESET_FHD_30.key
        R.id.menu_quality_fhd60 -> ArRecorder.PRESET_FHD_60.key
        else -> ""
    }

    /** Single write path for the user choice, fallback and restored default. */
    private fun selectRecordingQuality(config: ArRecorder.RecordingConfig) {
        selectedRecordingConfig = config
        getSharedPreferences(PREFS_RECORDING, MODE_PRIVATE)
            .edit()
            .putString(PREF_RECORDING_QUALITY, config.key)
            .apply()
        updateRecordingQualityButton()
        Toast.makeText(
            this,
            getString(R.string.record_quality_changed, qualityLabel(config)),
            Toast.LENGTH_SHORT,
        ).show()
    }

    private fun qualityLabel(config: ArRecorder.RecordingConfig): String {
        val labelRes = when (config.key) {
            ArRecorder.PRESET_HD_30.key -> R.string.record_quality_hd30
            ArRecorder.PRESET_FHD_30.key -> R.string.record_quality_fhd30
            ArRecorder.PRESET_FHD_60.key -> R.string.record_quality_fhd60
            else -> R.string.record_quality_hd30
        }
        return getString(labelRes)
    }

    private fun updateRecordingQualityButton() {
        val label = qualityLabel(selectedRecordingConfig)
        recordQualityButton?.apply {
            text = label
            contentDescription = label
            isEnabled = availableRecordingConfigs.size > 1 && arRenderer?.isRecording != true
            alpha = if (isEnabled) 1f else 0.7f
        }
    }

    private fun onRecordingConfigFallback(fallback: ArRecorder.RecordingConfig) {
        selectedRecordingConfig = fallback
        getSharedPreferences(PREFS_RECORDING, MODE_PRIVATE)
            .edit()
            .putString(PREF_RECORDING_QUALITY, fallback.key)
            .apply()
        updateRecordingQualityButton()
        Toast.makeText(
            this,
            getString(R.string.record_quality_unsupported_fallback, qualityLabel(fallback)),
            Toast.LENGTH_SHORT
        ).show()
    }

    @Suppress("ClickableViewAccessibility")
    private fun onGlSurfaceTouch(event: MotionEvent): Boolean {
        scaleDetector?.onTouchEvent(event)
        return true
    }

    // ── Error UI ───────────────────────────────────────────────────

    /**
     * Show a full-screen error message with a "Back" button instead of
     * a transient Toast.  The user can read the message at their own pace.
     */
    private fun showArError(message: String, showDeviceListButton: Boolean = false) {
        CrashReporter.log("AR error displayed: $message")
        stopLoadingTipsCycle()
        val errorView = layoutInflater.inflate(R.layout.layout_ar_error, null)
        errorView.findViewById<TextView>(R.id.text_ar_error).text = message
        errorView.findViewById<Button>(R.id.button_ar_error_back).setOnClickListener { finish() }
        val deviceListButton = errorView.findViewById<Button>(R.id.button_ar_error_device_list)
        if (showDeviceListButton) {
            deviceListButton.visibility = View.VISIBLE
            deviceListButton.setOnClickListener {
                startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://developers.google.com/ar/devices")))
            }
        }
        setContentView(errorView)
    }

    companion object {
        private const val TAG = "VPortalActivity"
        const val EXTRA_MANIFEST_JSON = "manifest_json"
        const val EXTRA_UNIQUE_ID = "unique_id"
        private const val MIN_ZOOM = 1.0f
        private const val MAX_ZOOM = 5.0f
        private const val DEFAULT_FLOATING_VIDEO_ASPECT_RATIO = 9f / 16f
        private const val MIN_FLOATING_VIDEO_ASPECT_RATIO = 0.35f
        private const val MAX_FLOATING_VIDEO_ASPECT_RATIO = 2.4f
        private const val FLOATING_VIDEO_HORIZONTAL_MARGIN_RATIO = 0.08f
        private const val FLOATING_VIDEO_VERTICAL_MARGIN_RATIO = 0.10f
        private const val MIN_FLOATING_VIDEO_EDGE_PX = 120
        private const val TIP_ROTATION_INTERVAL_MS = 3_000L
        private const val TIP_FADE_DURATION_MS = 300L
        private const val PREFS_RECORDING = "recording_settings"
        private const val PREF_RECORDING_QUALITY = "recording_quality"
    }
}
