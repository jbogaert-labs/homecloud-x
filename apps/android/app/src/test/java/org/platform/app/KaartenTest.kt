package org.platform.app

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.platform.app.kaarten.CardChange
import org.platform.app.kaarten.CardData
import org.platform.app.kaarten.CardLogic
import org.platform.app.kaarten.CardShared
import org.platform.app.kaarten.CardState
import org.platform.app.kaarten.CardSyncIn
import org.platform.app.kaarten.CardSyncOut
import org.platform.app.kaarten.CodeType
import org.platform.app.kaarten.Codes
import org.platform.app.kaarten.ShopCard
import java.io.File

/** Winkelkaarten op de JVM: wat getoond wordt, leest weer als hetzelfde nummer en type, en de rij
 * met wijzigingen van een toestel zonder internet. Alle nummers zijn verzonnen. */
class KaartenTest {
    private val json = Json { ignoreUnknownKeys = true; explicitNulls = false; encodeDefaults = true }

    // Dezelfde gevallen als de server en de webapp
    private val cases = json.parseToJsonElement(
        generateSequence(File("").absoluteFile) { it.parentFile }
            .map { File(it, "web/src/winkelkaarten/codes.fixture.json") }.first { it.exists() }.readText(),
    ).jsonArray.map { it.jsonObject }.map { c ->
        Triple(c["code"]!!.jsonPrimitive.content, c["number"]!!.jsonPrimitive.content, c["ok"]?.jsonPrimitive?.contentOrNull to c["error"]?.jsonPrimitive?.contentOrNull)
    }

    /** Het beeld van een scherm: de code met `px` pixels per vakje, ergens op een groter wit vlak. */
    private fun screen(m: Codes.Matrix, px: Int, left: Int = 0, top: Int = 0, width: Int = 0, height: Int = 0): Codes.Gray {
        val rows = if (m.linear) 60 else m.height * px
        val w = maxOf(width, left + m.width * px)
        val h = maxOf(height, top + rows)
        val argb = IntArray(w * h) { -1 }
        for (y in 0 until rows) for (x in 0 until m.width * px) {
            if (m[x / px, if (m.linear) 0 else y / px]) argb[(top + y) * w + left + x] = 0xFF000000.toInt()
        }
        return Codes.gray(argb, w, h)
    }

    @Test
    fun `dezelfde regels als de server`() {
        assertEquals(CodeType.entries.map { it.id }.toSet(), cases.mapNotNull { (code, _, r) -> code.takeIf { r.first != null } }.toSet())
        for ((code, number, result) in cases) {
            val (ok, error) = result
            assertEquals("$code ${number.take(40)}", error, Codes.problem(code, number))
            if (ok != null) assertEquals(ok, Codes.normal(code, number))
        }
    }

    @Test
    fun `een getoonde code leest weer in, met hetzelfde type`() {
        for ((code, number, result) in cases) {
            val ok = result.first ?: continue
            val m = Codes.encode(code, number)
            val hit = Codes.decode(screen(m, 3), thorough = true)
            assertEquals("$code ${number.take(40)}", Codes.Scan(CodeType.of(code)!!, ok), hit)
        }
    }

    @Test
    fun `ook uit een schermafbeelding, gekanteld en licht op donker`() {
        for (type in CodeType.entries) {
            val (_, number, r) = cases.first { it.first == type.id && it.third.first != null }
            val want = Codes.Scan(type, r.first!!)
            val m = Codes.encode(type.id, number)
            val px = 1080 / m.width // zoals CodeView: zo groot als het scherm breed is
            val shot = screen(m, px, left = (1080 - m.width * px) / 2, top = 250, width = 1080, height = 2200)
            assertEquals("${type.id} schermafbeelding", want, Codes.decode(shot, thorough = true))
            assertEquals("${type.id} gekanteld", want, Codes.decode(screen(m, 3).quarterTurn(), thorough = true))
        }
        val qr = screen(Codes.encode("qr", "TEST-0001"), 4)
        val negative = Codes.Gray(ByteArray(qr.data.size) { (255 - (qr.data[it].toInt() and 0xFF)).toByte() }, qr.width, qr.height)
        assertEquals("TEST-0001", Codes.decode(negative, thorough = true)?.number)
        assertNull(Codes.decode(Codes.Gray(ByteArray(300 * 300) { -1 }, 300, 300), thorough = true))
    }

    @Test
    fun `een streepjescode is een rij met een witte rand`() {
        val m = Codes.encode("ean13", "2000001234563")
        assertTrue(m.linear)
        assertEquals(1, m.height)
        assertEquals(95 + 22, m.width)
        assertFalse((0 until 11).any { m[it, 0] || m[m.width - 1 - it, 0] })
        assertTrue(m[11, 0] && m[m.width - 12, 0])
    }

    @Test
    fun `het type raden en het nummer leesbaar`() {
        assertEquals(CodeType.EAN13, Codes.guess("2 000001 234563"))
        assertEquals(CodeType.EAN8, Codes.guess("20001230"))
        assertEquals(CodeType.CODE128, Codes.guess("12345"))
        assertEquals(CodeType.QR, Codes.guess("é"))
        assertEquals("2 000001 234563", Codes.readable("2000001234563"))
        assertEquals("0000 1234 56", Codes.readable("0000123456"))
        assertEquals("A-1", Codes.readable("A-1"))
    }

    // --- zonder internet --------------------------------------------------------------------------

    private val ean = CardData("2000001234563", "ean13")
    private fun new(id: String, title: String) = CardChange(id, "new", title, CardLogic.json(ean))

    @Test
    fun `een kaart zonder internet staat er meteen en gaat later mee`() {
        var s = CardLogic.add(CardState(), new("a", "Testmarkt"))
        s = CardLogic.add(s, CardChange("a", "favorite", on = true))
        s = CardLogic.add(s, CardChange("a", "used", at = "2026-01-01T10:00:00+00:00"))
        s = CardLogic.add(s, CardChange("a", "used", at = "2026-01-02T10:00:00+00:00"))
        assertEquals(ShopCard("a", "Testmarkt", ean, favorite = true, used_at = "2026-01-02T10:00:00+00:00"), s.cards.single())
        assertEquals(listOf("new", "favorite", "used"), s.pending.map { it.op })

        // Onderweg, en het antwoord komt niet: alles blijft staan en gaat als hetzelfde nog eens
        val sent = CardLogic.take(s)
        assertEquals(3, sent.sending.size)
        assertEquals(sent, CardLogic.take(sent))
        // Intussen wijzigt iemand de naam: die gaat de volgende keer, en staat ook na het antwoord goed
        val more = CardLogic.add(sent, CardLogic.edit(sent.cards.single(), "Testmarkt 2", ean)!!)
        assertEquals(sent.sending, CardLogic.take(more).sending)
        val done = CardLogic.done(more, CardSyncOut(items = s.cards + ShopCard("b", "Van Bob", ean, CardShared("Bob"))))
        assertEquals(listOf("Testmarkt 2", "Van Bob"), done.cards.map { it.title })
        assertEquals(listOf("edit"), done.pending.map { it.op })
        assertTrue(done.sending.isEmpty() && done.available)
    }

    @Test
    fun `alleen gewijzigde velden gaan mee, en leegmaken ook`() {
        val card = ShopCard("a", "Testmarkt", ean.copy(notities = "x", kleur = "#1d4ed8"))
        assertNull(CardLogic.edit(card, "Testmarkt", card.data))
        val c = CardLogic.edit(card, "Testmarkt", card.data.copy(notities = null))!!
        assertNull(c.title)
        assertEquals(mapOf("notities" to JsonNull), c.data!!.toMap())
        val text = json.encodeToString(CardSyncIn.serializer(), CardSyncIn(listOf(c)))
        assertTrue(text, "\"data\":{\"notities\":null}" in text)
        assertFalse(text, "title" in text)
        assertEquals(CardData("2000001234563", "ean13", kleur = "#1d4ed8"), CardLogic.apply(listOf(card), c).single().data)
    }

    @Test
    fun `weggooien voor het platform de kaart zag meldt niets`() {
        val s = CardLogic.add(CardState(), new("a", "Testmarkt"))
        val gone = CardLogic.add(CardLogic.add(s, CardChange("a", "favorite")), CardChange("a", "delete"))
        assertEquals(CardState(), gone)
        // Was ze al onderweg, dan moet het weggooien wel mee
        val late = CardLogic.add(CardLogic.take(s), CardChange("a", "delete"))
        assertEquals(listOf("delete"), late.pending.map { it.op })
        assertTrue(CardLogic.done(late, CardSyncOut(items = s.cards)).cards.isEmpty())
    }

    @Test
    fun `een lange rij gaat in delen`() {
        val s = (1..501).fold(CardState()) { a, i -> CardLogic.add(a, new("$i", "K$i")) }
        val t = CardLogic.take(s)
        assertEquals(CardLogic.BATCH to 1, t.sending.size to t.pending.size)
    }

    @Test
    fun `de toestand overleeft opslaan`() {
        val s = CardLogic.take(CardLogic.add(CardState(owner = "x"), new("a", "Testmarkt")))
        assertEquals(s, json.decodeFromString(CardState.serializer(), json.encodeToString(CardState.serializer(), s)))
    }

    @Test
    fun `zoeken, favorieten en laatst gebruikt`() {
        val cards = listOf(
            ShopCard("1", "Zoo", ean), ShopCard("2", "Café Één", ean.copy(nummer = "20001230", codetype = "ean8")),
            ShopCard("3", "Bakker", ean, favorite = true), ShopCard("4", "Anker", ean, used_at = "2026-01-02"),
        )
        val g = CardLogic.group(cards)
        assertEquals(listOf("3") to listOf("4"), g.favorites.map { it.id } to g.recent.map { it.id })
        assertEquals(listOf("2", "1"), g.rest.map { it.id })
        assertEquals(listOf("2"), CardLogic.group(cards, "cafe een").rest.map { it.id })
        assertEquals(listOf("2"), CardLogic.group(cards, "2000 1230").rest.map { it.id })
        assertTrue(CardLogic.group(cards, "xyz").let { it.favorites + it.recent + it.rest }.isEmpty())
    }

    @Test
    fun `kleur met leesbare letters, en de snelkoppeling`() {
        assertEquals(0xFF1D4ED8.toInt(), CardLogic.color("x", "#1d4ed8"))
        assertEquals(CardLogic.color("Testmarkt", null), CardLogic.color("Testmarkt", ""))
        assertTrue(CardLogic.COLORS.all { CardLogic.lightInk(CardLogic.color("", it)) })
        assertFalse(CardLogic.lightInk(0xFFFFEB3B.toInt()))
        assertEquals("kaarten", allowedRoute("kaarten"))
        assertNull(allowedRoute("kaart_wijzig/new"))
    }
}
