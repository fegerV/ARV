package ru.neuroimagen.arviewer.data.offline

import com.google.gson.Gson
import com.google.gson.JsonParser
import java.io.File

/**
 * Small JSON index of saved AR codes. Dedupe key is the immutable UUID.
 */
class SavedCodeStore(
    private val file: File,
    private val gson: Gson = Gson(),
) {
    private val lock = Any()

    fun all(): List<SavedCode> = synchronized(lock) {
        if (!file.exists()) return emptyList()
        try {
            JsonParser.parseString(file.readText()).asJsonArray.mapNotNull { item ->
                runCatching {
                    val json = item.asJsonObject
                    val status = (json.get("status") ?: json.get("i"))?.asString
                    json.remove("i")
                    json.addProperty("status", DownloadStatus.entries.firstOrNull { it.name == status }?.name ?: "QUEUED")
                    val code = gson.fromJson(json, SavedCode::class.java)
                    require(!code.uniqueId.isNullOrBlank())
                    // 1.1.0 generated titles from order numbers. Keep real user names.
                    val name = code.displayName.orEmpty()
                    code.copy(displayName = if (name == code.orderNumber || name == code.uniqueId || name == "AR-???") "" else name,
                        publicLink = code.publicLink ?: "https://ar.neuroimagen.ru/view/${code.uniqueId}")
                }.getOrNull()
            }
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
