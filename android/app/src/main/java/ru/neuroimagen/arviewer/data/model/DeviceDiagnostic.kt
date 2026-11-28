package ru.neuroimagen.arviewer.data.model

import com.google.gson.annotations.SerializedName

/** Supported ARCore check states reported by the client. */
enum class ArCoreCheckState(val apiValue: String) {
    SUPPORTED_INSTALLED("SUPPORTED_INSTALLED"),
    SUPPORTED_NOT_INSTALLED("SUPPORTED_NOT_INSTALLED"),
    SUPPORTED_APK_TOO_OLD("SUPPORTED_APK_TOO_OLD"),
    UNSUPPORTED_DEVICE_NOT_CAPABLE("UNSUPPORTED_DEVICE_NOT_CAPABLE"),
    UNKNOWN_CHECKING("UNKNOWN_CHECKING"),
    UNKNOWN_TIMED_OUT("UNKNOWN_TIMED_OUT"),
    UNKNOWN_ERROR("UNKNOWN_ERROR");

    companion object {
        /** Map ArCoreApk.Availability.name() to the wire enum, fail closed. */
        fun fromName(name: String?): ArCoreCheckState =
            entries.firstOrNull { it.name == name } ?: UNKNOWN_ERROR
    }
}

data class DeviceDiagnosticPayload(
    @SerializedName("event_id") val eventId: String,
    @SerializedName("installation_id") val installationId: String,
    @SerializedName("event_type") val eventType: String = "arcore_check",
    @SerializedName("app_version") val appVersion: String? = null,
    @SerializedName("version_code") val versionCode: Int? = null,
    @SerializedName("api_level") val apiLevel: Int? = null,
    @SerializedName("android_version") val androidVersion: String? = null,
    @SerializedName("manufacturer") val manufacturer: String? = null,
    @SerializedName("device_model") val deviceModel: String? = null,
    @SerializedName("arcore_version") val arcoreVersion: String? = null,
    @SerializedName("arcore_check") val arcoreCheck: String? = null,
    @SerializedName("arcore_session_result") val arcoreSessionResult: String? = null,
)
