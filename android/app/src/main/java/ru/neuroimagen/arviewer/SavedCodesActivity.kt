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
import com.google.gson.Gson
import dagger.hilt.android.AndroidEntryPoint
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import ru.neuroimagen.arviewer.data.model.ViewerManifest
import ru.neuroimagen.arviewer.data.offline.DownloadStatus
import ru.neuroimagen.arviewer.data.offline.OfflineContentRepository
import ru.neuroimagen.arviewer.data.offline.OfflineFileStore
import ru.neuroimagen.arviewer.data.offline.SavedCode
import ru.neuroimagen.arviewer.data.offline.SavedCodeStore
import ru.neuroimagen.arviewer.data.repository.ViewerRepository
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
    @Inject lateinit var viewerRepository: ViewerRepository

    private var filter: Filter = Filter.ALL
    private var query = ""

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

    /** Main mode is two columns; narrow phones get a single readable column. */
    private fun spanCount(): Int = if (resources.configuration.screenWidthDp >= 600) 2 else 1

    private fun refresh() {
        val visible = savedCodeStore.all()
            .filter { it.displayName.contains(query, ignoreCase = true) }
            .filter { code ->
                when (filter) {
                    Filter.OFFLINE -> code.status == DownloadStatus.READY
                    Filter.FAVORITES -> code.isFavorite
                    Filter.ALL -> true
                }
            }
            .sortedByDescending { it.lastOpenedAtMillis }
        binding.emptyState.visibility = if (visible.isEmpty()) View.VISIBLE else View.GONE
        adapter.submitList(visible)
    }

    /**
     * Resolves the marker preview through OfflineFileStore's public API. Older
     * packages have no revision in the index, so fall back to the newest
     * preview_*.webp in the package directory.
     */
    private fun previewFile(code: SavedCode): File? {
        val manifest = offlineFileStore.manifestFile(code.uniqueId)
        val revision = if (manifest.exists()) {
            runCatching {
                Gson().fromJson(manifest.readText(), ViewerManifest::class.java)?.markerRevision
            }.getOrNull()
        } else {
            null
        }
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
                    displayName = getString(R.string.saved_title_fallback),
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
            putExtra(EXTRA_PREPARE_UNIQUE_ID, uniqueId)
            putExtra(EXTRA_PREPARE_MODE, EXTRA_PREPARE_MODE_OPEN_AR)
            addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        })
    }

    private fun openAr(code: SavedCode) {
        savedCodeStore.markOpened(code.uniqueId, System.currentTimeMillis())
        startActivity(Intent(this, VPortalActivity::class.java).apply {
            putExtra(VPortalActivity.EXTRA_UNIQUE_ID, code.uniqueId)
        })
    }

    private fun download(code: SavedCode, force: Boolean) {
        lifecycleScope.launch(Dispatchers.IO) {
            val manifest = viewerRepository.loadManifest(code.uniqueId, forceRefresh = true).getOrNull()
                ?: return@launch
            val ok = offlineRepository.ensureReady(manifest, code.uniqueId, force = force)
            savedCodeStore.setStatus(
                code.uniqueId,
                if (ok) DownloadStatus.READY else DownloadStatus.FAILED,
                System.currentTimeMillis(),
            )
            withContext(Dispatchers.Main) {
                Toast.makeText(
                    this@SavedCodesActivity,
                    if (ok) R.string.saved_status_ready else R.string.saved_status_failed,
                    Toast.LENGTH_SHORT,
                ).show()
                refresh()
            }
        }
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
            .setPositiveButton(R.string.close) { _, _ ->
                savedCodeStore.rename(code.uniqueId, input.text.toString())
                refresh()
            }
            .setNegativeButton(R.string.close, null)
            .show()
    }

    private fun showCode(code: SavedCode) {
        val qrBinding = DialogSavedCodeQrBinding.inflate(layoutInflater)
        qrBinding.imageSavedQr.setImageBitmap(QrBitmap.encode(PublicLinks.canonical(code)))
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
                deleteHeavyFiles(code.uniqueId)
                savedCodeStore.setStatus(code.uniqueId, DownloadStatus.QUEUED)
                refresh()
            }
            .setNegativeButton(R.string.close, null)
            .show()
    }

    private fun confirmRemoveCode(code: SavedCode) {
        AlertDialog.Builder(this)
            .setTitle(R.string.saved_remove_code)
            .setMessage(R.string.saved_confirm_remove)
            .setPositiveButton(R.string.saved_remove_code) { _, _ ->
                offlineFileStore.deletePackage(code.uniqueId)
                savedCodeStore.remove(code.uniqueId)
                refresh()
            }
            .setNegativeButton(R.string.close, null)
            .show()
    }

    /**
     * Uses the optional OfflineFileStore.deleteHeavyMedia API when the other
     * workstream has added it; otherwise removes downloaded media locally and
     * keeps the preview so the card still renders.
     */
    private fun deleteHeavyFiles(uniqueId: String) {
        val method = runCatching {
            offlineFileStore.javaClass.getMethod("deleteHeavyMedia", String::class.java)
        }.getOrNull()
        if (method != null) {
            runCatching { method.invoke(offlineFileStore, uniqueId) }
            return
        }
        offlineFileStore.packageDir(uniqueId).listFiles()?.forEach { file ->
            if (file.isFile && !file.name.startsWith("preview_")) file.delete()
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

    companion object {
        private const val EXTRA_PREPARE_UNIQUE_ID = "prepare_unique_id"
        private const val EXTRA_PREPARE_MODE = "prepare_mode"
        private const val EXTRA_PREPARE_MODE_OPEN_AR = "open_ar"
    }
}
