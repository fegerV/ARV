package ru.neuroimagen.arviewer

import android.content.Intent
import android.os.Bundle
import android.text.Editable
import android.text.TextWatcher
import android.view.ViewGroup
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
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
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import javax.inject.Inject

@AndroidEntryPoint
class SavedCodesActivity : AppCompatActivity() {

    private lateinit var binding: ActivitySavedCodesBinding

    @Inject lateinit var savedCodeStore: SavedCodeStore
    @Inject lateinit var offlineRepository: OfflineContentRepository
    @Inject lateinit var offlineFileStore: OfflineFileStore
    @Inject lateinit var viewerRepository: ViewerRepository

    private var filterIndex = 0
    private var query = ""

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivitySavedCodesBinding.inflate(layoutInflater)
        setContentView(binding.root)

        val filters = listOf(
            getString(R.string.saved_filter_all),
            getString(R.string.saved_filter_offline),
            getString(R.string.saved_filter_favorites),
            getString(R.string.saved_filter_need_download),
        )
        binding.spinnerSavedFilter.adapter = ArrayAdapter(this, android.R.layout.simple_spinner_dropdown_item, filters)
        binding.spinnerSavedFilter.setSelection(filterIndex)
        binding.spinnerSavedFilter.onItemSelectedListener = object : android.widget.AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: android.widget.AdapterView<*>, view: android.view.View?, position: Int, id: Long) {
                filterIndex = position
                render()
            }
            override fun onNothingSelected(parent: android.widget.AdapterView<*>) = Unit
        }

        binding.editSavedSearch.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) = Unit
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) = Unit
            override fun afterTextChanged(s: Editable?) {
                query = s?.toString().orEmpty()
                render()
            }
        })

        binding.buttonSavedCodesBack.setOnClickListener { finish() }
        render()
    }

    private fun render() {
        val all = savedCodeStore.all()
            .filter { it.displayName.contains(query, ignoreCase = true) }
            .filter { code ->
                when (filterIndex) {
                    1 -> code.status == DownloadStatus.READY
                    2 -> code.isFavorite
                    3 -> code.status != DownloadStatus.READY
                    else -> true
                }
            }
            .sortedByDescending { it.lastOpenedAtMillis }

        binding.savedCodesList.removeAllViews()
        if (all.isEmpty()) {
            binding.savedCodesList.addView(TextView(this).apply {
                text = getString(R.string.saved_empty)
                setTextColor(android.graphics.Color.WHITE)
            })
            return
        }
        all.forEach { binding.savedCodesList.addView(codeCard(it)) }
    }

    private fun codeCard(code: SavedCode): LinearLayout {
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = 16 }
            setBackgroundResource(R.drawable.card_elevated_background)
            setPadding(16, 16, 16, 16)
        }
        val statusLabel = when (code.status) {
            DownloadStatus.READY -> R.string.saved_status_ready
            DownloadStatus.DOWNLOADING -> R.string.saved_status_downloading
            DownloadStatus.FAILED -> R.string.saved_status_failed
            DownloadStatus.EXPIRED -> R.string.saved_status_expired
            else -> R.string.saved_status_queued
        }
        val formatter = SimpleDateFormat("dd.MM.yyyy", Locale.getDefault())
        card.addView(TextView(this).apply {
            text = "${code.displayName}\n${code.orderNumber ?: code.uniqueId}\n" +
                "${getString(statusLabel)} · " +
                formatter.format(Date(code.lastOpenedAtMillis))
            setTextColor(android.graphics.Color.WHITE)
            textSize = 16f
        })

        val actions = listOf(
            R.string.saved_open to { openAr(code) },
            R.string.saved_download to { download(code, force = false) },
            R.string.saved_update to { download(code, force = true) },
            R.string.saved_rename to { rename(code) },
            R.string.saved_show_code to { showCode(code) },
            R.string.saved_share to { share(code) },
            R.string.saved_favorite to { savedCodeStore.setFavorite(code.uniqueId, !code.isFavorite); render() },
            R.string.saved_remove_files to { removeFiles(code) },
            R.string.saved_remove_code to { removeCode(code) },
        )
        actions.forEach { (label, action) ->
            card.addView(Button(this).apply {
                text = getString(label)
                isAllCaps = false
                minHeight = 48
                setOnClickListener { action() }
            })
        }
        return card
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
                render()
            }
        }
    }

    private fun rename(code: SavedCode) {
        val input = EditText(this).apply { setText(code.displayName) }
        AlertDialog.Builder(this)
            .setTitle(R.string.saved_rename)
            .setView(input)
            .setPositiveButton(R.string.close) { _, _ ->
                savedCodeStore.rename(code.uniqueId, input.text.toString())
                render()
            }
            .setNegativeButton(R.string.close, null)
            .show()
    }

    private fun showCode(code: SavedCode) {
        AlertDialog.Builder(this)
            .setTitle(R.string.saved_show_code)
            .setMessage(code.orderNumber ?: code.uniqueId)
            .setPositiveButton(R.string.close, null)
            .show()
    }

    private fun share(code: SavedCode) {
        startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).apply {
            type = "text/plain"
            putExtra(Intent.EXTRA_TEXT, code.publicLink)
        }, getString(R.string.saved_share)))
    }

    private fun removeFiles(code: SavedCode) {
        offlineFileStore.deletePackage(code.uniqueId)
        savedCodeStore.setStatus(code.uniqueId, DownloadStatus.QUEUED)
        render()
    }

    private fun removeCode(code: SavedCode) {
        offlineFileStore.deletePackage(code.uniqueId)
        savedCodeStore.remove(code.uniqueId)
        render()
    }
}
