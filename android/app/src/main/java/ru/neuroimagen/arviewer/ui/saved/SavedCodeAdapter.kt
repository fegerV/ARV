package ru.neuroimagen.arviewer.ui.saved

import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import androidx.recyclerview.widget.DiffUtil
import androidx.recyclerview.widget.ListAdapter
import androidx.recyclerview.widget.RecyclerView
import coil.load
import ru.neuroimagen.arviewer.R
import ru.neuroimagen.arviewer.data.offline.DownloadStatus
import ru.neuroimagen.arviewer.data.offline.SavedCode
import ru.neuroimagen.arviewer.databinding.ItemSavedCodeBinding
import java.io.File

/**
 * Grid card list for the "My codes" gallery.
 *
 * Only the preview file resolution is delegated to the host activity; all
 * visible text comes from string resources and the UUID/order never becomes
 * the card title.
 */
class SavedCodeAdapter(
    private val actions: Actions,
    private val previewFile: (SavedCode) -> File?,
) : ListAdapter<SavedCode, SavedCodeAdapter.CodeViewHolder>(DiffCallback) {

    interface Actions {
        fun onPrimaryAction(code: SavedCode)
        fun onMore(code: SavedCode)
        fun onPreview(code: SavedCode)
    }

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): CodeViewHolder {
        val binding = ItemSavedCodeBinding.inflate(
            LayoutInflater.from(parent.context),
            parent,
            false,
        )
        return CodeViewHolder(binding)
    }

    override fun onBindViewHolder(holder: CodeViewHolder, position: Int) {
        holder.bind(getItem(position))
    }

    inner class CodeViewHolder(
        private val binding: ItemSavedCodeBinding,
    ) : RecyclerView.ViewHolder(binding.root) {

        fun bind(code: SavedCode) {
            val context = itemView.context
            binding.textSavedTitle.text = code.displayName
                .takeIf { it.isNotBlank() }
                ?: context.getString(R.string.saved_title_fallback)
            binding.textSavedSubtitle.visibility = View.GONE

            binding.textSavedStatus.text = context.getString(
                when (code.status) {
                    DownloadStatus.READY -> R.string.saved_status_ready
                    DownloadStatus.DOWNLOADING -> R.string.saved_status_downloading
                    DownloadStatus.FAILED -> R.string.saved_status_failed
                    DownloadStatus.EXPIRED -> R.string.saved_status_expired
                    else -> R.string.saved_status_queued
                }
            )
            binding.imageSavedFavorite.visibility =
                if (code.isFavorite) View.VISIBLE else View.GONE

            val preview = previewFile(code)
            binding.imageSavedPreview.load(preview) {
                memoryCacheKey("${preview?.absolutePath}:${preview?.lastModified()}")
                placeholder(R.drawable.ic_saved_placeholder)
                error(R.drawable.ic_saved_placeholder)
                crossfade(true)
            }

            val isReady = code.status == DownloadStatus.READY
            binding.buttonSavedPrimary.text = context.getString(
                if (isReady) R.string.saved_open else R.string.saved_download
            )
            binding.buttonSavedPrimary.setOnClickListener { actions.onPrimaryAction(code) }
            binding.imageSavedPreview.setOnClickListener { actions.onPreview(code) }
            binding.buttonSavedMore.setOnClickListener { actions.onMore(code) }
        }
    }

    private object DiffCallback : DiffUtil.ItemCallback<SavedCode>() {
        override fun areItemsTheSame(oldItem: SavedCode, newItem: SavedCode): Boolean =
            oldItem.uniqueId == newItem.uniqueId

        override fun areContentsTheSame(oldItem: SavedCode, newItem: SavedCode): Boolean =
            oldItem == newItem
    }
}
