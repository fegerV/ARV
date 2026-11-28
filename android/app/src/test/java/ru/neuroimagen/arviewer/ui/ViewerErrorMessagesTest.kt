package ru.neuroimagen.arviewer.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import ru.neuroimagen.arviewer.R
import ru.neuroimagen.arviewer.data.model.ContentUnavailableReason
import ru.neuroimagen.arviewer.data.model.ViewerError

class ViewerErrorMessagesTest {

    @Test
    fun `isRetryable marks permanent device errors as non-retryable`() {
        assertFalse(ViewerErrorMessages.isRetryable(ViewerError.DeviceNotSupported))
        assertFalse(ViewerErrorMessages.isRetryable(ViewerError.ArCoreSdkTooOld))
    }

    @Test
    fun `isRetryable keeps network and recoverable errors retryable`() {
        assertTrue(ViewerErrorMessages.isRetryable(ViewerError.Network("offline")))
        assertTrue(ViewerErrorMessages.isRetryable(ViewerError.Unavailable(ContentUnavailableReason.NOT_FOUND)))
        assertTrue(ViewerErrorMessages.isRetryable(ViewerError.ArCoreInstallRequested))
    }

    @Test
    fun `userMessage never exposes technical details`() {
        val secretUrl = "https://api.example.test/view?token=SECRET&email=a@b.c"
        val network = ViewerErrorMessages.userMessage(ViewerError.Network(secretUrl))
        assertEquals(R.string.error_network_offline, network.resId)
        assertTrue(network.formatArgs.isEmpty())

        val server = ViewerErrorMessages.userMessage(ViewerError.Server(500, "boom"))
        assertEquals(R.string.error_service_unavailable, server.resId)
        assertTrue(server.formatArgs.isEmpty())

        assertEquals(
            R.string.error_invalid_unique_id,
            ViewerErrorMessages.userMessage(ViewerError.Server(400, "bad id")).resId,
        )
        assertEquals(
            R.string.error_camera_required,
            ViewerErrorMessages.userMessage(ViewerError.CameraPermissionDenied).resId,
        )
    }

    @Test
    fun `getMessageResId delegates to safe user message`() {
        assertEquals(
            ViewerErrorMessages.userMessage(ViewerError.Network("offline")).resId,
            ViewerErrorMessages.getMessageResId(ViewerError.Network("offline")),
        )
    }

    @Test
    fun `getReasonResId maps known unavailable reasons`() {
        assertEquals(
            R.string.error_invalid_unique_id,
            ViewerErrorMessages.getReasonResId(ContentUnavailableReason.INVALID_UNIQUE_ID)
        )
        assertEquals(
            R.string.error_marker_not_available,
            ViewerErrorMessages.getReasonResId(ContentUnavailableReason.MARKER_IMAGE_NOT_AVAILABLE)
        )
        assertEquals(
            R.string.error_unknown,
            ViewerErrorMessages.getReasonResId(ContentUnavailableReason.UNKNOWN)
        )
    }
}
