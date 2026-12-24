package io.github.sirfrederik.chametiger.motore

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.ZoneId

/** I pezzi che il riferimento copre solo di riflesso, o non copre affatto. */
class PezziTest {

    @Test
    fun moduloEDivisioneComeInPython() {
        assertEquals(350.0, pyMod(-10.0, 360.0), 0.0)
        assertEquals(-350.0, pyMod(10.0, -360.0), 0.0)
        assertEquals(10.0, pyMod(370.0, 360.0), 0.0)
        assertEquals(-1.0, pyFloorDiv(-0.5, 90.0), 0.0)
        assertEquals(3.0, pyFloorDiv(359.9, 90.0), 0.0)
    }

    @Test
    fun ordinePerCodePoint() {
        // U+1F600 (fuori dal piano base) viene dopo U+FFFD per code point, prima in UTF-16
        assertEquals(listOf("\uFFFD", "\uD83D\uDE00"), listOf("\uD83D\uDE00", "\uFFFD").ordinate())
    }

    @Test
    fun pasqua() {
        assertEquals(LocalDate.of(2026, 4, 5), DateMobili.pasqua(2026))
        assertEquals(LocalDate.of(2027, 3, 28), DateMobili.pasqua(2027))
        assertEquals(331, DateMobili.ordinale("pasqua - 5g", 2026))
        assertEquals(307, DateMobili.ordinale("03-7", 2026))
        assertNull(DateMobili.ordinale("02-30", 2026))
    }

    @Test
    fun tramontoConOraLegale() {
        // Dal README: a Napoli il tramonto salta di un'ora col passaggio all'ora legale
        val sole = Sole(DEFAULT_LAT, DEFAULT_LON, ZoneId.of("Europe/Rome"))
        assertEquals(18 * 60 + 23, sole.minutiSolari("sunset", 0, LocalDate.of(2026, 3, 28)))
        assertEquals(19 * 60 + 24, sole.minutiSolari("sunset", 0, LocalDate.of(2026, 3, 29)))
    }

    @Test
    fun ancoreEMinmax() {
        assertEquals("sunset" to 2, Sole.parseAncora("sunset +2 m"))
        assertEquals("dawn" to -20, Sole.parseAncora("dawn -20m"))
        assertEquals("noon" to 120, Sole.parseAncora("noon+2h"))
        assertEquals("sunset" to -40, Sole.parseAncora("sunset-40"))
        assertNull(Sole.parseAncora("18:00"))
        assertEquals("min" to listOf("sunset +2 m", "18:00"), Sole.parseMinmax("min(sunset +2 m, 18:00)"))
        assertNull(Sole.parseMinmax("min(18:00)"))
    }

    private fun naturali(motore: Motore, carte: List<String>, ingresso: Map<String, Int>, fino: Int) =
        (0 until fino).map { o -> motore.giroDi(carte, ingresso, "fascia", o).let { (m, p) -> m[p] } }

    @Test
    fun mazzoSenzaRipetizioniVicine() {
        // Ogni giro e' una permutazione, e con le due meta' una carta torna
        // dopo almeno mezzo giro, anche a cavallo fra due giri
        val motore = Motore(Config.leggi("{}"), "x", ZoneId.of("Europe/Rome"))
        for (n in listOf(3, 7, 13, 20)) {
            val carte = (1..n).map { "img$it.jpg" }
            val seq = naturali(motore, carte, emptyMap(), 60 * n)
            seq.chunked(n).forEach { assertEquals(carte.toSet(), it.toSet()) }
            val ultima = HashMap<String, Int>()
            seq.forEachIndexed { i, c ->
                ultima[c]?.let { assertTrue("n=$n ordinale $i: $c dopo ${i - it}", i - it > n / 2) }
                ultima[c] = i
            }
        }
    }

    @Test
    fun ingressoInFondoAlGiro() {
        // Una carta che entra a giro iniziato non sposta le altre: il giro in
        // corso resta quello di prima, con lei in fondo
        val motore = Motore(Config.leggi("{}"), "x", ZoneId.of("Europe/Rome"))
        val carte = (1..13).map { "img$it.jpg" }
        val prima = naturali(motore, carte, emptyMap(), 200)
        val ingresso = mapOf("nuova.jpg" to 135) // giro 10, posizione 5
        val dopo = naturali(motore, carte + "nuova.jpg", ingresso, 200)
        assertEquals(prima.take(143), dopo.take(143))
        assertEquals("nuova.jpg", dopo[143])
        assertNotEquals(prima.drop(144), dopo.drop(144))
        assertTrue("nuova.jpg" in dopo.subList(144, 158))
        // Prima del giorno di ingresso la carta non c'e', dopo si'
        assertTrue("nuova.jpg" !in dopo.take(143))
    }

    @Test
    fun percorsiPerDispositivo() {
        val config = Config.leggi(
            """{"base_path": "G:/Temi", "path_map": {"android-federico": "/storage/emulated/0/Temi/"}}""",
        )
        assertEquals("/storage/emulated/0/Temi/cartella/foto.jpg", risolviPercorso(config, "android-federico", "cartella/foto.jpg"))
        assertEquals("G:/Temi/foto.jpg", risolviPercorso(config, "sconosciuto", "foto.jpg"))
        // Un assoluto sotto una base conosciuta si rimappa sulla base del dispositivo
        assertEquals("/storage/emulated/0/Temi/a/b.png", risolviPercorso(config, "android-federico", "g:\\temi\\a\\b.png"))
        assertEquals("D:/altro/b.png", risolviPercorso(config, "android-federico", "D:/altro/b.png"))
    }

    @Test
    fun coordinatePerDispositivo() {
        val config = Config.leggi(
            """{"latitude": 45.0, "longitude": 9.0, "position_map": {"android-federico": {"latitude": 40.82}}}""",
        )
        assertEquals(40.82 to 9.0, config.coordinate("android-federico"))
        assertEquals(45.0 to 9.0, config.coordinate("altro"))
        assertEquals(DEFAULT_LAT to DEFAULT_LON, Config.leggi("{}").coordinate("altro"))
    }

    @Test
    fun mazzoDellaFinestraEScelta() {
        // Su ogni finestra di un mese, la prima carta del suo mazzo non ancora
        // uscita oggi e' proprio l'immagine scelta, e sceltaIn sulla giornata
        // intera da' la stessa finestra di scelta
        val testo = requireNotNull(javaClass.getResource("/riferimento/con_meteo/config.json")).readText()
        val motore = Motore(Config.leggi(testo), "Federico", ZoneId.of("Europe/Rome"))
        for (d in 0 until 31L) {
            val giorno = LocalDate.of(2027, 3, 15).plusDays(d)
            val sequenza = motore.sequenzaGiornaliera(giorno)
            val usate = HashSet<String>()
            for (f in sequenza) {
                val mazzo = motore.mazzoDi(f)
                assertEquals(f.pool, mazzo.size)
                assertEquals("$giorno ${f.minuto}", f.immagine, mazzo.firstOrNull { it !in usate } ?: mazzo[0])
                usate += f.immagine
            }
            for (ora in 0 until 24) {
                val adesso = giorno.atTime(ora, 30)
                assertEquals("$adesso", motore.scelta(adesso), motore.sceltaIn(adesso, sequenza))
            }
        }
    }

    @Test
    fun festiviItaliani() {
        assertEquals("Immacolata Concezione", DateMobili.festivo(LocalDate.of(2026, 12, 8)))
        assertNull(DateMobili.festivo(LocalDate.of(2026, 12, 9)))
        assertEquals("Lunedi' dell'Angelo", DateMobili.festivo(LocalDate.of(2027, 3, 29)))
        assertEquals("San Francesco d'Assisi", DateMobili.festivo(LocalDate.of(2026, 10, 4)))
        assertNull(DateMobili.festivo(LocalDate.of(2025, 10, 4)))
        assertNull(DateMobili.festivo(LocalDate.of(2026, 12, 8), "XX"))
    }

    @Test
    fun festivoComeDomenicaAncheNegliEventi() {
        val regole = """
            "random_rules": {
              "weekday": [{"from": "00:00", "to": "00:00", "include": ["a"]}],
              "weekend": [{"from": "00:00", "to": "00:00", "include": ["b"]}],
              "overrides": {"tuesday": [{"from": "00:00", "to": "00:00", "include": ["c"]}]}
            },
            "events": [{"name": "Natale", "from": "12-10", "to": "01-06"}]
        """
        fun origini(festivi: String, giorno: LocalDate) =
            Motore(Config.leggi("{$festivi $regole}"), "x", ZoneId.of("Europe/Rome"))
                .regoleDelGiorno(giorno).map { it.origine.substringBefore(" [") }

        val attivi = """"festivi": {"attivo": true, "paese": "IT"},"""
        val immacolata = LocalDate.of(2026, 12, 8) // martedi', nessun evento
        val natale = LocalDate.of(2026, 12, 25) // venerdi', dentro l'evento Natale
        assertEquals(listOf("override tuesday", "weekday"), origini("", immacolata))
        assertEquals(listOf("weekend", "fallback weekday"), origini(attivi, immacolata))
        assertEquals(listOf("weekday"), origini("", natale))
        assertEquals(listOf("weekend", "fallback weekday"), origini(attivi, natale))
        assertEquals(
            listOf("override tuesday", "weekday"), // 2 giugno 2026, martedi'
            origini(""""festivi": {"attivo": false},""", LocalDate.of(2026, 6, 2)),
        )
    }

    @Test
    fun festiviPersonaliAncheNegliEventi() {
        fun motore(festivi: String) = Motore(
            Config.leggi(
                """
                {"festivi": $festivi,
                 "random_rules": {
                   "weekday": [{"from": "00:00", "to": "00:00", "include": ["a"]}],
                   "weekend": [{"from": "00:00", "to": "00:00", "include": ["b"]}]
                 },
                 "events": [{"name": "Natale", "from": "12-10", "to": "01-06", "random_rules": {
                   "weekday": [{"from": "00:00", "to": "00:00", "include": ["c"]}],
                   "weekend": [{"from": "00:00", "to": "00:00", "include": ["d"]}]
                 }}]}
                """,
            ),
            "x", ZoneId.of("Europe/Rome"),
        )
        fun Motore.origini(giorno: LocalDate) = regoleDelGiorno(giorno).map { it.origine.substringBefore(" [") }

        val personali = """"personali": [
            {"data": "12-24", "nota": " vigilia "}, {"data": "10-13"}, {"nota": "senza data"}, "12-23"
        ]"""
        val vigilia = LocalDate.of(2026, 12, 24) // giovedi', dentro l'evento Natale
        val comeDomenica = listOf(
            "evento Natale weekend", "evento Natale fallback weekday", "weekend", "fallback weekday",
        )
        // Con le feste nazionali accese o spente, e ogni anno
        for (attivo in listOf("true", "false")) {
            val m = motore("""{"attivo": $attivo, $personali}""")
            assertEquals("vigilia", m.festivoDelGiorno(vigilia))
            assertEquals(comeDomenica, m.origini(vigilia))
            assertEquals("vigilia", m.festivoDelGiorno(vigilia.plusYears(1)))
            assertEquals("festivo personale", m.festivoDelGiorno(LocalDate.of(2026, 10, 13)))
            assertEquals(listOf("weekend", "fallback weekday"), m.origini(LocalDate.of(2026, 10, 13)))
            assertNull(m.festivoDelGiorno(LocalDate.of(2026, 12, 23)))
            // Una festa nazionale dentro un evento, solo se sono accese
            val natale = LocalDate.of(2026, 12, 25)
            assertEquals(if (attivo == "true") "Natale" else null, m.festivoDelGiorno(natale))
            if (attivo == "true") assertEquals(comeDomenica, m.origini(natale))
        }
        val senza = motore("""{"attivo": true}""")
        assertNull(senza.festivoDelGiorno(vigilia))
        assertEquals(listOf("evento Natale weekday", "weekday"), senza.origini(vigilia))
    }
}
