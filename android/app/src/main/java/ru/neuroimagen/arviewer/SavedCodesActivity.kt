package ru.neuroimagen.arviewer

import android.content.Intent
import android.graphics.Rect
import android.os.Bundle
import android.text.Editable
import android.text.TextWatcher
import android.text.format.Formatter
import android.view.View
import android.widget.EditText
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.core.view.updatePadding
import androidx.lifecycle.lifecycleScope
import androidx.recyclerview.widget.GridLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.google.android.material.bottomsheet.BottomSheetDialog
import dagger.hilt.android.AndroidEntryPoint
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import ru.neuroimagen.arviewer.data.offline.DownloadStatus
import ru.neuroimagen.arviewer.data.offline.OfflineContentRepository
import ru.neuroimagen.arviewer.data.offline.OfflineFileStore
import ru.neuroimagen.arviewer.data.offline.SavedCode
import ru.neuroimagen.arviewer.data.offline.SavedCodeStore
import ru.neuroimagen.arviewer.data.offline.formatMb
import ru.neuroimagen.arviewer.databinding.ActivitySavedCodesBinding
import ru.neuroimagen.arviewer.databinding.DialogSavedCodeActionsBinding
import ru.neuroimagen.arviewer.databinding.DialogSavedCodeQrBinding
import ru.neuroimagen.arviewer.ui.saved.SavedCodeAdapter
import ru.neuroimagen.arviewer.util.PublicLinks
import ru.neuroimagen.arviewer.util.QrBitmap
import java.io.File
import javax.inject.Inject
import kotlin.math.max

@AndroidEntryPoint
class SavedCodesActivity : AppCompatActivity() {

    private lateinit var binding: ActivitySavedCodesBinding
    private lateinit var adapter: SavedCodeAdapter

    @Inject lateinit var savedCodeStore: SavedCodeStore
    @Inject lateinit var offlineRepository: OfflineContentRepository
    @Inject lateinit var offlineFileStore: OfflineFileStore
    @Inject lateinit var previews: ru.neuroimagen.arviewer.data.offline.MarkerPreviews
    @Inject lateinit var verifier: ru.neuroimagen.arviewer.data.offline.OfflinePackageVerifier
    @Inject lateinit var playbackLeases: ru.neuroimagen.arviewer.data.offline.PlaybackLeases
    @Inject lateinit var storageUsage: ru.neuroimagen.arviewer.data.offline.StorageUsageReporter

    private var filter: Filter = Filter.ALL
    private var query = ""
    private var refreshJob: kotlinx.coroutines.Job? = null

    private val qrScannerLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        if (result.resultCode == RESULT_OK) {
            val uniqueId = result.data?.getStringExtra(QrScannerActivity.EXTRA_UNIQUE_ID)
            if (!uniqueId.isNullOrBlank()) onCodeScanned(uniqueId)
        }
    }

    private enum class Filter { ALL, OFFLINE, FAVORITES }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        WindowCompat.setDecorFitsSystemWindows(window, false)
        binding = ActivitySavedCodesBinding.inflate(layoutInflater)
        setContentView(binding.root)
        applyInsets()
        setupUi()
        refresh()
    }

    private fun applyInsets() {
        val controller = WindowInsetsControllerCompat(window, binding.root)
        controller.isAppearanceLightStatusBars = false
        controller.isAppearanceLightNavigationBars = false
        ViewCompat.setOnApplyWindowInsetsListener(binding.root) { _, insets ->
            val system = insets.getInsets(
                WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout()
            )
            val ime = insets.getInsets(WindowInsetsCompat.Type.ime())
            binding.toolbarSavedCodes.updatePadding(
                left = 0,
                top = system.top,
                right = 0,
                bottom = binding.toolbarSavedCodes.paddingBottom,
            )
            binding.contentContainer.setPadding(
                system.left,
                binding.contentContainer.paddingTop,
                system.right,
                max(system.bottom, ime.bottom),
            )
            insets
        }
        ViewCompat.requestApplyInsets(binding.root)
    }

    private fun setupUi() {
        binding.toolbarSavedCodes.setNavigationOnClickListener { finish() }
        binding.toolbarSavedCodes.inflateMenu(R.menu.menu_saved_codes)
        binding.toolbarSavedCodes.setOnMenuItemClickListener { item ->
            if (item.itemId == R.id.action_storage) {
                showStorage()
                true
            } else {
                false
            }
        }

        binding.editSavedSearch.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) = Unit
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) = Unit
            override fun afterTextChanged(s: Editable?) {
                query = s?.toString().orEmpty()
                refresh()
            }
        })

        binding.filterToggle.addOnButtonCheckedListener { _, checkedId, isChecked ->
            if (!isChecked) return@addOnButtonCheckedListener
            filter = when (checkedId) {
                R.id.filter_offline -> Filter.OFFLINE
                R.id.filter_favorites -> Filter.FAVORITES
                else -> Filter.ALL
            }
            refresh()
        }

        adapter = SavedCodeAdapter(
            actions = object : SavedCodeAdapter.Actions {
                override fun onPrimaryAction(code: SavedCode) {
                    if (code.status == DownloadStatus.READY) openAr(code) else download(code, force = false)
                }

                override fun onMore(code: SavedCode) = showActions(code)
                override fun onPreview(code: SavedCode) = openAr(code)
            },
            previewFile = ::previewFile,
        )
        val columns = spanCount()
        binding.recyclerSavedCodes.layoutManager = GridLayoutManager(this, columns)
        binding.recyclerSavedCodes.adapter = adapter
        val spacing = (12 * resources.displayMetrics.density).toInt()
        binding.recyclerSavedCodes.addItemDecoration(GridSpacingDecoration(columns, spacing))

        binding.buttonEmptyScan.setOnClickListener { openQrScanner() }
    }

    /** Two columns on phones, more on tablets; only very narrow screens use one. */
    private fun spanCount(): Int {
        val dp = (resources.configuration.screenWidthDp / resources.configuration.fontScale.coerceAtLeast(1f)).toInt()
        return when {
            dp < 320 -> 1
            dp < 600 -> 2
            dp < 840 -> 3
            else -> 4
        }
    }

    private fun refresh(rebindPreviews: Boolean = false) {
        val fallbackTitle = getString(R.string.saved_title_fallback)
        val normalizedQuery = query.trim()
        val visible = savedCodeStore.all()
            .filter { code ->
                normalizedQuery.isEmpty() ||
                    code.displayName.ifBlank { fallbackTitle }.contains(normalizedQuery, ignoreCase = true) ||
                    code.orderNumber?.contains(normalizedQuery, ignoreCase = true) == true
            }
            .filter { code ->
                when (filter) {
                    Filter.OFFLINE -> code.status == DownloadStatus.READY
                    Filter.FAVORITES -> code.isFavorite
                    Filter.ALL -> true
                }
            }
            .sortedByDescending { it.lastOpenedAtMillis }
        binding.emptyState.visibility = if (visible.isEmpty()) View.VISIBLE else View.GONE
        binding.textEmpty.setText(
            if (normalizedQuery.isNotEmpty() || filter != Filter.ALL) {
                R.string.saved_empty_search
            } else {
                R.string.saved_empty
            },
        )
        adapter.submitList(visible) {
            // Preview files are generated outside the SavedCode record, so the
            // diff cannot detect them. Rebind visible cards once they exist.
            if (rebindPreviews) adapter.notifyItemRangeChanged(0, adapter.itemCount)
        }
    }

    /**
     * Resolves the marker preview through OfflineFileStore's public API. Older
     * packages have no revision in the index, so fall back to the newest
     * preview_*.webp in the package directory.
     */
    private fun previewFile(code: SavedCode): File? {
        val revision = offlineFileStore.readManifest(code.uniqueId)?.markerRevision
        val byRevision = revision
            ?.let { offlineFileStore.previewFile(code.uniqueId, it) }
            ?.takeIf { it.exists() }
        if (byRevision != null) return byRevision
        return offlineFileStore.packageDir(code.uniqueId).listFiles()
            ?.filter { it.isFile && it.name.startsWith("preview_") && it.name.endsWith(".webp") }
            ?.maxByOrNull { it.lastModified() }
    }

    private fun openQrScanner() {
        qrScannerLauncher.launch(Intent(this, QrScannerActivity::class.java))
    }

    /** Stores a scanned code with the canonical public link, then opens prepared AR. */
    private fun onCodeScanned(uniqueId: String) {
        if (savedCodeStore.find(uniqueId) == null) {
            val now = System.currentTimeMillis()
            savedCodeStore.save(
                SavedCode(
                    uniqueId = uniqueId,
                    // Stored blank so the gallery can localise the neutral title.
                    displayName = "",
                    orderNumber = null,
                    publicLink = PublicLinks.canonical(uniqueId),
                    addedAtMillis = now,
                    lastOpenedAtMillis = now,
                    status = DownloadStatus.QUEUED,
                )
            )
        }
        refresh()
        startActivity(Intent(this, MainActivity::class.java).apply {
            putExtra(MainActivity.EXTRA_PREPARE_UNIQUE_ID, uniqueId)
            putExtra(MainActivity.EXTRA_PREPARE_MODE, MainActivity.MODE_OPEN_AR)
            // A newly scanned code is checked against the server; the pipeline
            // still falls back to a verified local package when offline.
            putExtra(MainActivity.EXTRA_PREPARE_FORCE_REFRESH, true)
        })
    }

    /** All AR launches go through the single preparation pipeline in MainActivity. */
    private fun openAr(code: SavedCode) {
        savedCodeStore.markOpened(code.uniqueId, System.currentTimeMillis())
        startActivity(Intent(this, MainActivity::class.java).apply {
            putExtra(MainActivity.EXTRA_PREPARE_UNIQUE_ID, code.uniqueId)
            putExtra(MainActivity.EXTRA_PREPARE_MODE, MainActivity.MODE_OPEN_AR)
        })
    }

    /** Download/update is also handled by MainActivity so progress is visible and cancellable. */
    private fun download(code: SavedCode, force: Boolean) {
        startActivity(Intent(this, MainActivity::class.java).apply {
            putExtra(MainActivity.EXTRA_PREPARE_UNIQUE_ID, code.uniqueId)
            putExtra(MainActivity.EXTRA_PREPARE_MODE, MainActivity.MODE_DOWNLOAD_ONLY)
            putExtra(MainActivity.EXTRA_PREPARE_FORCE_REFRESH, true)
            putExtra(MainActivity.EXTRA_PREPARE_FORCE_DOWNLOAD, force)
        })
    }

    /**
     * The index is only a hint: reconcile READY against real files with
     * checksum verification every time the gallery becomes visible.
     */
    override fun onResume() {
        super.onResume()
        refreshJob?.cancel()
        refreshJob = lifecycleScope.launch {
            withContext(Dispatchers.IO) {
                savedCodeStore.all().forEach { code ->
                    val manifest = offlineFileStore.readManifest(code.uniqueId)
                    val expired = verifier.isRevoked(code.uniqueId) ||
                        (manifest != null && verifier.isExpiredOrDeactivated(manifest))
                    val verified = offlineRepository.readyPackage(code.uniqueId) != null
                    val next = when {
                        expired -> DownloadStatus.EXPIRED
                        verified -> DownloadStatus.READY
                        code.status == DownloadStatus.EXPIRED -> DownloadStatus.EXPIRED
                        else -> DownloadStatus.QUEUED
                    }
                    if (next != code.status) savedCodeStore.setStatus(code.uniqueId, next)
                    try {
                        previews.backfill(code.uniqueId)
                    } catch (cancelled: kotlinx.coroutines.CancellationException) {
                        throw cancelled
                    } catch (_: Exception) {
                        // Retry missing previews next time the gallery is opened.
                    }
                }
            }
            // One list submission for the whole pass instead of one per card.
            refresh(rebindPreviews = true)
        }
    }

    override fun onPause() {
        refreshJob?.cancel()
        super.onPause()
    }

    private fun showActions(code: SavedCode) {
        val sheetBinding = DialogSavedCodeActionsBinding.inflate(layoutInflater)
        val sheet = BottomSheetDialog(this)
        sheetBinding.actionFavorite.setText(
            if (code.isFavorite) R.string.saved_favorite_remove else R.string.saved_favorite
        )

        sheetBinding.actionUpdate.setOnClickListener {
            sheet.dismiss()
            download(code, force = true)
        }
        sheetBinding.actionRename.setOnClickListener {
            sheet.dismiss()
            rename(code)
        }
        sheetBinding.actionShowQr.setOnClickListener {
            sheet.dismiss()
            showCode(code)
        }
        sheetBinding.actionShare.setOnClickListener {
            sheet.dismiss()
            share(code)
        }
        sheetBinding.actionFavorite.setOnClickListener {
            sheet.dismiss()
            savedCodeStore.setFavorite(code.uniqueId, !code.isFavorite)
            refresh()
        }
        sheetBinding.actionInfo.setOnClickListener {
            sheet.dismiss()
            showInfo(code)
        }
        sheetBinding.actionRemoveFiles.setOnClickListener {
            sheet.dismiss()
            confirmRemoveFiles(code)
        }
        sheetBinding.actionRemoveCode.setOnClickListener {
            sheet.dismiss()
            confirmRemoveCode(code)
        }

        sheet.setContentView(sheetBinding.root)
        sheet.show()
    }

    private fun rename(code: SavedCode) {
        val input = EditText(this).apply {
            setText(code.displayName)
            setTextColor(getColor(R.color.ar_text_primary))
            setHint(R.string.saved_rename)
        }
        AlertDialog.Builder(this)
            .setTitle(R.string.saved_rename)
            .setView(input)
            .setPositiveButton(R.string.saved_save) { _, _ ->
                savedCodeStore.rename(code.uniqueId, input.text.toString())
                refresh()
            }
            .setNegativeButton(R.string.close, null)
            .show()
    }

    private fun showCode(code: SavedCode) {
        val qrBinding = DialogSavedCodeQrBinding.inflate(layoutInflater)
        // Keep the QR inside the dialog on 320 dp screens and in large font modes.
        val density = resources.displayMetrics.density
        val maxSize = (280 * density).toInt()
        val available = resources.displayMetrics.widthPixels - (96 * density).toInt()
        val qrSize = minOf(maxSize, available).coerceAtLeast((160 * density).toInt())
        qrBinding.imageSavedQr.layoutParams = qrBinding.imageSavedQr.layoutParams.apply {
            width = qrSize
            height = qrSize
        }
        qrBinding.imageSavedQr.setImageBitmap(
            QrBitmap.encode(PublicLinks.canonical(code), sizePx = maxOf(640, qrSize)),
        )
        val dialog = AlertDialog.Builder(this)
            .setView(qrBinding.root)
            .show()
        qrBinding.buttonSavedQrClose.setOnClickListener { dialog.dismiss() }
    }

    private fun share(code: SavedCode) {
        startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).apply {
            type = "text/plain"
            putExtra(Intent.EXTRA_TEXT, PublicLinks.canonical(code))
        }, getString(R.string.saved_share)))
    }

    private fun showInfo(code: SavedCode) {
        val order = code.orderNumber ?: getString(R.string.saved_info_no_order)
        val size = Formatter.formatFileSize(
            this,
            offlineFileStore.packageDir(code.uniqueId).walkTopDown()
                .filter { it.isFile }.sumOf { it.length() },
        )
        AlertDialog.Builder(this)
            .setTitle(R.string.saved_info)
            .setMessage(getString(R.string.saved_info_details, order, size))
            .setPositiveButton(R.string.close, null)
            .show()
    }

    private fun confirmRemoveFiles(code: SavedCode) {
        AlertDialog.Builder(this)
            .setTitle(R.string.saved_remove_files)
            .setMessage(R.string.saved_confirm_remove)
            .setPositiveButton(R.string.saved_remove_files) { _, _ ->
                lifecycleScope.launch {
                    try {
                        withContext(Dispatchers.IO) {
                            // Keep the gallery preview before the marker is deleted.
                            previews.backfill(code.uniqueId)
                            deleteHeavyFiles(code.uniqueId)
                            savedCodeStore.setStatus(code.uniqueId, DownloadStatus.QUEUED)
                        }
                        refresh(rebindPreviews = true)
                    } catch (cancelled: kotlinx.coroutines.CancellationException) {
                        throw cancelled
                    } catch (_: Exception) {
                        Toast.makeText(
                            this@SavedCodesActivity,
                            R.string.saved_operation_failed,
                            Toast.LENGTH_LONG,
                        ).show()
                    }
                }
            }
            .setNegativeButton(R.string.close, null)
            .show()
    }

    private fun confirmRemoveCode(code: SavedCode) {
        AlertDialog.Builder(this)
            .setTitle(R.string.saved_remove_code)
            .setMessage(R.string.saved_confirm_remove)
            .setPositiveButton(R.string.saved_remove_code) { _, _ ->
                val pending = refreshJob
                pending?.cancel()
                lifecycleScope.launch {
                    try {
                        pending?.join()
                        withContext(Dispatchers.IO) {
                            offlineFileStore.deletePackage(code.uniqueId)
                            savedCodeStore.remove(code.uniqueId)
                        }
                        refresh()
                    } catch (cancelled: kotlinx.coroutines.CancellationException) {
                        throw cancelled
                    } catch (_: Exception) {
                        Toast.makeText(
                            this@SavedCodesActivity,
                            R.string.saved_operation_failed,
                            Toast.LENGTH_LONG,
                        ).show()
                    }
                }
            }
            .setNegativeButton(R.string.close, null)
            .show()
    }

    /** Removes media only; the code, its name and the gallery preview survive. */
    private fun deleteHeavyFiles(uniqueId: String) {
        offlineFileStore.deleteHeavyMedia(uniqueId, playbackLeases)
    }

    /**
     * Device storage facts: saved codes, the space their packages take and the
     * regenerable cache. Downloaded packages are never deleted from here —
     * that stays an explicit per-code action that keeps the preview.
     */
    private fun showStorage() {
        lifecycleScope.launch {
            val usage = storageUsage.snapshot(getString(R.string.saved_title_fallback))
            if (isFinishing || isDestroyed) return@launch
            val lines = buildList {
                add(getString(R.string.storage_codes_count, usage.codeCount))
                add(getString(R.string.storage_offline_total, formatMb(usage.offlineBytes)))
                add(getString(R.string.storage_cache_total, formatMb(usage.cacheBytes)))
                if (usage.stories.isEmpty()) {
                    add(getString(R.string.storage_none))
                } else {
                    // Largest first: that is what the user may want to remove.
                    usage.stories.take(8).forEach { story ->
                        add(getString(R.string.storage_story_line, story.name, formatMb(story.bytes)))
                    }
                }
            }
            AlertDialog.Builder(this@SavedCodesActivity)
                .setTitle(R.string.storage_title)
                .setMessage(lines.joinToString("\n"))
                .setPositiveButton(R.string.storage_clear_cache) { _, _ -> clearCache() }
                .setNegativeButton(R.string.close, null)
                .show()
        }
    }

    private fun clearCache() {
        lifecycleScope.launch {
            val freed = storageUsage.clearCache()
            Toast.makeText(
                this@SavedCodesActivity,
                getString(R.string.storage_cache_cleared, formatMb(freed)),
                Toast.LENGTH_SHORT,
            ).show()
            refresh()
        }
    }

    private class GridSpacingDecoration(
        private val columns: Int,
        private val spacing: Int,
    ) : RecyclerView.ItemDecoration() {
        override fun getItemOffsets(
            outRect: Rect,
            view: View,
            parent: RecyclerView,
            state: RecyclerView.State,
        ) {
            val position = parent.getChildAdapterPosition(view)
            if (position == RecyclerView.NO_POSITION) return
            val column = position % columns
            outRect.left = spacing - column * spacing / columns
            outRect.right = (column + 1) * spacing / columns
            if (position >= columns) outRect.top = spacing
        }
    }

}
