package org.platform.app.telefoon

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.platform.app.PlatformApp
import org.platform.app.find.SseEvent
import org.platform.app.find.SseReader
import java.io.IOException
import java.util.concurrent.TimeUnit

/** Het platform kent deze telefoon niet (meer): ontkoppeld of verwijderd op het web. */
class PhoneGone : Exception("Deze telefoon is niet meer gekoppeld")

@Serializable
data class PhoneRegisterIn(
    val install_id: String,
    val name: String,
    val model: String,
    val os: String,
    val app_version: String,
)

@Serializable
data class PhoneRef(val id: String, val name: String = "")

@Serializable
data class PhoneRegistered(val device: PhoneRef, val token: String, val created: Boolean = false, val folder: String = "Telefoon")

@Serializable
data class PhoneMedia(val app: String = "", val title: String = "", val artist: String = "", val playing: Boolean = false)

@Serializable
data class PhoneState(
    val battery: Int? = null,
    val charging: Boolean? = null,
    val network: String? = null,
    val notifications: Boolean? = null,
    val app_version: String? = null,
    val media: PhoneMedia? = null,
    val media_known: Boolean = false,
)

/** Een melding van deze telefoon zoals het platform ze krijgt. */
@Serializable
data class PhoneNote(
    val key: String,
    val app: String = "",
    val app_name: String = "",
    val title: String = "",
    val text: String = "",
    val at: Long = 0,
    val can_reply: Boolean = false,
    val can_dismiss: Boolean = true,
    val actions: List<String> = emptyList(),
)

@Serializable
data class PhoneNotes(val all: Boolean = false, val posted: List<PhoneNote> = emptyList(), val removed: List<String> = emptyList())

/** Iets dat de app speelt, als speler voor de afstandsbediening (PUT /device/player). */
@Serializable
data class PhonePlayer(
    val name: String = "",
    val kind: String = "app",
    val page: String = "",
    val status: String = "idle",
    val title: String = "",
    val subtitle: String = "",
    val position: Double? = null,
    val duration: Double? = null,
    val volume: Double? = null,
    val can: List<String> = emptyList(),
)

@Serializable
data class PlayItem(val kind: String, val id: String, val title: String = "")

/**
 * Een opdracht van het platform (event "opdracht"): ring, stop, media, volume, clipboard, url,
 * dismiss, reply, action, file, sync, of player (de afstandsbediening voor de muziek van de app).
 */
@Serializable
data class PhoneCommand(
    val id: String = "",
    val kind: String,
    val action: String = "",
    val text: String = "",
    val key: String = "",
    val index: Int? = null,
    val name: String = "",
    val size: Long? = null,
    val url: String = "",
    val value: Double? = null,
    val item: PlayItem? = null,
)

// --- De afstandsbediening (met de login van de app) ---

@Serializable
data class RemotePlayer(
    val id: String,
    val name: String,
    val kind: String = "browser",
    val page: String = "",
    val status: String = "idle",
    val title: String = "",
    val subtitle: String = "",
    val position: Double? = null,
    val duration: Double? = null,
    val volume: Double? = null,
    val can: List<String> = emptyList(),
    val device_id: String? = null,
)

@Serializable
data class ControlIn(val action: String, val value: Double? = null, val item: PlayItem? = null)

/**
 * De API van Telefoon koppelen (plugin telefoon van het platform). Koppelen en de
 * afstandsbediening gaan met de login van de app; de stroom, de meldingen en de stand met de eigen
 * sleutel van deze telefoon (Authorization: Bearer tp_...).
 */
object TelefoonApi {
    const val BASE = "/api/v1/telefoon"
    val json = Json { ignoreUnknownKeys = true; explicitNulls = false; encodeDefaults = true }
    private val jsonType = "application/json".toMediaType()

    suspend fun register(app: PlatformApp, body: PhoneRegisterIn): PhoneRegistered =
        app.api.send("POST", "$BASE/devices", PhoneRegisterIn.serializer(), body, PhoneRegistered.serializer())
            ?: throw IOException("Leeg antwoord")

    suspend fun players(app: PlatformApp): List<RemotePlayer> =
        app.api.get("$BASE/players", kotlinx.serialization.builtins.ListSerializer(RemotePlayer.serializer()))

    suspend fun control(app: PlatformApp, sid: String, body: ControlIn) {
        app.api.send<ControlIn, Unit>("POST", "$BASE/players/$sid/control", ControlIn.serializer(), body, null)
    }

    private fun request(app: PlatformApp, token: String, method: String, path: String, body: String?): Request =
        Request.Builder()
            .url(app.api.url(BASE + path))
            .header("Authorization", "Bearer $token")
            .method(method, body?.toRequestBody(jsonType))
            .build()

    /** "Deze telefoon kennen we niet (meer)"? (puur, getest in PureTest) */
    fun gone(status: Int, body: String): Boolean = status == 401 && body.contains("\"telefoon_token\"")

    private fun message(body: String): String? = runCatching {
        val detail = json.parseToJsonElement(body).jsonObject["detail"]
        if (detail is JsonObject) detail["message"]?.jsonPrimitive?.contentOrNull else detail?.jsonPrimitive?.contentOrNull
    }.getOrNull()

    private suspend fun call(app: PlatformApp, method: String, path: String, body: String?) =
        withContext(Dispatchers.IO) {
            val token = app.session.phoneToken ?: throw PhoneGone()
            app.api.http.newCall(request(app, token, method, path, body)).execute().use { res ->
                val text = res.body?.string().orEmpty()
                if (gone(res.code, text)) throw PhoneGone()
                if (!res.isSuccessful) throw IOException(message(text) ?: "HTTP ${res.code}")
            }
        }

    suspend fun state(app: PlatformApp, state: PhoneState) =
        call(app, "POST", "/device/state", json.encodeToString(PhoneState.serializer(), state))

    suspend fun notes(app: PlatformApp, notes: PhoneNotes) =
        call(app, "POST", "/device/notifications", json.encodeToString(PhoneNotes.serializer(), notes))

    suspend fun player(app: PlatformApp, player: PhonePlayer?) =
        if (player == null) call(app, "DELETE", "/device/player", null)
        else call(app, "PUT", "/device/player", json.encodeToString(PhonePlayer.serializer(), player))

    /** Ontkoppeld in de app: het platform vergeet de sleutel. */
    suspend fun off(app: PlatformApp) = call(app, "DELETE", "/device", null)

    /**
     * De open stroom met deze sleutel: leest tot de server ze sluit (na een uur), de verbinding
     * wegvalt of de coroutine stopt. De server pingt om de 25 s: 90 s niets is een dode verbinding.
     */
    suspend fun stream(app: PlatformApp, token: String, onEvent: suspend (SseEvent) -> Unit) {
        val client = app.api.http.newBuilder().readTimeout(90, TimeUnit.SECONDS).build()
        val call = client.newCall(request(app, token, "GET", "/device/stream", null))
        coroutineScope {
            val reading = launch(Dispatchers.IO) {
                call.execute().use { res ->
                    if (!res.isSuccessful) {
                        val text = res.body?.string().orEmpty()
                        if (gone(res.code, text)) throw PhoneGone()
                        throw IOException(message(text) ?: "HTTP ${res.code}")
                    }
                    val source = res.body?.source() ?: throw IOException("Leeg antwoord")
                    val reader = SseReader()
                    while (true) {
                        val line = source.readUtf8Line() ?: break
                        reader.line(line)?.let { onEvent(it) }
                    }
                }
            }
            try {
                reading.join()
            } finally {
                call.cancel()
            }
        }
    }
}
