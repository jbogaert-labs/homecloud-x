package org.platform.app.kaarten

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import java.text.Normalizer

@Serializable
data class CardData(
    val nummer: String = "",
    val codetype: String = "",
    val kaartnummer: String? = null,
    val kleur: String? = null,
    val notities: String? = null,
    val foto: String? = null,
)

/** Van wie een gedeelde kaart is, en of je ze mag wijzigen. */
@Serializable
data class CardShared(val owner: String = "", val write: Boolean = false)

@Serializable
data class ShopCard(
    val id: String,
    val title: String,
    val data: CardData = CardData(),
    val shared: CardShared? = null,
    val favorite: Boolean = false,
    val used_at: String? = null,
) {
    val editable: Boolean get() = shared == null || shared.write
}

/** Iets wat op het toestel gebeurde en nog naar het platform moet (POST …/winkelkaarten/sync). */
@Serializable
data class CardChange(
    val id: String,
    val op: String,
    val title: String? = null,
    val data: JsonObject? = null,
    val on: Boolean = true,
    val at: String? = null,
)

@Serializable
data class CardSyncIn(val changes: List<CardChange>)

@Serializable
data class CardResult(val id: String, val op: String, val ok: Boolean, val code: String? = null)

@Serializable
data class CardSyncOut(val results: List<CardResult> = emptyList(), val items: List<ShopCard> = emptyList())

/**
 * Alles over de kaarten op dit toestel. `sending` is wat onderweg is naar het platform: dat blijft
 * staan tot het antwoord er is, en gaat anders nog eens (de server maakt van dezelfde nieuwe kaart
 * geen tweede). Wat intussen gebeurt, komt in `pending`.
 */
@Serializable
data class CardState(
    val owner: String = "",
    val cards: List<ShopCard> = emptyList(),
    val sending: List<CardChange> = emptyList(),
    val pending: List<CardChange> = emptyList(),
    /** De plugin stond aan bij de laatste keer dat het platform antwoordde */
    val available: Boolean = false,
) {
    val waiting: Int get() = sending.size + pending.size
}

/** Het rekenwerk, zonder Android (getest in KaartenTest). */
object CardLogic {
    const val BATCH = 500

    private fun JsonObject.text(key: String): String? = (get(key) as? JsonPrimitive)?.contentOrNull

    fun json(data: CardData): JsonObject = JsonObject(
        mapOf(
            "nummer" to JsonPrimitive(data.nummer),
            "codetype" to JsonPrimitive(data.codetype),
            "kaartnummer" to (data.kaartnummer?.let(::JsonPrimitive) ?: JsonNull),
            "kleur" to (data.kleur?.let(::JsonPrimitive) ?: JsonNull),
            "notities" to (data.notities?.let(::JsonPrimitive) ?: JsonNull),
            "foto" to (data.foto?.let(::JsonPrimitive) ?: JsonNull),
        ),
    )

    /** Alleen de velden die anders zijn: wat een gezinslid intussen wijzigde, blijft zo staan. */
    fun edit(old: ShopCard, title: String, data: CardData): CardChange? {
        val was = json(old.data)
        val fields = json(data).filter { (k, v) -> v != was[k] }
        if (fields.isEmpty() && title == old.title) return null
        return CardChange(old.id, "edit", title.takeIf { it != old.title }, fields.takeIf { it.isNotEmpty() }?.let(::JsonObject))
    }

    private fun merge(data: CardData, fields: JsonObject?): CardData {
        if (fields == null) return data
        fun pick(key: String, old: String?) = if (key in fields) fields.text(key) else old
        return CardData(
            nummer = pick("nummer", data.nummer).orEmpty(),
            codetype = pick("codetype", data.codetype).orEmpty(),
            kaartnummer = pick("kaartnummer", data.kaartnummer),
            kleur = pick("kleur", data.kleur),
            notities = pick("notities", data.notities),
            foto = pick("foto", data.foto),
        )
    }

    /** Wat de server met deze wijziging zal doen, maar dan nu al op het toestel. */
    fun apply(cards: List<ShopCard>, c: CardChange): List<ShopCard> = when (c.op) {
        "new" -> cards.filter { it.id != c.id } + ShopCard(c.id, c.title.orEmpty(), merge(CardData(), c.data))
        "delete" -> cards.filter { it.id != c.id }
        else -> cards.map { x ->
            when {
                x.id != c.id -> x
                c.op == "edit" -> x.copy(title = c.title ?: x.title, data = merge(x.data, c.data))
                c.op == "favorite" -> x.copy(favorite = c.on)
                c.op == "used" -> x.copy(used_at = listOfNotNull(x.used_at, c.at).maxOrNull())
                else -> x
            }
        }
    }

    /** Een wijziging erbij: in de rij en meteen zichtbaar. */
    fun add(s: CardState, c: CardChange): CardState {
        val cards = apply(s.cards, c)
        val same = s.pending.filter { it.id == c.id }
        // Een kaart die het platform nooit zag en weer weg is: niets te melden
        if (c.op == "delete" && same.any { it.op == "new" }) return s.copy(cards = cards, pending = s.pending - same.toSet())
        // Van "gebruikt" en "favoriet" telt alleen de laatste
        val rest = if (c.op == "used" || c.op == "favorite") s.pending.filterNot { it.id == c.id && it.op == c.op } else s.pending
        return s.copy(cards = cards, pending = rest + c)
    }

    /** Klaarzetten om te sturen; wat vorige keer onderweg bleef, gaat eerst. */
    fun take(s: CardState): CardState =
        if (s.sending.isNotEmpty()) s else s.copy(sending = s.pending.take(BATCH), pending = s.pending.drop(BATCH))

    /** Het antwoord: de lijst van het platform, met daarop wat intussen op het toestel gebeurde. */
    fun done(s: CardState, out: CardSyncOut): CardState =
        s.copy(cards = s.pending.fold(out.items, ::apply), sending = emptyList(), available = true)

    // --- de lijst -------------------------------------------------------------------------------

    private val ACCENTS = Regex("\\p{Mn}+")
    private val OTHER = Regex("[^\\p{L}\\p{N}]+")

    fun fold(s: String): String =
        Normalizer.normalize(s, Normalizer.Form.NFKD).replace(ACCENTS, "").lowercase().replace(OTHER, " ").trim()

    data class Groups(val favorites: List<ShopCard>, val recent: List<ShopCard>, val rest: List<ShopCard>)

    /** Favorieten, de laatst gebruikte en de rest op naam, zoals in de webapp (model.ts). */
    fun group(cards: List<ShopCard>, query: String = ""): Groups {
        val q = fold(query)
        val digits = query.filterNot { it.isWhitespace() || it == '-' }
        val found = cards.filter { c ->
            query.isBlank() || (q.isNotEmpty() && (q in fold(c.title) || q in fold(c.data.notities.orEmpty()))) ||
                (digits.length > 2 && digits in "${c.data.nummer} ${c.data.kaartnummer.orEmpty()}")
        }.sortedBy { fold(it.title) }
        val favorites = found.filter { it.favorite }
        val recent = found.filter { !it.favorite && it.used_at != null }.sortedByDescending { it.used_at }.take(4)
        return Groups(favorites, recent, found - favorites.toSet() - recent.toSet())
    }

    val COLORS = listOf("#1d4ed8", "#0e7490", "#15803d", "#a16207", "#c2410c", "#b91c1c", "#be185d", "#7e22ce", "#334155")

    /** De kleur van een kaart; zonder gekozen kleur dezelfde als in de webapp bij die naam. */
    fun color(title: String, chosen: String?): Int {
        val hex = chosen?.takeIf { Regex("#[0-9a-fA-F]{6}").matches(it) }
            ?: COLORS[(title.codePoints().toArray().fold(0L) { h, c -> (h * 31 + c) and 0xFFFFFFFFL } % COLORS.size).toInt()]
        return (0xFF000000L or hex.drop(1).toLong(16)).toInt()
    }

    /** Witte letters op deze kleur? Het hoogste contrast (WCAG). */
    fun lightInk(argb: Int): Boolean {
        fun part(shift: Int): Double {
            val v = ((argb shr shift) and 0xFF) / 255.0
            return if (v <= 0.04045) v / 12.92 else Math.pow((v + 0.055) / 1.055, 2.4)
        }
        val l = 0.2126 * part(16) + 0.7152 * part(8) + 0.0722 * part(0)
        return 1.05 / (l + 0.05) >= (l + 0.05) / 0.05
    }
}
