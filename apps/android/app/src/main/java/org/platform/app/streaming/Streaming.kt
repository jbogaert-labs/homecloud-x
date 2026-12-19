package org.platform.app.streaming

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import org.platform.app.PlatformApp
import org.platform.app.api.StreamingOverview
import org.platform.app.api.StreamingPin
import org.platform.app.api.StreamingPinIn
import org.platform.app.api.StreamingService

/**
 * Streaming (plugin streaming, 0.11.0; docs/streaming.md). De grote diensten (Netflix, Prime
 * Video, Apple TV, Disney+, ...) laten zich niet inbedden en spelen alleen met DRM in hun eigen
 * app: de app start daarom die app. Op Android TV eerst de tv-app van de dienst (andere
 * pakketnaam, bv. com.netflix.ninja). Staat ze er niet op, dan het webadres: Android geeft dat aan
 * de app van de dienst als die de link claimt, anders aan de browser. Lukt ook dat niet, dan de
 * Play Store.
 */
object Streaming {
    /** null als de plugin uit staat (404) of de server niet te bereiken is. */
    suspend fun overview(app: PlatformApp): StreamingOverview? = try {
        app.api.get("/api/v1/streaming", StreamingOverview.serializer())
    } catch (e: Exception) {
        null
    }

    suspend fun addPin(app: PlatformApp, link: String): StreamingPin =
        app.api.send("POST", "/api/v1/streaming/pins", StreamingPinIn.serializer(), StreamingPinIn(link.trim()), StreamingPin.serializer())!!

    suspend fun removePin(app: PlatformApp, id: String) {
        app.api.call("DELETE", "/api/v1/streaming/pins/$id").close()
    }

    /** De pakketten om te proberen, in volgorde (puur, PureTest): op een tv eerst de tv-app. */
    fun candidates(s: StreamingService, tv: Boolean): List<String> =
        (if (tv) listOf(s.android_tv, s.android) else listOf(s.android, s.android_tv))
            .filter { it.isNotBlank() }
            .distinct()

    /** De uitleg in de taal van het toestel (puur). */
    fun noteOf(s: StreamingService, english: Boolean): String = if (english && s.note_en.isNotEmpty()) s.note_en else s.note

    /** Staat de app van de dienst op dit toestel? */
    fun installed(context: Context, s: StreamingService, tv: Boolean): Boolean =
        candidates(s, tv).any { launchIntent(context, it, tv) != null }

    private fun launchIntent(context: Context, pkg: String, tv: Boolean): Intent? {
        val pm = context.packageManager
        return (if (tv) pm.getLeanbackLaunchIntentForPackage(pkg) else null) ?: pm.getLaunchIntentForPackage(pkg)
    }

    /** De dienst openen: zijn app, anders het webadres, anders de Play Store. */
    fun open(context: Context, s: StreamingService, tv: Boolean): Boolean {
        for (pkg in candidates(s, tv)) {
            val intent = launchIntent(context, pkg, tv) ?: continue
            if (start(context, intent)) return true
        }
        if (s.web.isNotEmpty() && view(context, s.web)) return true
        val pkg = candidates(s, tv).firstOrNull() ?: return false
        return view(context, "market://details?id=$pkg") || view(context, "https://play.google.com/store/apps/details?id=$pkg")
    }

    /** Een bewaarde speler: de link zelf, die Android aan de app van de dienst geeft (Spotify,
     * YouTube, ...) of anders aan de browser. */
    fun openPin(context: Context, pin: StreamingPin): Boolean = view(context, pin.link) || view(context, pin.url)

    private fun view(context: Context, url: String): Boolean =
        start(context, Intent(Intent.ACTION_VIEW, Uri.parse(url)))

    private fun start(context: Context, intent: Intent): Boolean = try {
        context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        true
    } catch (e: ActivityNotFoundException) {
        false
    } catch (e: SecurityException) {
        false
    }
}

