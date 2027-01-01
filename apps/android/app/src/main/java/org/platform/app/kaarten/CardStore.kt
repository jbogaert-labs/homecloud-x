package org.platform.app.kaarten

import android.content.Context
import android.util.Log
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.MapSerializer
import kotlinx.serialization.builtins.serializer
import org.platform.app.PlatformApp
import org.platform.app.api.ApiException
import org.platform.app.api.FileNode
import org.platform.app.api.UserOut
import java.io.File
import java.io.IOException
import java.time.Instant
import java.time.temporal.ChronoUnit
import java.util.UUID

@Serializable
private data class PreviewsIn(val node_ids: List<String>)

@Serializable
private data class Preview(val thumb: String? = null, val large: String? = null)

@Serializable
private data class CardFolder(val folder_id: String)

@Serializable
private data class CardFiles(val items: List<FileNode> = emptyList())

/**
 * De winkelkaarten op dit toestel (filesDir/kaarten, niet in de back-up van Google): alles werkt
 * zonder internet. Een wijziging staat er meteen, en gaat naar het platform zodra dat kan: bij het
 * openen, en anders met WorkManager als er weer verbinding is, ook met de app dicht.
 */
object CardStore {
    private const val TAG = "Winkelkaarten"
    private const val API = "/api/v1/thuis/winkelkaarten"
    private val flow = MutableStateFlow<CardState?>(null)
    private val syncing = Mutex()

    enum class Sync { OK, OFFLINE, OFF, FAILED, REFUSED }

    private fun dir(context: Context) = File(context.filesDir, "kaarten")

    private fun file(context: Context) = File(dir(context), "kaarten.json")

    fun photo(context: Context, node: String): File = File(dir(context), "foto-${node.filter { it.isLetterOrDigit() || it == '-' }}")

    /** De kaarten van wie nu ingelogd is. */
    @Synchronized
    fun state(app: PlatformApp): StateFlow<CardState?> {
        if (flow.value == null) flow.value = read(app)
        val now = flow.value!!
        val user = app.session.userId
        // Iemand anders logde in nadat de vorige login verliep: diens kaarten zijn niet van deze
        if (now.owner.isNotEmpty() && user != null && now.owner != owner(app, user)) clear(app)
        return flow.asStateFlow()
    }

    private fun owner(app: PlatformApp, user: String) = "${app.session.server.orEmpty().trimEnd('/')}|$user"

    private fun read(app: PlatformApp): CardState {
        val f = file(app)
        if (!f.exists()) return CardState()
        return try {
            app.api.json.decodeFromString(CardState.serializer(), f.readText())
        } catch (e: Exception) {
            Log.w(TAG, "Kaarten onleesbaar, opnieuw ophalen", e)
            CardState()
        }
    }

    @Synchronized
    private fun update(app: PlatformApp, change: (CardState) -> CardState): CardState {
        val now = change(state(app).value ?: CardState())
        // Eerst een nieuw bestand, dan hernoemen: een app die halverwege stopt, verliest niets
        dir(app).mkdirs()
        val tmp = File(dir(app), "kaarten.json.nieuw")
        tmp.outputStream().use { out ->
            out.write(app.api.json.encodeToString(CardState.serializer(), now).toByteArray())
            out.fd.sync()
        }
        if (!tmp.renameTo(file(app))) throw IOException("kaarten.json")
        flow.value = now
        return now
    }

    /** Uitloggen: alles van dit account van het toestel. */
    @Synchronized
    fun clear(app: PlatformApp) {
        WorkManager.getInstance(app).cancelUniqueWork(CardWorker.NAME)
        dir(app).deleteRecursively()
        flow.value = CardState()
    }

    private suspend fun change(app: PlatformApp, c: CardChange?) {
        if (c == null) return
        withContext(Dispatchers.IO) { update(app) { CardLogic.add(it, c) } }
        CardWorker.enqueue(app)
    }

    suspend fun create(app: PlatformApp, title: String, data: CardData): String {
        val id = UUID.randomUUID().toString()
        change(app, CardChange(id, "new", title, CardLogic.json(data)))
        return id
    }

    suspend fun edit(app: PlatformApp, old: ShopCard, title: String, data: CardData) = change(app, CardLogic.edit(old, title, data))

    suspend fun delete(app: PlatformApp, id: String) = change(app, CardChange(id, "delete"))

    suspend fun favorite(app: PlatformApp, id: String, on: Boolean) = change(app, CardChange(id, "favorite", on = on))

    suspend fun used(app: PlatformApp, id: String) =
        change(app, CardChange(id, "used", at = Instant.now().truncatedTo(ChronoUnit.SECONDS).toString().replace("Z", "+00:00")))

    /** Wat klaarstaat naar het platform, en de lijst van het platform terug. */
    suspend fun sync(app: PlatformApp): Sync = syncing.withLock {
        if (!app.session.loggedIn) return@withLock Sync.FAILED
        withContext(Dispatchers.IO) {
            try {
                val user = app.session.userId
                    ?: app.api.get("/api/v1/auth/me", UserOut.serializer()).id.also { app.session.userId = it }
                val mine = owner(app, user)
                var refused = false
                do {
                    val todo = update(app) { CardLogic.take(it).copy(owner = mine) }
                    val out = app.api.send("POST", "$API/sync", CardSyncIn.serializer(), CardSyncIn(todo.sending), CardSyncOut.serializer())!!
                    // Intussen uitgelogd: niets meer bewaren
                    if (app.session.userId != user) return@withContext Sync.FAILED
                    refused = refused || out.results.any { !it.ok }
                    val now = update(app) { CardLogic.done(it, out) }
                } while (now.pending.isNotEmpty())
                runCatching { photos(app) }.onFailure { Log.i(TAG, "Foto's later", it) }
                if (refused) Sync.REFUSED else Sync.OK
            } catch (e: ApiException) {
                when {
                    e.status == 404 || e.status == 403 -> {
                        update(app) { it.copy(available = false) }
                        Sync.OFF
                    }
                    // Het platform begrijpt dit niet en zal het nooit begrijpen: anders blijft alles erachter steken
                    e.status == 422 -> {
                        Log.w(TAG, "Wijzigingen geweigerd", e)
                        update(app) { it.copy(sending = emptyList()) }
                        Sync.REFUSED
                    }
                    else -> Sync.FAILED
                }
            } catch (e: IOException) {
                Sync.OFFLINE
            }
        }
    }

    /** De eigen foto's op het toestel, zodat ze er ook zonder internet zijn. */
    private suspend fun photos(app: PlatformApp) {
        val want = state(app).value?.cards.orEmpty().mapNotNull { it.data.foto }.distinct()
        val keep = want.map { photo(app, it).name }.toSet()
        dir(app).listFiles { f -> f.name.startsWith("foto-") && f.name !in keep }?.forEach { it.delete() }
        val missing = want.filter { !photo(app, it).exists() }
        if (missing.isEmpty()) return
        for (part in missing.chunked(100)) {
            val found = app.api.send(
                "POST", "/api/v1/previews", PreviewsIn.serializer(), PreviewsIn(part),
                MapSerializer(String.serializer(), Preview.serializer()),
            ).orEmpty()
            for ((node, p) in found) {
                val url = p.large ?: p.thumb ?: continue
                val tmp = File(dir(app), "nieuw-foto")
                app.api.call("GET", url).use { res -> tmp.outputStream().use { res.body!!.byteStream().copyTo(it) } }
                tmp.renameTo(photo(app, node))
            }
        }
    }

    /** Een eigen foto: in de map van de kaart (Bestanden → Thuis → Winkelkaarten). Met verbinding. */
    suspend fun addPhoto(app: PlatformApp, context: Context, id: String, uri: android.net.Uri) {
        // De kaart moet er op het platform eerst zijn
        when (sync(app)) {
            Sync.OK, Sync.REFUSED -> {}
            else -> throw IOException("offline")
        }
        val folder = app.api.send("POST", "$API/$id/map", Unit.serializer(), Unit, CardFolder.serializer())!!.folder_id
        val node = org.platform.app.ui.upload(app, context, folder, uri)
        val card = state(app).value?.cards?.find { it.id == id } ?: return
        edit(app, card, card.title, card.data.copy(foto = node.id))
        sync(app)
    }
}

/** Stuurt wat klaarstaat zodra er verbinding is, ook met de app dicht. */
class CardWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result = when (CardStore.sync(applicationContext as PlatformApp)) {
        CardStore.Sync.OFFLINE -> Result.retry()
        // Het platform is even in de war (5xx): een paar keer, daarna bij het openen van de kaarten
        CardStore.Sync.FAILED -> if (runAttemptCount < 5) Result.retry() else Result.failure()
        else -> Result.success()
    }

    companion object {
        const val NAME = "kaarten.sync"

        fun enqueue(context: Context) {
            val req = OneTimeWorkRequestBuilder<CardWorker>()
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork(NAME, ExistingWorkPolicy.REPLACE, req)
        }
    }
}
