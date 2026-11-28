package ru.neuroimagen.arviewer.util

/**
 * Redacts technical values before they are written to logs/crash reports.
 *
 * This is diagnostic hygiene only — it is not a server-side security control.
 */
object LogRedactor {

    private val URL = Regex("""(https?|arv)://[^\s"'<>]+""", RegexOption.IGNORE_CASE)
    private val EMAIL = Regex("""[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}""")
    private val LONG_ID = Regex("""\b[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\b""")
    private val SECRET_QUERY = Regex(
        """(?i)([?&](?:token|key|sig|signature|auth|access_token|password)=)[^&\s]+""",
    )

    fun redactForLog(value: String?): String {
        if (value.isNullOrBlank()) return ""
        return URL.replace(value, "[url]")
            .let { SECRET_QUERY.replace(it, "$1[redacted]") }
            .let { EMAIL.replace(it, "[email]") }
            .let { LONG_ID.replace(it, "[id]") }
            .take(500)
    }
}
