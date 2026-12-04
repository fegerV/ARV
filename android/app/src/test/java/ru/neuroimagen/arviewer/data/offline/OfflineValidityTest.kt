package ru.neuroimagen.arviewer.data.offline

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import ru.neuroimagen.arviewer.data.model.ViewerManifest
import ru.neuroimagen.arviewer.data.model.ViewerManifestVideo

class OfflineValidityTest {

    private val now = 1_700_000_000_000L
    private val validity = OfflineValidity { now }

    @Test
    fun `backend ready status is playable and other statuses fail closed`() {
        for (status in listOf("active", "ready")) {
            assertTrue(status, validity.isUsable(manifest(status, "2099-01-01")))
            assertFalse(status, validity.isUsable(manifest(status, "2000-01-01")))
            assertFalse(status, validity.isUsable(manifest(status, "2099-01-01", "2000-01-01")))
        }
        for (status in listOf("archived", "inactive", "deactivated", "expired", "deleted", "unknown", "")) {
            assertFalse(status, validity.isUsable(manifest(status, "2099-01-01")))
        }
    }

    @Test
    fun `active and unexpired manifest is usable`() {
        assertTrue(validity.isUsable(manifest(status = "active", expires = "2099-01-01T00:00:00")))
    }

    @Test
    fun `expired marker is rejected`() {
        assertFalse(validity.isUsable(manifest(status = "active", expires = "2000-01-01T00:00:00")))
        assertFalse(validity.isUsable(manifest(status = "active", expires = "2000-01-01T00:00:00Z")))
    }

    @Test
    fun `offline validity deadline is honoured`() {
        assertFalse(
            validity.isUsable(
                manifest(
                    status = "active",
                    expires = "2099-01-01T00:00:00",
                    offlineUntil = "2000-01-01T00:00:00",
                ),
            ),
        )
    }

    @Test
    fun `deactivated content is never usable offline`() {
        assertFalse(validity.isUsable(manifest(status = "inactive", expires = "2099-01-01T00:00:00")))
    }

    @Test
    fun `malformed timestamp cannot grant an unlimited offline licence`() {
        assertFalse(validity.isUsable(manifest(status = "active", expires = "not-a-date")))
    }

    @Test
    fun `timezone offset and fractional seconds determine the actual deadline`() {
        val check = OfflineValidity { 1_700_000_000_000L } // 2023-11-14T22:13:20Z
        assertFalse(check.isUsable(manifest("active", "2023-11-15T00:13:19.999999+02:00")))
        assertTrue(check.isUsable(manifest("active", "2023-11-15T00:13:20.001+02:00")))
    }

    private fun manifest(
        status: String,
        expires: String,
        offlineUntil: String? = null,
    ) = ViewerManifest(
        manifestVersion = "1.0",
        uniqueId = "id",
        orderNumber = "42",
        markerImageUrl = "https://example.com/marker.jpg",
        photoUrl = "https://example.com/photo.jpg",
        video = ViewerManifestVideo(1, "Demo", "https://example.com/video.mp4"),
        expiresAt = expires,
        status = status,
        offlineValidUntil = offlineUntil,
    )
}
