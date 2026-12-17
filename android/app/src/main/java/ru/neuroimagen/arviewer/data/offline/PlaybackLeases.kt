package ru.neuroimagen.arviewer.data.offline

import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicInteger

/**
 * Tracks offline generations that a live playback session is still reading.
 *
 * Cleanup must never remove a file another screen is playing, so a generation
 * under lease is skipped and re-examined on the next cleanup pass. Leases are
 * in-process only: after a process restart nothing is playing, and leftovers
 * become collectable again.
 */
class PlaybackLeases {

    private val counts = ConcurrentHashMap<String, AtomicInteger>()

    /** Registers one reader of [generation] (`null` = legacy layout). */
    fun acquire(uniqueId: String, generation: String?): Lease {
        val key = key(uniqueId, generation)
        counts.computeIfAbsent(key) { AtomicInteger() }.incrementAndGet()
        return Handle { release(key) }
    }

    fun isLeased(uniqueId: String, generation: String?): Boolean =
        (counts[key(uniqueId, generation)]?.get() ?: 0) > 0

    /** Generations of [uniqueId] that at least one session is currently reading. */
    fun leasedGenerations(uniqueId: String): Set<String?> =
        counts.entries
            .filter { (key, value) -> value.get() > 0 && key.startsWith(prefix(uniqueId)) }
            .mapTo(mutableSetOf()) { (key, _) ->
                key.removePrefix(prefix(uniqueId)).ifEmpty { null }
            }

    private fun release(key: String) {
        val counter = counts[key] ?: return
        if (counter.decrementAndGet() <= 0) counts.remove(key, counter)
    }

    private fun prefix(uniqueId: String) = "$uniqueId\u0000"

    private fun key(uniqueId: String, generation: String?) = prefix(uniqueId) + (generation ?: "")

    /** Idempotent handle; closing twice must not release somebody else's lease. */
    fun interface Lease : AutoCloseable {
        override fun close()
    }

    private class Handle(private val onClose: () -> Unit) : Lease {
        private val closed = java.util.concurrent.atomic.AtomicBoolean()
        override fun close() {
            if (closed.compareAndSet(false, true)) onClose()
        }
    }
}
