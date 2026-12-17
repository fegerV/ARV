package ru.neuroimagen.arviewer.data.offline

import java.io.File

/**
 * Free-space probe, injectable so unit tests never touch the host filesystem
 * and so the preflight can be exercised without a nearly full device.
 */
fun interface StorageSpace {
    /** Usable bytes in the volume holding [directory]; [Long.MAX_VALUE] = unknown. */
    fun usableBytes(directory: File): Long
}

class DeviceStorageSpace : StorageSpace {
    override fun usableBytes(directory: File): Long = runCatching {
        android.os.StatFs(directory.absolutePath).availableBytes
    }.getOrDefault(Long.MAX_VALUE)
}
