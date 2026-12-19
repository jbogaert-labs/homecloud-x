package org.platform.app

import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.platform.app.api.LyricLine
import org.platform.app.api.Lyrics
import org.platform.app.music.lyricIndex

/** Songteksten (plugin songteksten): het antwoord van de server en de regel die nu speelt. */
class LyricsTest {
    private val json = Json { ignoreUnknownKeys = true; explicitNulls = false; encodeDefaults = true }

    @Test
    fun contract() {
        val text = javaClass.classLoader!!.getResource("api/lyrics.json")!!.readText()
        val l = json.decodeFromString(Lyrics.serializer(), text)
        assertTrue(l.synced)
        assertEquals("file", l.source)
        assertEquals(3, l.lines.size)
        assertEquals(5000L, l.lines[1].ms)
        // Geen songtekst
        val none = json.decodeFromString(Lyrics.serializer(), """{"source":null,"synced":false,"lines":[]}""")
        assertTrue(none.lines.isEmpty())
        // Gewone tekst: ms null
        val plain = json.decodeFromString(Lyrics.serializer(), """{"source":"tag","synced":false,"lines":[{"ms":null,"text":"a"}]}""")
        assertEquals(null, plain.lines[0].ms)
    }

    @Test
    fun regelDieNuSpeelt() {
        val lines = listOf(LyricLine(1000, "a"), LyricLine(5000, "b"), LyricLine(5000, "b2"), LyricLine(9000, "c"))
        assertEquals(-1, lyricIndex(lines, 0))
        assertEquals(0, lyricIndex(lines, 1000))
        assertEquals(0, lyricIndex(lines, 4999))
        assertEquals(2, lyricIndex(lines, 5000))
        assertEquals(3, lyricIndex(lines, 600_000))
        assertEquals(-1, lyricIndex(listOf(LyricLine(null, "x")), 5000))
        assertEquals(-1, lyricIndex(emptyList(), 5000))
    }
}
