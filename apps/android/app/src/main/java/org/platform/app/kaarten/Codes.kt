package org.platform.app.kaarten

import com.google.zxing.BarcodeFormat
import com.google.zxing.BinaryBitmap
import com.google.zxing.DecodeHintType
import com.google.zxing.EncodeHintType
import com.google.zxing.LuminanceSource
import com.google.zxing.MultiFormatReader
import com.google.zxing.MultiFormatWriter
import com.google.zxing.PlanarYUVLuminanceSource
import com.google.zxing.ReaderException
import com.google.zxing.common.GlobalHistogramBinarizer
import com.google.zxing.common.HybridBinarizer
import com.google.zxing.datamatrix.encoder.SymbolShapeHint

/** Waarom een nummer niet in een codetype past; `code` is de foutcode van de server. */
class CardCodeException(val code: String) : IllegalArgumentException(code)

/**
 * Winkelkaarten (plugin thuis-winkelkaarten, docs/winkelkaarten.md): de codetypes en welk nummer
 * erin past. Dezelfde regels als de server (api/app/thuis/kaarten.py) en de webapp
 * (web/src/winkelkaarten/codes.ts); codes.fixture.json is voor alle drie de lijst met gevallen.
 * Puur, getest in KaartenTest.
 */
enum class CodeType(val id: String, val label: String, val format: BarcodeFormat, val linear: Boolean) {
    EAN13("ean13", "EAN-13", BarcodeFormat.EAN_13, true),
    EAN8("ean8", "EAN-8", BarcodeFormat.EAN_8, true),
    CODE128("code128", "Code 128", BarcodeFormat.CODE_128, true),
    CODE39("code39", "Code 39", BarcodeFormat.CODE_39, true),
    ITF("itf", "ITF", BarcodeFormat.ITF, true),
    QR("qr", "QR", BarcodeFormat.QR_CODE, false),
    AZTEC("aztec", "Aztec", BarcodeFormat.AZTEC, false),
    PDF417("pdf417", "PDF417", BarcodeFormat.PDF_417, false),
    DATAMATRIX("datamatrix", "Data Matrix", BarcodeFormat.DATA_MATRIX, false),
    ;

    companion object {
        fun of(id: String?): CodeType? = entries.find { it.id == id }
    }
}

object Codes {
    private const val MAX_1D = 80
    private const val MAX_2D = 1000
    private val DIGITS = Regex("[0-9]+")
    private val CODE39 = Regex("[0-9A-Z .$/+%-]+")
    private val ASCII = Regex("[ -~]+")
    private val SPACING = Regex("[\\s-]")

    private fun eanCheck(digits: String): Int {
        val sum = digits.reversed().mapIndexed { i, c -> (c - '0') * if (i % 2 == 0) 3 else 1 }.sum()
        return (10 - sum % 10) % 10
    }

    private fun validEan(s: String, length: Int): Boolean =
        s.length == length && DIGITS.matches(s) && eanCheck(s.dropLast(1)) == s.last() - '0'

    /** Het nummer zoals het in de code staat; CardCodeException als het niet past. */
    fun normal(id: String, number: String): String {
        fun bad(reason: String): Nothing = throw CardCodeException("kaart_$reason")
        when (val type = CodeType.of(id) ?: bad("type")) {
            CodeType.EAN13, CodeType.EAN8, CodeType.ITF -> {
                var s = number.replace(SPACING, "")
                // Een UPC-A (12 cijfers) is een EAN-13 met een 0 ervoor: dezelfde streepjes
                if (type == CodeType.EAN13 && validEan(s, 12)) s = "0$s"
                if (!DIGITS.matches(s)) bad("cijfers")
                if (type == CodeType.ITF) {
                    if (s.length % 2 != 0 || s.length < 6 || s.length > MAX_1D) bad("itf")
                    return s
                }
                val length = if (type == CodeType.EAN13) 13 else 8
                if (s.length != length) bad("lengte")
                if (!validEan(s, length)) bad("controle")
                return s
            }
            CodeType.CODE39, CodeType.CODE128 -> {
                val s = number.trim()
                if (s.isEmpty()) bad("leeg")
                if (s.length > MAX_1D) bad("lang")
                if (!(if (type == CodeType.CODE39) CODE39 else ASCII).matches(s)) bad("tekens")
                return s
            }
            else -> {
                if (number.isBlank()) bad("leeg")
                if (number.codePointCount(0, number.length) > MAX_2D) bad("lang")
                val lone = number.codePoints().anyMatch { it in 0xD800..0xDFFF }
                if (lone || '\u0000' in number) bad("tekens")
                return number
            }
        }
    }

    /** De foutcode, of null als het nummer past. */
    fun problem(id: String, number: String): String? = try {
        normal(id, number)
        null
    } catch (e: CardCodeException) {
        e.code
    }

    /** Een eerste gok van het type bij een getypt nummer; de keuze staat erbij in het formulier. */
    fun guess(number: String): CodeType {
        val s = number.replace(SPACING, "")
        return when {
            validEan(s, 13) || validEan(s, 12) -> CodeType.EAN13
            validEan(s, 8) -> CodeType.EAN8
            number.isEmpty() || (ASCII.matches(number) && number.trim().length <= MAX_1D) -> CodeType.CODE128
            else -> CodeType.QR
        }
    }

    /** Het nummer om te lezen en voor te lezen: cijfers in groepjes. */
    fun readable(number: String): String {
        val s = number.trim()
        return when {
            Regex("[0-9]{13}").matches(s) -> "${s[0]} ${s.substring(1, 7)} ${s.substring(7)}"
            Regex("[0-9]{9,}").matches(s) -> s.chunked(4).joinToString(" ")
            else -> s
        }
    }

    // --- tekenen --------------------------------------------------------------------------------

    /** De vakjes van een code, met de witte rand die een scanner nodig heeft. Een streepjescode is
     * één rij: de hoogte kiest het scherm. */
    class Matrix(val width: Int, val height: Int, val linear: Boolean, private val dark: BooleanArray) {
        operator fun get(x: Int, y: Int): Boolean = dark[y * width + x]
    }

    fun encode(id: String, number: String): Matrix {
        val s = normal(id, number)
        val type = CodeType.of(id)!!
        val hints = mutableMapOf<EncodeHintType, Any>(EncodeHintType.MARGIN to 0)
        if (type == CodeType.DATAMATRIX) hints[EncodeHintType.DATA_MATRIX_SHAPE] = SymbolShapeHint.FORCE_SQUARE
        // Alleen als het moet: een oude scanner kent de aanduiding van de tekenset (ECI) niet altijd
        if (!type.linear && !s.all { it.code < 128 }) {
            hints[EncodeHintType.CHARACTER_SET] = "UTF-8"
            if (type == CodeType.DATAMATRIX) hints[EncodeHintType.DATA_MATRIX_COMPACT] = true
            if (type == CodeType.PDF417) hints[EncodeHintType.PDF417_AUTO_ECI] = true
        }
        val bits = MultiFormatWriter().encode(s, type.format, 0, if (type.linear) 1 else 0, hints)
        // De schrijver van 1D-codes laat zelf soms een rand: die eraf, en overal dezelfde erbij
        val rect = bits.enclosingRectangle
        val margin = when {
            type.linear -> 11
            type == CodeType.QR -> 4
            else -> 3
        }
        val rows = if (type.linear) 1 else rect[3]
        val pad = if (type.linear) 0 else margin
        val width = rect[2] + 2 * margin
        val height = rows + 2 * pad
        val dark = BooleanArray(width * height)
        for (y in 0 until rows) for (x in 0 until rect[2]) {
            dark[(y + pad) * width + x + margin] = bits[rect[0] + x, rect[1] + y]
        }
        return Matrix(width, height, type.linear, dark)
    }

    // --- lezen ----------------------------------------------------------------------------------

    data class Scan(val type: CodeType, val number: String)

    /** Helderheid per pixel (0 zwart, 255 wit), van de camera of een foto. */
    class Gray(val data: ByteArray, val width: Int, val height: Int) {
        fun quarterTurn(): Gray {
            val out = ByteArray(width * height)
            for (y in 0 until height) for (x in 0 until width) out[x * height + (height - 1 - y)] = data[y * width + x]
            return Gray(out, height, width)
        }
    }

    /** Uit de pixels van een plaatje (ARGB); doorzichtig is wit. */
    fun gray(argb: IntArray, width: Int, height: Int): Gray = Gray(
        ByteArray(argb.size) { i ->
            val p = argb[i]
            val a = p ushr 24
            val light = (299 * ((p shr 16) and 0xFF) + 587 * ((p shr 8) and 0xFF) + 114 * (p and 0xFF)) / 1000
            ((light * a + 255 * (255 - a)) / 255).toByte()
        },
        width, height,
    )

    private val ALL = CodeType.entries.map { it.format }
    private val CENTRED = listOf(BarcodeFormat.DATA_MATRIX, BarcodeFormat.AZTEC)

    private fun attempt(source: LuminanceSource, formats: List<BarcodeFormat>, hard: Boolean): Scan? {
        val hints = mutableMapOf<DecodeHintType, Any>(DecodeHintType.POSSIBLE_FORMATS to formats)
        if (hard) hints[DecodeHintType.TRY_HARDER] = true
        val binarizers = if (hard) listOf(HybridBinarizer(source), GlobalHistogramBinarizer(source)) else listOf(HybridBinarizer(source))
        for (b in binarizers) {
            try {
                val r = MultiFormatReader().decode(BinaryBitmap(b), hints)
                val type = CodeType.entries.find { it.format == r.barcodeFormat } ?: continue
                return Scan(type, normal(type.id, r.text))
            } catch (_: ReaderException) {
                // niets in dit beeld
            } catch (_: CardCodeException) {
                // verkeerd gelezen: dit nummer kan niet in dit type
            }
        }
        return null
    }

    /** thorough: een foto; ook gekanteld, licht op donker en met de code niet in het midden. */
    fun decode(image: Gray, thorough: Boolean = false): Scan? {
        val w = image.width
        val h = image.height
        val source = PlanarYUVLuminanceSource(image.data, w, h, 0, 0, w, h, false)
        attempt(source, ALL, thorough)?.let { return it }
        if (!thorough) return null
        // Data Matrix en Aztec worden alleen gevonden als het midden van het beeld in de code ligt
        for (fy in listOf(1 / 4f, 3 / 8f, 1 / 2f, 5 / 8f, 3 / 4f)) for (fx in listOf(1 / 2f, 1 / 3f, 2 / 3f)) {
            val cw = (2 * w * minOf(fx, 1 - fx)).toInt().coerceAtMost(w)
            val ch = (2 * h * minOf(fy, 1 - fy)).toInt().coerceAtMost(h)
            val left = (w * fx - cw / 2f).toInt().coerceIn(0, w - cw)
            val top = (h * fy - ch / 2f).toInt().coerceIn(0, h - ch)
            val part = PlanarYUVLuminanceSource(image.data, w, h, left, top, cw, ch, false)
            attempt(part, CENTRED, false)?.let { return it }
        }
        val turned = image.quarterTurn()
        attempt(PlanarYUVLuminanceSource(turned.data, h, w, 0, 0, h, w, false), ALL, true)?.let { return it }
        return attempt(source.invert(), ALL, true)
    }
}
