package ru.neuroimagen.arviewer.data.offline

import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class SavedCodeMigrationTest {
    @get:Rule val temp = TemporaryFolder()

    @Test fun `release 110 obfuscated fields survive upgrade and subsequent writes`() {
        val index = temp.newFile("saved_codes.json")
        // Field mapping verified against the signed 1.1.0 APK (SavedCode -> w6.z).
        index.writeText("""[{"a":"legacy-id","b":"Our holiday","c":"42","d":"/view/legacy-id","e":100,"f":200,"g":300,"h":true,"i":"unknown-obfuscated-enum"}]""")
        val store = SavedCodeStore(index)
        val code = store.all().single()
        assertEquals("legacy-id", code.uniqueId)
        assertEquals("Our holiday", code.displayName)
        assertEquals("42", code.orderNumber)
        assertTrue(code.isFavorite)
        assertEquals(100L, code.addedAtMillis)
        assertEquals(200L, code.lastOpenedAtMillis)
        assertEquals(300L, code.lastUpdatedAtMillis)
        assertEquals(DownloadStatus.QUEUED, code.status)
        store.setStatus(code.uniqueId, DownloadStatus.READY)
        assertEquals("Our holiday", SavedCodeStore(index).all().single().displayName)
        assertTrue(index.readText().contains("\"uniqueId\""))
    }
}
