package io.trae.xianyu.ui.util

import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone

private val isoFormats = listOf(
    "yyyy-MM-dd'T'HH:mm:ss.SSSZ",
    "yyyy-MM-dd'T'HH:mm:ssZ",
    "yyyy-MM-dd'T'HH:mm:ss"
)

fun parseIsoToMillis(iso: String): Long? {
    return try {
        var t = iso.trim()
        val frac = Regex("\\.(\\d+)").find(t)
        if (frac != null) {
            val ms = frac.groupValues[1].take(3).padEnd(3, '0')
            t = t.replaceRange(frac.range, ".$ms")
        }
        t = t.replace("Z", "+0000")
        t = Regex("([+-])(\\d{2}):(\\d{2})$").replace(t) { m ->
            m.groupValues[1] + m.groupValues[2] + m.groupValues[3]
        }
        for (pattern in isoFormats) {
            val sdf = SimpleDateFormat(pattern, Locale.US)
            sdf.timeZone = TimeZone.getTimeZone("UTC")
            sdf.parse(t)?.let { return it.time }
        }
        null
    } catch (_: Exception) {
        null
    }
}

fun relativeTime(iso: String): String {
    val ms = parseIsoToMillis(iso) ?: return iso
    val diff = System.currentTimeMillis() - ms
    return when {
        diff < 0 -> "刚刚"
        diff < 60_000L -> "刚刚"
        diff < 3_600_000L -> "${diff / 60_000L}分钟前"
        diff < 86_400_000L -> "${diff / 3_600_000L}小时前"
        diff < 30L * 86_400_000L -> "${diff / 86_400_000L}天前"
        else -> SimpleDateFormat("yyyy-MM-dd", Locale.getDefault()).format(Date(ms))
    }
}

fun formatPriceRange(min: Double?, max: Double?): String {
    return when {
        min != null && max != null -> "¥${fmt(min)} ~ ¥${fmt(max)}"
        min != null -> "¥${fmt(min)} 起"
        max != null -> "≤ ¥${fmt(max)}"
        else -> ""
    }
}

private fun fmt(v: Double): String {
    return if (v % 1.0 == 0.0) v.toLong().toString() else v.toString()
}
