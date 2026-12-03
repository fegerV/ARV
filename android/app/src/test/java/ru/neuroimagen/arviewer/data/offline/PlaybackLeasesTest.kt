package ru.neuroimagen.arviewer.data.offline

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PlaybackLeasesTest {

    @Test
    fun `nested readers keep the generation until the last release`() {
        val leases = PlaybackLeases()
        val first = leases.acquire("id", "g1")
        val second = leases.acquire("id", "g1")
        assertTrue(leases.isLeased("id", "g1"))

        first.close()
        assertTrue("one reader is still playing", leases.isLeased("id", "g1"))
        second.close()
        assertFalse(leases.isLeased("id", "g1"))
    }

    @Test
    fun `closing twice does not release another session`() {
        val leases = PlaybackLeases()
        val a = leases.acquire("id", "g1")
        leases.acquire("id", "g1")
        a.close()
        a.close()
        assertTrue(leases.isLeased("id", "g1"))
    }

    @Test
    fun `legacy layout is leased separately from named generations`() {
        val leases = PlaybackLeases()
        leases.acquire("id", null)
        assertTrue(leases.isLeased("id", null))
        assertFalse(leases.isLeased("id", "g1"))
        assertTrue(leases.leasedGenerations("id").contains(null))
        assertFalse(leases.isLeased("other", null))
    }
}
