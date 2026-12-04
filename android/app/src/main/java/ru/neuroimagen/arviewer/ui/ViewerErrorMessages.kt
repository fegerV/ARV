package ru.neuroimagen.arviewer.ui

import androidx.annotation.StringRes
import ru.neuroimagen.arviewer.R
import ru.neuroimagen.arviewer.data.model.ContentUnavailableReason
import ru.neuroimagen.arviewer.data.model.ViewerError

/**
 * Maps [ViewerError] to string resource IDs for user-facing messages.
 */
object ViewerErrorMessages {

    /** A message built only from string resources — no exception/HTTP text. */
    data class UserMessage(
        @StringRes val resId: Int,
        val formatArgs: List<Any> = emptyList(),
    )

    /**
     * Single source of truth for user-facing error text.
     *
     * Never reads [ViewerError.Network.msg] or [ViewerError.Server.msg]: those
     * fields are for redacted logs only and may contain URLs/tokens/IPs.
     */
    fun userMessage(error: ViewerError?): UserMessage = when (error) {
        is ViewerError.Unavailable -> UserMessage(getReasonResId(error.reason))
        is ViewerError.Network -> UserMessage(R.string.error_network_offline)
        is ViewerError.Server -> when {
            error.code >= 500 -> UserMessage(R.string.error_service_unavailable)
            error.code == 400 -> UserMessage(R.string.error_invalid_unique_id)
            else -> UserMessage(R.string.error_content_not_active)
        }

        is ViewerError.DeviceNotSupported -> UserMessage(R.string.error_device_not_supported)
        is ViewerError.ArCoreInstallRequested -> UserMessage(R.string.error_arcore_install_requested)
        is ViewerError.ArCoreUserDeclined -> UserMessage(R.string.error_arcore_user_declined)
        is ViewerError.ArCoreSdkTooOld -> UserMessage(R.string.error_arcore_sdk_too_old)
        is ViewerError.ArCoreSessionFailed -> UserMessage(R.string.error_arcore_session)
        is ViewerError.CameraPermissionDenied -> UserMessage(R.string.error_camera_required)
        is ViewerError.Storage -> UserMessage(
            R.string.error_storage_insufficient,
            listOf(megabytes(error.requiredBytes), megabytes(error.availableBytes)),
        )
        null -> UserMessage(R.string.error_unknown)
    }

    /** One decimal is enough for a storage hint; the unit stays in the string. */
    private fun megabytes(bytes: Long): String =
        String.format(java.util.Locale.US, "%.1f", bytes / (1024.0 * 1024.0))

    /**
     * Whether the error is retryable (user can tap "Retry").
     *
     * Device-not-supported and SDK-too-old are permanent; everything
     * else can potentially be resolved by retrying or installing ARCore.
     */
    fun isRetryable(error: ViewerError): Boolean = when (error) {
        is ViewerError.DeviceNotSupported,
        is ViewerError.ArCoreSdkTooOld -> false
        else -> true
    }

    @Deprecated("Use userMessage(error) — it never formats technical values into UI text")
    fun getMessageResId(error: ViewerError): Int = userMessage(error).resId

    fun getReasonResId(reason: ContentUnavailableReason): Int = when (reason) {
        ContentUnavailableReason.INVALID_UNIQUE_ID -> R.string.error_invalid_unique_id
        ContentUnavailableReason.NOT_FOUND -> R.string.error_not_found
        ContentUnavailableReason.SUBSCRIPTION_EXPIRED -> R.string.error_subscription_expired
        ContentUnavailableReason.CONTENT_NOT_ACTIVE -> R.string.error_content_not_active
        ContentUnavailableReason.MARKER_IMAGE_NOT_AVAILABLE -> R.string.error_marker_not_available
        ContentUnavailableReason.MARKER_STILL_GENERATING -> R.string.error_marker_still_generating
        ContentUnavailableReason.NO_PLAYABLE_VIDEO -> R.string.error_no_playable_video
        ContentUnavailableReason.UNKNOWN -> R.string.error_unknown
    }
}
