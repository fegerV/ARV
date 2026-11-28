package ru.neuroimagen.arviewer.data.offline

import com.google.gson.Gson
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class SavedCodeStoreTest {

    @get:Rule
    val temp = TemporaryFolder()

    private fun store(): SavedCodeStore = SavedCodeStore(File(temp.root, "saved_codes.json"), Gson())

    private fun code(id: String) = SavedCode(
        uniqueId = id,
        displayName = "Portrait",
        publicLink = "/view/$id",
        addedAtMillis = 100L,
    )

    @Test
    fun `saving the same UUID does not duplicate`() {
        val store = store()
        store.save(code("uuid-1"))
        store.save(code("uuid-1").copy(displayName = "Renamed"))
        assertEquals(1, store.all().size)
        assertEquals("Renamed", store.all().first().displayName)
    }

    @Test
    fun `state survives a new store instance`() {
        val file = File(temp.root, "saved_codes.json")
        val first = SavedCodeStore(file, Gson())
        first.save(code("uuid-2"))
        first.setFavorite("uuid-2", true)
        first.setStatus("uuid-2", DownloadStatus.READY, 200L)

        val reloaded = SavedCodeStore(file, Gson())
        val item = reloaded.find("uuid-2")!!
        assertTrue(item.isFavorite)
        assertEquals(DownloadStatus.READY, item.status)
        assertEquals(200L, item.lastUpdatedAtMillis)
    }

    @Test
    fun `remove keeps other codes`() {
        val store = store()
        store.save(code("uuid-3"))
        store.save(code("uuid-4"))
        store.remove("uuid-3")
        assertEquals(1, store.all().size)
        assertFalse(store.all().first().uniqueId == "uuid-3")
    }

    @Test
    fun `damaged index does not break startup`() {
        val file = File(temp.root, "broken.json")
        file.writeText("{not json")
        assertTrue(SavedCodeStore(file, Gson()).all().isEmpty())
    }
}
