package ru.neuroimagen.arviewer.data.model

import org.junit.Assert.assertEquals
import org.junit.Test

class ArCoreCheckStateTest {

    @Test
    fun `maps availability names and fails closed`() {
        assertEquals(ArCoreCheckState.SUPPORTED_INSTALLED, ArCoreCheckState.fromName("SUPPORTED_INSTALLED"))
        assertEquals(ArCoreCheckState.UNSUPPORTED_DEVICE_NOT_CAPABLE, ArCoreCheckState.fromName("UNSUPPORTED_DEVICE_NOT_CAPABLE"))
        assertEquals(ArCoreCheckState.UNKNOWN_ERROR, ArCoreCheckState.fromName("SOMETHING_NEW"))
        assertEquals(ArCoreCheckState.UNKNOWN_ERROR, ArCoreCheckState.fromName(null))
    }
}
