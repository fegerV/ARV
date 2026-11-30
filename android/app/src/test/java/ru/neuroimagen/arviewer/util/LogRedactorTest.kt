package ru.neuroimagen.arviewer.util

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class LogRedactorTest {

    @Test
    fun `redacts URL with scheme host port and path`() {
        val r = LogRedactor.redactForLog("GET https://api.example.test:8443/v1/manifest?x=1")
        assertFalse(r.contains("api.example.test"))
        assertFalse(r.contains("8443"))
        assertTrue(r.contains("[url]"))
    }

    @Test
    fun `redacts standalone email`() {
        val r = LogRedactor.redactForLog("Please contact bot@example.com about the QR")
        assertFalse(r.contains("bot@example.com"))
        assertTrue(r.contains("[email]"))
    }

    @Test
    fun `redacts standalone uuid`() {
        val r = LogRedactor.redactForLog("id=1d3e5f6a-1a2b-4c3d-8e4f-9a0b1c2d3e4f")
        assertFalse(r.contains("1d3e5f6a-1a2b-4c3d"))
        assertTrue(r.contains("[id]"))
    }

    @Test
    fun `redacts secret query parameters without a URL`() {
        val r = LogRedactor.redactForLog("callback ?token=SECRET123&key=KEY456&sig=SIG789&password=PWD000")
        assertFalse(r.contains("SECRET123"))
        assertFalse(r.contains("KEY456"))
        assertFalse(r.contains("SIG789"))
        assertFalse(r.contains("PWD000"))
    }

    @Test
    fun `redacts Authorization header and bearer token`() {
        val r = LogRedactor.redactForLog("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.signature")
        assertFalse(r.contains("eyJhbGciOiJIUzI1NiJ9"))
        assertTrue(r.contains("[redacted]"))
    }

    @Test
    fun `redacts domain without protocol`() {
        val r = LogRedactor.redactForLog("Could not reach api.example.test/v1/check")
        assertFalse(r.contains("api.example.test"))
        assertTrue(r.contains("[host]"))
    }

    @Test
    fun `redacts IPv4 and IPv6 with ports`() {
        val ipv4 = LogRedactor.redactForLog("connect /192.168.1.10:8000 failed")
        val ipv6 = LogRedactor.redactForLog("connect fe80::1:443 timed out")
        assertFalse(ipv4.contains("192.168.1.10"))
        assertFalse(ipv6.contains("fe80::1"))
    }

    @Test
    fun `redacts technical exception text`() {
        val input = listOf(
            "java.net.UnknownHostException: Unable to resolve host api.example.test",
            "retrofit2.HttpException: HTTP 401 Unauthorized https://api.example.test/v1?token=SECRET",
            "androidx.media3.exoplayer.ExoPlaybackException: errorCodeName=IO_ERROR",
            "at okhttp3.internal.http.RealInterceptorChain.proceed(RealInterceptorChain.kt:123)",
        ).joinToString("\n")
        val r = LogRedactor.redactForLog(input)
        assertFalse(r.contains("UnknownHostException"))
        assertFalse(r.contains("HttpException"))
        assertFalse(r.contains("ExoPlaybackException"))
        assertFalse(r.contains("RealInterceptorChain"))
        assertFalse(r.contains("api.example.test"))
        assertFalse(r.contains("SECRET"))
        assertTrue(r.contains("[exception]"))
    }

    @Test
    fun `redacts phone and card numbers`() {
        val r = LogRedactor.redactForLog("call +7 900 123-45-67 or card 4111 1111 1111 1111")
        assertFalse(r.contains("123-45-67"))
        assertFalse(r.contains("4111 1111"))
    }

    @Test
    fun `combined input keeps email outside URL`() {
        val r = LogRedactor.redactForLog(
            "GET https://api.example.test/v?token=SECRET123 email bot@example.com " +
                "id=1d3e5f6a-1a2b-4c3d-8e4f-9a0b1c2d3e4f",
        )
        assertFalse(r.contains("api.example.test"))
        assertFalse(r.contains("SECRET123"))
        assertFalse(r.contains("bot@example.com"))
        assertFalse(r.contains("1d3e5f6a-1a2b-4c3d"))
        assertTrue(r.contains("[url]"))
        assertTrue(r.contains("[email]"))
        assertTrue(r.contains("[id]"))
    }

    @Test
    fun `handles null blank and long input`() {
        assertTrue(LogRedactor.redactForLog(null).isEmpty())
        assertTrue(LogRedactor.redactForLog("   ").isEmpty())
        assertEquals(500, LogRedactor.redactForLog("x".repeat(1000)).length)
    }
}
