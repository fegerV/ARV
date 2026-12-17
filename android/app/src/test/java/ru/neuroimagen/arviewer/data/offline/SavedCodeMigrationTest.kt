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

    @Test fun `canonical 110 index keeps favorites names and ready status`() {
        val index = temp.newFile("saved_codes.json")
        index.writeText(
            """[
              {"uniqueId":"keep-me","displayName":"My favourite","orderNumber":"42",
               "publicLink":"https://ar.neuroimagen.ru/view/keep-me","addedAtMillis":100,
               "lastOpenedAtMillis":200,"lastUpdatedAtMillis":300,"isFavorite":true,"status":"READY"},
              {"uniqueId":"order-title","displayName":"42","orderNumber":"42",
               "publicLink":"https://ar.neuroimagen.ru/view/order-title","addedAtMillis":101,
               "isFavorite":true,"status":"QUEUED"},
              {"uniqueId":"old-link","displayName":"AR-???","orderNumber":"7",
               "publicLink":"/view/old-link","addedAtMillis":102,"status":"DOWNLOADING"},
              {"displayName":"broken entry without id"},
              {"uniqueId":"","displayName":"empty id"}
            ]""".trimIndent(),
        )

        val store = SavedCodeStore(index)
        val codes = store.all().associateBy { it.uniqueId }

        assertEquals(setOf("keep-me", "order-title", "old-link"), codes.keys)
        val kept = codes.getValue("keep-me")
        assertEquals("My favourite", kept.displayName)
        assertTrue(kept.isFavorite)
        assertEquals(DownloadStatus.READY, kept.status)
        assertEquals("https://ar.neuroimagen.ru/view/keep-me", kept.publicLink)
        assertEquals(100L, kept.addedAtMillis)

        // 1.1.0 generated the title from the order number; the real name is empty.
        assertEquals("", codes.getValue("order-title").displayName)
        assertTrue(codes.getValue("order-title").isFavorite)
        assertEquals("", codes.getValue("old-link").displayName)
        assertEquals(DownloadStatus.DOWNLOADING, codes.getValue("old-link").status)

        // Rewriting the migrated index keeps the user data intact.
        store.setFavorite("keep-me", false)
        val reloaded = SavedCodeStore(index).all().associateBy { it.uniqueId }
        assertEquals(setOf("keep-me", "order-title", "old-link"), reloaded.keys)
        assertEquals("My favourite", reloaded.getValue("keep-me").displayName)
        assertEquals(DownloadStatus.READY, reloaded.getValue("keep-me").status)
    }
}
