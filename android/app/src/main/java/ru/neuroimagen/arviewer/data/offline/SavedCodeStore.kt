package ru.neuroimagen.arviewer.data.offline

import com.google.gson.Gson
import com.google.gson.reflect.TypeToken
import java.io.File

/**
 * Small JSON index of saved AR codes. Dedupe key is the immutable UUID.
 */
class SavedCodeStore(
    private val file: File,
    private val gson: Gson = Gson(),
) {
    private val type = object : TypeToken<MutableList<SavedCode>>() {}.type
    private val lock = Any()

    fun all(): List<SavedCode> = synchronized(lock) {
        if (!file.exists()) return emptyList()
        try {
            gson.fromJson<MutableList<SavedCode>>(file.readText(), type)?.map { code ->
                // 1.1.0 generated titles from order numbers. Keep real user names.
                if (code.displayName == code.orderNumber || code.displayName == code.uniqueId || code.displayName == "AR-код")
                    code.copy(displayName = "") else code
            }.orEmpty()
        } catch (_: Exception) {
            emptyList() // never break startup on a damaged index
        }
    }

    fun find(uniqueId: String): SavedCode? = all().firstOrNull { it.uniqueId == uniqueId }

    fun save(code: SavedCode) {
        synchronized(lock) {
            val items = all().toMutableList()
            val index = items.indexOfFirst { it.uniqueId == code.uniqueId }
            if (index >= 0) items[index] = code else items.add(code)
            write(items)
        }
    }

    fun markOpened(uniqueId: String, atMillis: Long) {
        update(uniqueId) { it.lastOpenedAtMillis = atMillis }
    }

    fun setStatus(uniqueId: String, status: DownloadStatus, updatedAtMillis: Long? = null) {
        update(uniqueId) {
            it.status = status
            if (updatedAtMillis != null) it.lastUpdatedAtMillis = updatedAtMillis
        }
    }

    fun rename(uniqueId: String, name: String) {
        update(uniqueId) { it.displayName = name.take(120) }
    }

    fun setFavorite(uniqueId: String, favorite: Boolean) {
        update(uniqueId) { it.isFavorite = favorite }
    }

    fun remove(uniqueId: String) {
        synchronized(lock) { write(all().filterNot { it.uniqueId == uniqueId }.toMutableList()) }
    }

    private fun update(uniqueId: String, change: (SavedCode) -> Unit) {
        synchronized(lock) {
            val items = all().toMutableList()
            items.firstOrNull { it.uniqueId == uniqueId }?.let(change)
            write(items)
        }
    }

    private fun write(items: MutableList<SavedCode>) {
        val temp = File(file.parentFile, "${file.name}.part")
        temp.writeText(gson.toJson(items))
        check(OfflineFileStore(file.parentFile!!).commit(temp, file)) { "Cannot save code index" }
    }
}
