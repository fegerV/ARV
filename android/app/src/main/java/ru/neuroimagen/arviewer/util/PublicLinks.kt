package ru.neuroimagen.arviewer.util

import ru.neuroimagen.arviewer.data.offline.SavedCode

/**
 * Canonical, user-facing link for an AR code.
 *
 * The same value is used for QR encoding and sharing so a scanned code always
 * resolves to the public viewer page on ar.neuroimagen.ru.
 */
object PublicLinks {

    private const val VIEW_URL = "https://ar.neuroimagen.ru/view/"

    fun canonical(uniqueId: String): String = VIEW_URL + uniqueId.trim()

    fun forUniqueId(uniqueId: String): String = canonical(uniqueId)

    fun canonical(code: SavedCode): String = canonical(code.uniqueId)
}
