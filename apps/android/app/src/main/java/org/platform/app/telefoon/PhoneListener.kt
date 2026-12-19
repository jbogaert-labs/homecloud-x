package org.platform.app.telefoon

import android.app.Notification
import android.app.RemoteInput
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.media.session.MediaController
import android.media.session.MediaSessionManager
import android.media.session.PlaybackState
import android.os.Bundle
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import androidx.core.app.NotificationManagerCompat

/**
 * Telefoon koppelen (0.10.0): de meldingen van deze telefoon lezen (met toestemming van de
 * gebruiker: Instellingen → Toegang tot meldingen) en naar het platform sturen, zodat de web-app
 * ze rechtsonder toont. Dezelfde toestemming geeft toegang tot de mediasessies van andere apps
 * (Spotify, YouTube, ...): zo bedient de web-app de muziek op de telefoon.
 */
class PhoneListener : NotificationListenerService() {
    override fun onListenerConnected() {
        instance = this
        Telefoon.listenerReady(applicationContext)
    }

    override fun onListenerDisconnected() {
        if (instance === this) instance = null
    }

    override fun onNotificationPosted(sbn: StatusBarNotification) {
        Telefoon.posted(applicationContext, sbn)
    }

    override fun onNotificationRemoved(sbn: StatusBarNotification) {
        Telefoon.removed(applicationContext, sbn.key)
    }

    override fun onDestroy() {
        if (instance === this) instance = null
        super.onDestroy()
    }

    companion object {
        @Volatile
        var instance: PhoneListener? = null
            private set

        fun hasAccess(context: Context): Boolean =
            NotificationManagerCompat.getEnabledListenerPackages(context).contains(context.packageName)

        fun component(context: Context) = ComponentName(context, PhoneListener::class.java)

        /** De meldingen die nu op de telefoon staan en naar het platform mogen. */
        fun current(context: Context): List<PhoneNote> {
            val l = instance ?: return emptyList()
            return runCatching { l.activeNotifications.orEmpty().mapNotNull { note(context, it) } }.getOrDefault(emptyList())
        }

        private fun find(key: String): StatusBarNotification? =
            runCatching { instance?.activeNotifications?.firstOrNull { it.key == key } }.getOrNull()

        /** Wegklikken (zoals vegen op de telefoon). */
        fun dismiss(key: String): Boolean {
            val l = instance ?: return false
            return runCatching { l.cancelNotification(key) }.isSuccess
        }

        /** Een knop van de melding (de knoppen zonder tekstveld, in dezelfde volgorde als `actions`). */
        fun action(key: String, index: Int): Boolean {
            val n = find(key)?.notification ?: return false
            val a = plainActions(n).getOrNull(index) ?: return false
            return runCatching { a.actionIntent?.send() }.isSuccess
        }

        /** Antwoorden met de knop die een tekstveld heeft (berichten-apps). */
        fun reply(context: Context, key: String, text: String): Boolean {
            val n = find(key)?.notification ?: return false
            val a = replyAction(n) ?: return false
            val inputs = a.remoteInputs ?: return false
            val intent = Intent()
            val results = Bundle()
            inputs.forEach { results.putCharSequence(it.resultKey, text) }
            RemoteInput.addResultsToIntent(inputs, intent, results)
            return runCatching { a.actionIntent.send(context, 0, intent) }.isSuccess
        }

        private fun replyAction(n: Notification): Notification.Action? =
            n.actions?.firstOrNull { a -> a.remoteInputs?.any { it.allowFreeFormInput } == true }

        private fun plainActions(n: Notification): List<Notification.Action> =
            n.actions.orEmpty().filter { it.remoteInputs.isNullOrEmpty() && it.title != null }.take(MAX_ACTIONS)

        /** De melding zoals het platform ze krijgt, of null als ze niet hoort te gaan. */
        fun note(context: Context, sbn: StatusBarNotification): PhoneNote? {
            val n = sbn.notification ?: return null
            val extras = n.extras
            val title = extras.getCharSequence(Notification.EXTRA_TITLE)?.toString().orEmpty()
            val text = (extras.getCharSequence(Notification.EXTRA_BIG_TEXT) ?: extras.getCharSequence(Notification.EXTRA_TEXT))
                ?.toString().orEmpty()
            if (!forward(
                    pkg = sbn.packageName,
                    own = context.packageName,
                    ongoing = sbn.isOngoing,
                    summary = (n.flags and Notification.FLAG_GROUP_SUMMARY) != 0,
                    secret = n.visibility == Notification.VISIBILITY_SECRET,
                    title = title,
                    text = text,
                )
            ) {
                return null
            }
            val label = runCatching {
                val pm = context.packageManager
                pm.getApplicationLabel(pm.getApplicationInfo(sbn.packageName, 0)).toString()
            }.getOrDefault("")
            return PhoneNote(
                key = sbn.key.take(300),
                app = sbn.packageName.take(200),
                app_name = label.take(100),
                title = title.take(300),
                text = text.take(2000),
                at = sbn.postTime,
                can_reply = replyAction(n) != null,
                can_dismiss = sbn.isClearable,
                actions = plainActions(n).map { it.title.toString().take(60) },
            )
        }

        /**
         * Gaat deze melding naar het platform? (puur, getest in PureTest) Niet die van deze app zelf,
         * geen lopende (muziek, downloads, navigatie), geen samenvatting van een groep, geen
         * geheime (vergrendelscherm: "geheim") en geen lege.
         */
        fun forward(pkg: String, own: String, ongoing: Boolean, summary: Boolean, secret: Boolean, title: String, text: String): Boolean =
            pkg != own && !ongoing && !summary && !secret && (title.isNotBlank() || text.isNotBlank())

        private const val MAX_ACTIONS = 5

        // --- De mediasessie van een andere app (dezelfde toestemming) ---

        /** De mediasessie die de telefoon nu toont (die bovenaan), of null zonder toegang. */
        fun mediaController(context: Context): MediaController? = runCatching {
            context.getSystemService(MediaSessionManager::class.java)
                ?.getActiveSessions(component(context))
                ?.firstOrNull()
        }.getOrNull()

        fun media(context: Context): PhoneMedia? {
            val c = mediaController(context) ?: return null
            val meta = c.metadata
            val title = meta?.getString(android.media.MediaMetadata.METADATA_KEY_TITLE).orEmpty()
            val artist = meta?.getString(android.media.MediaMetadata.METADATA_KEY_ARTIST).orEmpty()
            val label = runCatching {
                val pm = context.packageManager
                pm.getApplicationLabel(pm.getApplicationInfo(c.packageName, 0)).toString()
            }.getOrDefault(c.packageName)
            if (title.isEmpty() && c.playbackState == null) return null
            return PhoneMedia(
                app = label.take(100),
                title = title.take(300),
                artist = artist.take(300),
                playing = c.playbackState?.state == PlaybackState.STATE_PLAYING,
            )
        }
    }
}
