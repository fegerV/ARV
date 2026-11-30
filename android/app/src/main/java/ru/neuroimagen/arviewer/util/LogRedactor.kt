package ru.neuroimagen.arviewer.util

/**
 * Redacts technical values before they are written to logs/crash reports.
 *
 * Diagnostic hygiene ONLY: not a server-side control and not a guarantee that
 * arbitrary text is safe. UI code must keep rendering fixed localized strings
 * (see QrScannerActivity.showInvalidQrMessage), never raw QR/network payloads.
 */
object LogRedactor {

    private val STACK_FRAME = Regex("""(?m)^\s*at\s+[^\n]{0,200}""")
    private val CAUSED_BY = Regex("""(?i)\bCaused by:\s*[^\n]{0,200}""")
    private val TECH_EXCEPTION = Regex(
        """(?i)\b(?:java\.(?:net|io|lang)\.[A-Za-z0-9_.$]+|okhttp3\.[A-Za-z0-9_.$]+|retrofit2\.[A-Za-z0-9_.$]+|androidx\.media3\.[A-Za-z0-9_.$]+|com\.google\.exoplayer2\.[A-Za-z0-9_.$]+)(?::[^\n]{0,200})?""",
    )

    private val SECRET_QUERY = Regex(
        """(?i)([?&](?:token|access_token|refresh_token|id_token|key|api_key|apikey|sig|signature|auth|authorization|password|passwd|pwd|secret|client_secret|code|session)=)[^&\s]+""",
    )
    private val AUTH_HEADER = Regex("""(?i)\b(authorization\s*[:=]\s*)(?:bearer\s+)?[^\s,;]+""")
    private val BEARER_TOKEN = Regex("""(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}""")

    private val EMAIL = Regex("""[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}""")
    private val LONG_ID = Regex("""\b[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\b""")

    private val URL = Regex("""(?:https?|arv)://[^\s"'<>]+""", RegexOption.IGNORE_CASE)
    private val HOST = Regex(
        """\b(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}(?::\d{2,5})?(?:/[^\s"'<>]*)?""",
    )
    private val IPV4 = Regex("""\b(?:\d{1,3}\.){3}\d{1,3}(?::\d{2,5})?\b""")
    private val IPV6 = Regex(
        """\b(?:[0-9A-Fa-f]{1,4}:){3,7}[0-9A-Fa-f]{0,4}\b|\b[0-9A-Fa-f]{0,4}::[0-9A-Fa-f:]{1,39}\b""",
    )
    private val HOST_PORT = Regex("""\b[A-Za-z0-9.-]+:\d{2,5}\b""")

    private val CARD = Regex("""\b(?:\d[ -]?){13,19}\b""")
    private val PHONE = Regex("""(?:\+\d{1,3}[\s-]?)?(?:\(?\d{3}\)?[\s-]?)\d{3}[\s-]?\d{2}[\s-]?\d{2}""")

    private const val MAX_LEN = 500

    fun redactForLog(value: String?): String {
        if (value.isNullOrBlank()) return ""
        return value
            .let { STACK_FRAME.replace(it, "[stack]") }
            .let { CAUSED_BY.replace(it, "Caused by: [exception]") }
            .let { TECH_EXCEPTION.replace(it, "[exception]") }
            .let { AUTH_HEADER.replace(it, "$1[redacted]") }
            .let { BEARER_TOKEN.replace(it, "[redacted]") }
            .let { SECRET_QUERY.replace(it, "$1[redacted]") }
            .let { EMAIL.replace(it, "[email]") }
            .let { LONG_ID.replace(it, "[id]") }
            .let { URL.replace(it, "[url]") }
            .let { IPV4.replace(it, "[ip]") }
            .let { IPV6.replace(it, "[ip]") }
            .let { HOST.replace(it, "[host]") }
            .let { HOST_PORT.replace(it, "[host]") }
            .let { CARD.replace(it, "[card]") }
            .let { PHONE.replace(it, "[phone]") }
            .take(MAX_LEN)
    }
}
