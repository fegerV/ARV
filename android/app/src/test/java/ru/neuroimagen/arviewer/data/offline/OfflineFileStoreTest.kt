package ru.neuroimagen.arviewer.data.offline

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class OfflineFileStoreTest {

    @get:Rule
    val temp = TemporaryFolder()

    private val uniqueId = "1d3e5f6a-1a2b-4c3d-8e4f-9a0b1c2d3e4f"

    @Test
    fun `keys never contain path separators or user input`() {
        val key = OfflineFileStore.keyFor("../../etc/passwd")
        assertFalse(key.contains("/"))
        assertFalse(key.contains(".."))
        assertEquals(32, key.length)
    }

    @Test
    fun `commit renames part only after verification`() {
        val store = OfflineFileStore(temp.newFolder("store"))
        val target = store.videoFile(uniqueId, "rev-1")
        val part = store.partFile(target)
        part.writeBytes(byteArrayOf(1, 2, 3))

        assertTrue(store.commit(part, target))
        assertFalse(part.exists())
        assertTrue(target.exists())
        assertTrue(OfflineFileStore.matches(target, 3L, null))
        assertFalse(OfflineFileStore.matches(target, 4L, null))
    }

    @Test
    fun `checksum mismatch rejects the file`() {
        val store = OfflineFileStore(temp.newFolder("store"))
        val file = File(store.packageDir(uniqueId), "marker.bin")
        file.writeBytes(byteArrayOf(7, 8, 9))
        val sum = OfflineFileStore.sha256(file)
        assertTrue(OfflineFileStore.matches(file, 3L, sum))
        assertFalse(OfflineFileStore.matches(file, 3L, "deadbeef"))
    }
}
