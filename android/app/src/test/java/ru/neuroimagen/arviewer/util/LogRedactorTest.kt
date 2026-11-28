package ru.neuroimagen.arviewer.util

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class LogRedactorTest {

    @Test
    fun `redacts urls secrets emails and uuids`() {
        val input = "GET https://api.example.test/v?token=SECRET123&email=bot@example.com " +
            "id=1d3e5f6a-1a2b-4c3d-8e4f-9a0b1c2d3e4f"
        val redacted = LogRedactor.redactForLog(input)

        assertFalse(redacted.contains("api.example.test"))
        assertFalse(redacted.contains("SECRET123"))
        assertFalse(redacted.contains("bot@example.com"))
        assertFalse(redacted.contains("1d3e5f6a-1a2b-4c3d"))
        assertTrue(redacted.contains("[url]"))
        assertTrue(redacted.contains("[email]"))
        assertTrue(redacted.contains("[id]"))
    }

    @Test
    fun `handles null and blank input`() {
        assertTrue(LogRedactor.redactForLog(null).isEmpty())
        assertTrue(LogRedactor.redactForLog("   ").isEmpty())
    }
}
