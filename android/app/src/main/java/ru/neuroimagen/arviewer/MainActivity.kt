package ru.neuroimagen.arviewer

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.util.Log
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen
import androidx.core.text.HtmlCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import com.google.android.gms.tasks.Tasks
import com.google.mlkit.vision.barcode.BarcodeScannerOptions
import com.google.mlkit.vision.barcode.BarcodeScanning
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.common.InputImage
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.Job
import kotlinx.coroutines.withContext
import com.google.gson.Gson
import ru.neuroimagen.arviewer.data.model.ViewerManifest
import ru.neuroimagen.arviewer.data.offline.OfflineContentRepository
import ru.neuroimagen.arviewer.data.offline.SavedCode
import ru.neuroimagen.arviewer.data.offline.SavedCodeStore
import javax.inject.Inject
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import com.google.ar.core.ArCoreApk
import ru.neuroimagen.arviewer.data.model.ArCoreCheckState
import ru.neuroimagen.arviewer.data.model.DeviceDiagnosticPayload
import ru.neuroimagen.arviewer.data.offline.DeviceDiagnosticQueue
import ru.neuroimagen.arviewer.data.offline.DeviceDiagnosticWorker
import ru.neuroimagen.arviewer.data.offline.DownloadStage
import ru.neuroimagen.arviewer.data.offline.AnalyticsEventQueue
import ru.neuroimagen.arviewer.data.offline.AnalyticsEventWorker
import ru.neuroimagen.arviewer.data.offline.QueuedAnalyticsEvent
import java.util.UUID
import java.util.concurrent.TimeUnit
import ru.neuroimagen.arviewer.ar.ArSessionHelper
import ru.neuroimagen.arviewer.databinding.ActivityMainBinding
import ru.neuroimagen.arviewer.databinding.DialogInfoOverlayBinding
import ru.neuroimagen.arviewer.ui.MainViewModel
import ru.neuroimagen.arviewer.ui.ViewerErrorMessages
import dagger.hilt.android.AndroidEntryPoint
import ru.neuroimagen.arviewer.util.UniqueIdParser
import android.text.method.LinkMovementMethod

/**
 * Main screen: QR scanning (primary action), QR from gallery, and manual unique_id input.
 * Requests all required permissions (camera, microphone) at startup.
 *
 * Also serves as the LAUNCHER activity with SplashScreen API (replaces SplashActivity).
 * Business logic (manifest loading, retry) is delegated to [MainViewModel].
 */
@AndroidEntryPoint
class MainActivity : AppCompatActivity() {

    private lateinit var binding: ActivityMainBinding
    private val viewModel: MainViewModel by viewModels()

    private var handledNavEventId: Long = -1L
    private var imageScanJob: Job? = null

    private fun cancelPreparation() {
        imageScanJob?.cancel()
        viewModel.cancelPreparation()
    }

    // ── Permission request at startup ────────────────────────────────

    private val permissionsLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { results ->
        val cameraGranted = results[Manifest.permission.CAMERA] == true
        if (!cameraGranted) {
            Toast.makeText(this, R.string.error_camera_required, Toast.LENGTH_LONG).show()
        }
    }

    private val qrScannerLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        if (result.resultCode == RESULT_OK) {
            val uniqueId = result.data?.getStringExtra(QrScannerActivity.EXTRA_UNIQUE_ID)
            if (!uniqueId.isNullOrBlank()) {
                submitResolvedUniqueId(uniqueId, fromQrScan = true)
            }
        }
    }

    /**
     * Pick an image from gallery to decode a QR code from it.
     */
    private val pickImageLauncher = registerForActivityResult(
        ActivityResultContracts.GetContent()
    ) { uri ->
        uri?.let { decodeQrFromImage(it) }
    }

    // ── Lifecycle ────────────────────────────────────────────────────

    override fun onCreate(savedInstanceState: Bundle?) {
        installSplashScreen()
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        binding = ActivityMainBinding.inflate(layoutInflater)
        setContentView(binding.root)
        applySystemInsets()
        handledNavEventId = savedInstanceState?.getLong(KEY_NAV_EVENT_ID, -1L) ?: -1L
        binding.buttonCancelPrepare.setOnClickListener { cancelPreparation() }
        binding.buttonErrorBack.setOnClickListener { returnFromPreparation() }
        binding.buttonErrorHome.setOnClickListener { cancelPreparation() }
        binding.buttonErrorMyCodes.setOnClickListener {
            cancelPreparation()
            startActivity(Intent(this, SavedCodesActivity::class.java))
        }

        binding.buttonScanQr.setOnClickListener { openQrScanner() }
        binding.buttonTryDemo.setOnClickListener { openDemoMode() }
        binding.buttonSavedCodes.setOnClickListener {
            startActivity(Intent(this, SavedCodesActivity::class.java))
        }
        binding.buttonOpenFromFile.setOnClickListener { pickImageLauncher.launch("image/*") }
        binding.buttonHowItWorks.setOnClickListener {
            showInfoDialog(R.string.dialog_how_to_use_title, R.string.dialog_how_to_use_body)
        }
        binding.buttonCheckArSupport.setOnClickListener { openArCorePlayStore() }
        binding.buttonOrderAr.setOnClickListener { openOrderPage() }
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                when (val state = viewModel.uiState.value) {
                    is MainViewModel.UiState.Preparing -> {
                        returnFromPreparation()
                    }
                    is MainViewModel.UiState.Error, is MainViewModel.UiState.Downloaded -> {
                        returnFromPreparation()
                    }
                    else -> finish()
                }
            }
        })
        binding.buttonRetry.setOnClickListener { viewModel.retry() }
        binding.textPrivacy.setOnClickListener { openPrivacyPolicy() }
        binding.textAbout.setOnClickListener { showInfoDialog(R.string.dialog_about_title, R.string.dialog_about_body) }
        binding.textSupport.setOnClickListener { showInfoDialog(R.string.dialog_support_title, R.string.dialog_support_body) }

        observeUiState()
        requestRequiredPermissions()
        scheduleDeviceDiagnostics()
        if (savedInstanceState == null) handleIntent(intent)
    }

    /**
     * Adds bottom safe-area padding so footer links are not clipped by
     * gesture/navigation bars on modern devices (e.g., Samsung One UI).
     */
    private fun applySystemInsets() {
        androidx.core.view.WindowCompat.setDecorFitsSystemWindows(window, false)
        val base = binding.root.paddingTop
        ViewCompat.setOnApplyWindowInsetsListener(binding.root) { view, insets ->
            val systemBars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
            val ime = insets.getInsets(WindowInsetsCompat.Type.ime())
            view.setPadding(
                systemBars.left,
                base + systemBars.top,
                systemBars.right,
                maxOf(systemBars.bottom, ime.bottom),
            )
            insets
        }
        ViewCompat.requestApplyInsets(binding.root)
    }

    // ── State observation ────────────────────────────────────────────

    private fun observeUiState() {
        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                viewModel.uiState.collect { state ->
                    when (state) {
                        is MainViewModel.UiState.Input -> showMainPanel()
                        is MainViewModel.UiState.Preparing -> {
                            showLoadingPanel()
                            renderProgress(state)
                        }
                        is MainViewModel.UiState.Error -> {
                            val userMessage = ViewerErrorMessages.userMessage(state.viewerError)
                            val message = getString(
                                userMessage.resId,
                                *userMessage.formatArgs.toTypedArray(),
                            )
                            showErrorPanel(message, state.retryable, state.offlineAvailable)
                        }
                        is MainViewModel.UiState.NavigateToAr -> {
                            if (state.eventId == handledNavEventId) return@collect
                            handledNavEventId = state.eventId
                            navigateToVPortal(state.manifestJson, state.uniqueId)
                            viewModel.onNavigated(state.eventId)
                        }
                        is MainViewModel.UiState.Downloaded -> {
                            Toast.makeText(this, R.string.download_complete, Toast.LENGTH_SHORT).show()
                            finish()
                        }
                    }
                }
            }
        }
    }

    // ── Permissions ──────────────────────────────────────────────────

    private fun requestRequiredPermissions() {
        val needed = mutableListOf<String>()
        if (!hasPermission(Manifest.permission.CAMERA)) {
            needed.add(Manifest.permission.CAMERA)
        }
        if (!hasPermission(Manifest.permission.RECORD_AUDIO)) {
            needed.add(Manifest.permission.RECORD_AUDIO)
        }
        if (needed.isNotEmpty()) {
            permissionsLauncher.launch(needed.toTypedArray())
        }
    }

    private fun hasPermission(permission: String): Boolean =
        ContextCompat.checkSelfPermission(this, permission) == PackageManager.PERMISSION_GRANTED

    // ── QR scanner ───────────────────────────────────────────────────

    private fun openQrScanner() {
        val intent = Intent(this, QrScannerActivity::class.java)
        qrScannerLauncher.launch(intent)
    }

    // ── QR from gallery image ────────────────────────────────────────

    /**
     * Decode a QR code from a picked gallery image using ML Kit.
     */
    private fun decodeQrFromImage(imageUri: Uri) {
        cancelPreparation()
        viewModel.setLoading()
        imageScanJob = lifecycleScope.launch {
            val uniqueId = withContext(Dispatchers.IO) {
                scanBarcodeFromImage(imageUri)
            }
            if (uniqueId != null) {
                submitResolvedUniqueId(uniqueId, fromQrScan = true)
            } else {
                viewModel.resetToInput()
                Toast.makeText(
                    this@MainActivity,
                    R.string.qr_not_found_in_image,
                    Toast.LENGTH_LONG,
                ).show()
            }
        }
    }

    /**
     * Use ML Kit barcode scanner to find a QR code in the given image.
     *
     * @return extracted unique_id if a valid AR QR code is found, null otherwise
     */
    private fun scanBarcodeFromImage(imageUri: Uri): String? {
        return try {
            val image = InputImage.fromFilePath(this, imageUri)
            val options = BarcodeScannerOptions.Builder()
                .setBarcodeFormats(Barcode.FORMAT_QR_CODE)
                .build()
            val scanner = BarcodeScanning.getClient(options)
            val barcodes = Tasks.await(scanner.process(image))
            scanner.close()
            barcodes.firstNotNullOfOrNull { barcode ->
                barcode.rawValue?.let { UniqueIdParser.extractFromInput(it) }
            }
        } catch (e: Exception) {
            Log.e(TAG, "Failed to decode QR from image", e)
            null
        }
    }

    // ── Intent handling ──────────────────────────────────────────────

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleIntent(intent)
    }

    private fun handleIntent(intent: Intent?) {
        val preparedId = intent?.getStringExtra(EXTRA_PREPARE_UNIQUE_ID)
        if (!preparedId.isNullOrBlank()) {
            val mode = intent.getStringExtra(EXTRA_PREPARE_MODE) ?: MODE_OPEN_AR
            track("qr_scan_success", preparedId)
            viewModel.prepare(
                uniqueId = preparedId,
                forceRefresh = intent.getBooleanExtra(EXTRA_PREPARE_FORCE_REFRESH, false),
                preferOffline = mode == MODE_OPEN_OFFLINE,
                downloadOnly = mode == MODE_DOWNLOAD_ONLY,
                forceDownload = intent.getBooleanExtra(EXTRA_PREPARE_FORCE_DOWNLOAD, false),
            )
            intent.removeExtra(EXTRA_PREPARE_UNIQUE_ID)
            return
        }
        val data: Uri = intent?.data ?: return
        val uniqueId = UniqueIdParser.parseFromUri(data) ?: return
        if (uniqueId.isNotBlank()) {
            intent.data = null
            submitResolvedUniqueId(uniqueId)
        }
    }

    // ── Open viewer ──────────────────────────────────────────────────

    private fun openDemoMode() {
        if (!ArSessionHelper.isArCoreSupported(this)) {
            showDeviceNotSupportedPanel("demo")
            return
        }
        startActivity(Intent(this, DemoIntroActivity::class.java))
    }

    private fun openPrivacyPolicy() {
        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(getString(R.string.privacy_url))))
    }

    private fun openOrderPage() {
        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://vertex-art.ru/ar")))
    }

    private fun showInfoDialog(titleRes: Int, bodyRes: Int) {
        val dialogBinding = DialogInfoOverlayBinding.inflate(layoutInflater)
        val dialog = AlertDialog.Builder(this, androidx.appcompat.R.style.Theme_AppCompat_Dialog)
            .setView(dialogBinding.root)
            .create()

        dialogBinding.textDialogTitle.setText(titleRes)
        dialogBinding.textDialogBody.text = HtmlCompat.fromHtml(
            getString(bodyRes),
            HtmlCompat.FROM_HTML_MODE_LEGACY,
        )
        dialogBinding.textDialogBody.movementMethod = LinkMovementMethod.getInstance()
        dialogBinding.buttonCloseDialog.setOnClickListener { dialog.dismiss() }

        dialog.setCanceledOnTouchOutside(true)
        dialog.window?.apply {
            setBackgroundDrawableResource(android.R.color.transparent)
            setDimAmount(0.8f)
            setGravity(Gravity.CENTER)
        }

        dialog.show()
        dialog.window?.setLayout(
            (resources.displayMetrics.widthPixels * 0.9f).toInt(),
            ViewGroup.LayoutParams.WRAP_CONTENT,
        )
    }

    /**
     * @param fromQrScan true when user just scanned a QR (camera or gallery) — skips manifest cache so the correct content loads.
     */
    private fun openViewer(uniqueId: String, fromQrScan: Boolean = false) {
        // Pre-flight: check ARCore support BEFORE heavy network loading
        if (!ArSessionHelper.isArCoreSupported(this)) {
            showDeviceNotSupportedPanel(uniqueId)
            return
        }
        viewModel.loadManifest(uniqueId, forceRefresh = fromQrScan)
    }

    private fun submitResolvedUniqueId(
        uniqueId: String,
        fromQrScan: Boolean = false,
        updateInputField: Boolean = true,
    ) {
        openViewer(uniqueId, fromQrScan = fromQrScan)
    }

    private fun parseInputUniqueId(input: String): String? {
        val uniqueId = UniqueIdParser.extractFromInput(input)
        if (uniqueId != null) {
            return uniqueId
        }

        val errorMsg = if (UniqueIdParser.looksLikeUrl(input)) {
            getString(R.string.error_invalid_link_format)
        } else {
            getString(R.string.error_invalid_unique_id)
        }
        Toast.makeText(this, errorMsg, Toast.LENGTH_LONG).show()
        return null
    }

    private fun showDeviceNotSupportedPanel(uniqueId: String) {
        viewModel.resetToInput()
        binding.panelMain.visibility = View.GONE
        binding.panelLoading.visibility = View.GONE
        binding.panelError.visibility = View.VISIBLE
        binding.textError.text = getString(R.string.error_device_not_supported)
        binding.buttonRetry.text = getString(R.string.button_check_arcore_again)
        binding.buttonRetry.visibility = View.VISIBLE
        binding.buttonOpenDeviceList.visibility = View.VISIBLE
        binding.buttonRetry.setOnClickListener {
            if (ArSessionHelper.isArCoreSupported(this)) {
                binding.buttonOpenDeviceList.visibility = View.GONE
                if (uniqueId == "demo") {
                    showMainPanel()
                    openDemoMode()
                } else {
                    submitResolvedUniqueId(uniqueId, updateInputField = false)
                }
            }
        }
        binding.buttonOpenDeviceList.setOnClickListener { openArCoreDeviceListUrl() }
    }

    private fun openArCoreDeviceListUrl() {
        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://developers.google.com/ar/devices")))
    }

    /** Open Play Store ARCore page — shows "supported" or "not supported" for the device. */
    private fun openArCorePlayStore() {
        val marketUri = Uri.parse("market://details?id=com.google.ar.core")
        val webUri = Uri.parse("https://play.google.com/store/apps/details?id=com.google.ar.core")
        val intent = Intent(Intent.ACTION_VIEW, marketUri).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        try {
            startActivity(intent)
        } catch (_: Exception) {
            startActivity(Intent(Intent.ACTION_VIEW, webUri))
        }
    }

    /**
     * Non-intrusive compatibility check: no install prompt until the user
     * actually chooses AR. Diagnostics are queued locally and uploaded by
     * WorkManager; they never block the UI.
     */
    private fun scheduleDeviceDiagnostics() {
        val queue = DeviceDiagnosticQueue(this)
        val availability = runCatching { ArCoreApk.getInstance().checkAvailability(this) }.getOrNull()
        val state = ArCoreCheckState.fromName(availability?.name)
        queue.enqueue(
            DeviceDiagnosticPayload(
                eventId = UUID.randomUUID().toString(),
                installationId = queue.installationId,
                appVersion = BuildConfig.VERSION_NAME,
                versionCode = BuildConfig.VERSION_CODE,
                apiLevel = android.os.Build.VERSION.SDK_INT,
                androidVersion = android.os.Build.VERSION.RELEASE,
                manufacturer = android.os.Build.MANUFACTURER,
                deviceModel = android.os.Build.MODEL,
                arcoreCheck = state.apiValue,
            ),
        )
        queue.enqueue(
            DeviceDiagnosticPayload(
                eventId = UUID.randomUUID().toString(),
                installationId = queue.installationId,
                eventType = "app_open",
                appVersion = BuildConfig.VERSION_NAME,
                versionCode = BuildConfig.VERSION_CODE,
            ),
        )
        val request = PeriodicWorkRequestBuilder<DeviceDiagnosticWorker>(12, TimeUnit.HOURS)
            .setConstraints(
                Constraints.Builder()
                    .setRequiredNetworkType(NetworkType.CONNECTED)
                    .build(),
            )
            .build()
        WorkManager.getInstance(applicationContext).enqueueUniquePeriodicWork(
            "device_diagnostics",
            ExistingPeriodicWorkPolicy.KEEP,
            request,
        )
        val analyticsRequest = PeriodicWorkRequestBuilder<AnalyticsEventWorker>(6, TimeUnit.HOURS)
            .setConstraints(
                Constraints.Builder()
                    .setRequiredNetworkType(NetworkType.CONNECTED)
                    .build(),
            )
            .build()
        WorkManager.getInstance(applicationContext).enqueueUniquePeriodicWork(
            "vportal_analytics",
            ExistingPeriodicWorkPolicy.KEEP,
            analyticsRequest,
        )
    }

    /** Real progress forwarded from the single preparation StateFlow. */
    private fun renderProgress(state: MainViewModel.UiState.Preparing) {
        val progress = state.progress
        binding.progressDownload.visibility = View.VISIBLE
        binding.textDownloadProgress.visibility = View.VISIBLE
        binding.textPrepareStage.visibility = View.VISIBLE
        binding.textPrepareStage.text = getString(stageLabel(state.stage))
        binding.buttonCancelPrepare.visibility = View.VISIBLE
        binding.progressDownload.isIndeterminate = progress.percent == null
        if (progress.percent != null) binding.progressDownload.progress = progress.percent!!
        val mb = "%.1f".format(progress.bytesReceived / (1024f * 1024f))
        val total = progress.totalBytes?.let { "%.1f".format(it / (1024f * 1024f)) } ?: "…"
        val base = getString(R.string.preparing_progress_format, mb, total)
        binding.textDownloadProgress.text = if (progress.percent != null) "$base · ${progress.percent}%" else base
    }

    private fun stageLabel(stage: DownloadStage): Int = when (stage) {
        DownloadStage.CHECKING -> R.string.prepare_stage_checking
        DownloadStage.MANIFEST -> R.string.prepare_stage_manifest
        DownloadStage.MARKER -> R.string.prepare_stage_marker
        DownloadStage.VIDEO -> R.string.prepare_stage_video
        DownloadStage.VERIFYING -> R.string.prepare_stage_verifying
        DownloadStage.READY -> R.string.prepare_stage_ready
    }

    private fun track(eventType: String, uniqueId: String) {
        AnalyticsEventQueue(this).enqueue(
            QueuedAnalyticsEvent(
                eventId = UUID.randomUUID().toString(),
                eventType = eventType,
                uniqueId = uniqueId,
            ),
        )
    }


    private fun navigateToVPortal(manifestJson: String, uniqueId: String) {
        startActivity(
            Intent(this, VPortalActivity::class.java).apply {
                putExtra(VPortalActivity.EXTRA_MANIFEST_JSON, manifestJson)
                putExtra(VPortalActivity.EXTRA_UNIQUE_ID, uniqueId)
            },
        )
    }

    // ── Panel switching ──────────────────────────────────────────────

    private fun showMainPanel() {
        binding.panelMain.visibility = View.VISIBLE
        binding.panelLoading.visibility = View.GONE
        binding.panelError.visibility = View.GONE
        binding.buttonCancelPrepare.visibility = View.GONE
    }

    private fun showLoadingPanel() {
        binding.panelMain.visibility = View.GONE
        binding.panelLoading.visibility = View.VISIBLE
        binding.panelError.visibility = View.GONE
    }

    /**
     * Show the error panel with a message.
     *
     * @param message  User-facing error text.
     * @param retryable  If `false`, the "Retry" button is hidden (permanent errors).
     */
    private fun showErrorPanel(message: String, retryable: Boolean = true, offlineAvailable: Boolean = false) {
        binding.panelMain.visibility = View.GONE
        binding.panelLoading.visibility = View.GONE
        binding.buttonCancelPrepare.visibility = View.GONE
        binding.panelError.visibility = View.VISIBLE
        binding.textError.text = message
        binding.buttonRetry.text = getString(R.string.retry)
        binding.buttonRetry.visibility = if (retryable) View.VISIBLE else View.GONE
        binding.buttonRetry.setOnClickListener { viewModel.retry() }
        binding.buttonOpenDeviceList.visibility = View.GONE
        binding.buttonErrorOffline.visibility = if (offlineAvailable) View.VISIBLE else View.GONE
        binding.buttonErrorOffline.setOnClickListener { viewModel.useOffline() }
        binding.buttonErrorMyCodes.setOnClickListener {
            startActivity(Intent(this, SavedCodesActivity::class.java))
        }
        binding.buttonErrorHome.setOnClickListener {
            viewModel.resetToInput()
            showMainPanel()
        }
        binding.buttonErrorBack.setOnClickListener {
            returnFromPreparation()
        }
        binding.buttonCancelPrepare.setOnClickListener { cancelPreparation() }
    }

    private fun returnFromPreparation() {
        cancelPreparation()
        if (!isTaskRoot) finish()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putLong(KEY_NAV_EVENT_ID, handledNavEventId)
    }

    override fun onRestoreInstanceState(savedInstanceState: Bundle) {
        super.onRestoreInstanceState(savedInstanceState)
        handledNavEventId = savedInstanceState.getLong(KEY_NAV_EVENT_ID, -1L)
    }

    companion object {
        private const val TAG = "MainActivity"
        const val EXTRA_PREPARE_UNIQUE_ID = "prepare_unique_id"
        const val EXTRA_PREPARE_MODE = "prepare_mode"
        const val EXTRA_PREPARE_FORCE_REFRESH = "prepare_force_refresh"
        const val EXTRA_PREPARE_FORCE_DOWNLOAD = "prepare_force_download"
        const val MODE_OPEN_AR = "open_ar"
        const val MODE_OPEN_OFFLINE = "open_offline"
        const val MODE_DOWNLOAD_ONLY = "download_only"
        private const val KEY_NAV_EVENT_ID = "nav_event_id"
    }
}
