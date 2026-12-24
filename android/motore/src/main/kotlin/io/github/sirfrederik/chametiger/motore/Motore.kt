package io.github.sirfrederik.chametiger.motore

import java.security.MessageDigest
import java.time.DayOfWeek
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.ZoneId

// La logica decisionale di app.py: dati data e ora, il config, la libreria e
// il meteo, quale immagine tocca. Deterministica e senza stato: dispositivi con
// gli stessi ingressi calcolano la stessa sequenza senza parlarsi.
//
// Il pool viene dalle chiavi di image_library e non dal disco: se un file manca
// lo decide chi mostra l'immagine, senza toccare la sequenza.

/** Origine del conteggio delle finestre. NON cambiarla mai: trasla tutti i mazzi. */
val EPOCH: LocalDate = LocalDate.of(2026, 1, 1)

/**
 * In quanti gruppi sono divise le immagini, cioe' dopo quanti giorni
 * un'immagine puo' tornare (vedi "I gruppi" in app.py). NON cambiarlo mai:
 * come EPOCH, sposta tutti i mazzi.
 */
const val GRUPPI = 5

/** I momenti della giornata: nell'exclude valgono per insieme, come le stagioni. */
val TAG_ORARI = setOf("alba", "mattino", "giorno", "pranzo", "pomeriggio", "tramonto", "crepuscolo", "sera", "notte")

private val TAG_METEO = setOf(StatoMeteo.TEMPORALE.tag, StatoMeteo.PIOGGIA.tag)

/** Il meteo ora per ora, fornito da fuori: il motore non lo va a prendere. */
fun interface FonteMeteo {
    /**
     * Gli stati noti per le ore di quel giorno (0-23). Le ore mancanti valgono
     * asciutto, come senza dati: dati vecchi o di un'altra posizione vanno
     * scartati da chi li fornisce.
     */
    fun ore(giorno: LocalDate): Map<Int, StatoMeteo>

    companion object {
        val NESSUNA = FonteMeteo { emptyMap() }
    }
}

/** Uno strato della pila del giorno, dall'evento piu' interno alla stagione. */
data class Strato(
    val nome: String,
    val tipo: String,
    val periodi: List<Periodo>,
    /** I tag stagionali ammessi: i suoi e quelli degli strati sotto. */
    val ammessi: Set<String>,
    /** I tag vietati: i suoi e quelli degli strati sopra. */
    val veto: Set<String>,
)

/** Una regola del giorno, gia' vista attraverso il suo strato, coi confini risolti. */
data class RegolaDelGiorno(val regola: Regola, val origine: String, val start: Int, val end: Int)

/** Una finestra di rotazione della giornata e l'immagine che le tocca. */
data class Finestra(
    val minuto: Int,
    val regola: Regola,
    val origine: String,
    val firma: String,
    val ordinale: Int,
    val immagine: String,
    val pool: Int,
    /** Il giorno della sequenza: per una coda dopo la mezzanotte, quello dopo l'inizio. */
    val giorno: LocalDate,
)

class Motore(
    val config: Config,
    val dispositivo: String,
    zona: ZoneId,
    private val fonteMeteo: FonteMeteo = FonteMeteo.NESSUNA,
) {
    val sole: Sole = config.coordinate(dispositivo).let { (lat, lon) -> Sole(lat, lon, zona) }

    /**
     * Il sole alle coordinate comuni del config: con questo si CONTANO le
     * finestre, uguali su ogni dispositivo. Gli orari delle fasce restano
     * quelli di `sole`, del posto in cui si trova il dispositivo.
     */
    private val soleDiRiferimento: Sole =
        config.coordinateDiRiferimento().let { (lat, lon) -> Sole(lat, lon, zona) }

    private val vocabolario: Set<String> get() = config.tagStagionali
    private val sha256 = MessageDigest.getInstance("SHA-256")

    // ── Orari ────────────────────────────────────────────────────────────────

    fun confini(regola: Regola, giorno: LocalDate): Pair<Int, Int> =
        sole.minuti(regola.from ?: "00:00", giorno) to sole.minuti(regola.to ?: "00:00", giorno)

    // ── Stagioni ed eventi ───────────────────────────────────────────────────

    fun periodoAttivo(periodo: Periodo, giorno: LocalDate): Boolean {
        val start = DateMobili.ordinale(periodo.from, giorno.year) ?: return false
        val end = DateMobili.ordinale(periodo.to, giorno.year) ?: return false
        val oggi = giorno.monthValue * 100 + giorno.dayOfMonth
        return if (start <= end) oggi in start..end else oggi >= start || oggi <= end
    }

    /** Quanti giorni copre il periodo, contati su un anno bisestile. */
    private fun durataPeriodo(periodo: Periodo, anno: Int): Int {
        val start = DateMobili.ordinale(periodo.from, anno) ?: return 0
        val end = DateMobili.ordinale(periodo.to, anno) ?: return 0
        val a = LocalDate.of(ANNO_BISESTILE, start / 100, start % 100)
        val b = LocalDate.of(ANNO_BISESTILE, end / 100, end % 100)
        return Math.floorMod(b.toEpochDay() - a.toEpochDay(), 366L).toInt() + 1
    }

    /** Gli eventi del giorno, dal piu' interno (il piu' corto); a pari durata, l'ordine dell'elenco. */
    private fun eventiAttivi(giorno: LocalDate): List<Periodo> =
        config.eventi.withIndex()
            .filter { periodoAttivo(it.value, giorno) }
            .sortedWith(compareBy({ durataPeriodo(it.value, giorno.year) }, { it.index }))
            .map { it.value }

    /**
     * festivo_del_giorno: la nota del festivo personale, che vale anche dentro
     * un evento, o il nome della festa nazionale, se i festivi sono attivi e
     * nessun evento copre il giorno (l'evento vince sulla festa nazionale).
     */
    fun festivoDelGiorno(giorno: LocalDate): String? {
        festivoPersonale(giorno)?.let { return it }
        val nome = festaNazionale(giorno) ?: return null
        return if (eventiAttivi(giorno).isEmpty()) nome else null
    }

    /** La nota del giorno segnato a mano come festivo, null se non lo e'. */
    fun festivoPersonale(giorno: LocalDate): String? =
        DateMobili.festivoPersonale(giorno, config.festiviPersonali)

    /** La festa nazionale del giorno se i festivi sono attivi, anche quando un evento la copre. */
    fun festaNazionale(giorno: LocalDate): String? =
        config.festivi?.let { DateMobili.festivo(giorno, it) }

    fun stratiDelGiorno(giorno: LocalDate): List<Strato> {
        val stagioni = config.stagioni.filter { periodoAttivo(it, giorno) }
        var ammessi: Set<String>
        val nome: String
        if (stagioni.isNotEmpty()) {
            ammessi = stagioni.flatMapTo(mutableSetOf()) { it.tags }
            nome = stagioni.joinToString("/") { it.nome }
        } else {
            // Un buco nel config: si ammettono tutti i tag di stagione
            ammessi = config.stagioni.flatMapTo(mutableSetOf()) { it.tags }
            nome = "nessuna stagione"
        }

        val strati = mutableListOf<Pair<Triple<String, String, List<Periodo>>, Set<String>>>(
            Triple(nome, "stagione", stagioni) to ammessi,
        )
        for (evento in eventiAttivi(giorno).reversed()) {
            ammessi = ammessi + evento.tags
            strati.add(Triple(evento.nome, "evento", listOf(evento)) to ammessi)
        }
        strati.reverse()

        // Il veto scende: dall'alto verso il basso ogni strato somma il suo a
        // quelli degli strati sopra
        val veto = mutableSetOf<String>()
        return strati.map { (info, amm) ->
            info.third.forEach { veto += it.veto }
            Strato(info.first, info.second, info.third, amm, veto.toSet())
        }
    }

    /** La regola vista attraverso lo strato. Una copia, come patch_rule. */
    fun applicaStrato(regola: Regola, strato: Strato): Regola {
        var r = regola
        val vietate = vocabolario - strato.ammessi
        if (vietate.isNotEmpty()) {
            r = r.copy(seasonExclude = vietate.ordinate(), seasonal = vocabolario.ordinate())
        }
        if (strato.veto.isNotEmpty()) r = r.copy(veto = strato.veto.ordinate())
        // Gli eventi vengono prima del meteo: col tempo entrano solo le loro immagini
        if (strato.tipo == "evento") {
            val propri = strato.periodi.flatMapTo(mutableSetOf()) { it.tags }
            if (propri.isNotEmpty()) r = r.copy(meteoCon = propri.ordinate())
        }

        val richiesti = strato.periodi.flatMap { it.require }
        val preferiti = regola.prefer + strato.periodi.flatMap { it.prefer }
        val minimo = strato.periodi.maxOfOrNull { it.preferMin }?.coerceAtLeast(0) ?: 0

        if (richiesti.isNotEmpty()) r = r.copy(include = (regola.include + richiesti).toSet().ordinate())
        if (preferiti.isNotEmpty()) {
            r = r.copy(prefer = preferiti.toSet().ordinate())
            if (minimo != 0) r = r.copy(preferMin = minimo)
        }
        return r.copy(periodo = strato.nome)
    }

    // ── Estrazione per tag ───────────────────────────────────────────────────

    /** image_matches_rule: se l'immagine con quei tag entra nella regola. */
    fun ammessa(tagImmagine: List<String>, regola: Regola): Boolean {
        val tags = tagImmagine.toSet()

        val escluse = regola.exclude.toSet()
        if (tags.any { it in escluse && it !in TAG_ORARI }) return false
        val orari = tags intersect TAG_ORARI
        if (orari.isNotEmpty() && escluse.containsAll(orari)) return false
        if (tags.any { it in regola.veto }) return false

        val vietate = regola.seasonExclude.toSet()
        if (vietate.isNotEmpty()) {
            val dichiarate = regola.seasonal.ifEmpty { regola.seasonExclude }.toSet()
            val stagioni = tags intersect dichiarate
            if (stagioni.isNotEmpty() && vietate.containsAll(stagioni)) return false
        }

        val include = regola.include
        if (include.isEmpty()) return true
        if (regola.matchAny) {
            if (include.any { it in tags }) return true
        } else if (include.all { it in tags }) {
            return true
        }

        // Quando piove, un'immagine di pioggia entra anche senza i tag della
        // fascia, purche' abbia uno dei suoi momenti (lo stesso col nuvoloso per
        // le immagini di nuvole). In quelle degli eventi solo le sue, e quelle
        // col tempo che fa passano avanti (vedi primaIlMeteo)
        val entra = when {
            regola.meteo?.piove == true -> tags.any { it in TAG_METEO }
            else -> regola.meteo == StatoMeteo.NUVOLOSO && TAG_NUVOLE in tags
        }
        if (regola.meteoCon.isNotEmpty() && tags.none { it in regola.meteoCon }) return false
        return entra && tags.any { it in regola.momenti }
    }

    /** candidates_for_rule, senza il controllo sul disco: il pool e' la libreria. */
    fun candidate(regola: Regola): List<String> {
        val libreria = config.libreria
        var out = libreria.filter { (_, tags) -> ammessa(tags, regola) }.keys.toList()

        val prefer = regola.prefer.toSet()
        if (prefer.isNotEmpty()) {
            val minimo = maxOf(1, regola.preferMin ?: 1)
            val scelti = out.filter { img -> libreria[img].orEmpty().any { it in prefer } }
            // Si restringe solo se ne resta abbastanza
            if (scelti.size >= minimo) out = scelti
        }
        return secondoMeteo(out, regola.meteo, regola.nuvole, regola.meteoCon.isNotEmpty())
    }

    /** _secondo_meteo: il pool visto attraverso il tempo che fa, sopra prefer. */
    private fun secondoMeteo(
        pool: List<String>,
        stato: StatoMeteo?,
        soloNuvole: Boolean = false,
        evento: Boolean = false,
    ): List<String> {
        stato ?: return pool
        val libreria = config.libreria
        val minimo = config.meteoMinimo
        fun conTag(gruppo: Set<String>) = pool.filter { img -> libreria[img].orEmpty().any { it in gruppo } }

        if (stato == StatoMeteo.ASCIUTTO) {
            val scelti = pool.filter { img -> libreria[img].orEmpty().none { it in TAG_METEO || it == TAG_NUVOLE } }
            return if (scelti.size >= minimo) scelti else pool
        }
        // Il nuvoloso non restringe: mette da parte solo pioggia e temporale, e
        // le immagini di nuvole stanno nel pool accanto a quelle di sempre
        if (stato == StatoMeteo.NUVOLOSO) {
            // Con la priorita' delle nuvole restano solo quelle, se ce n'e' almeno una
            if (soloNuvole && !evento) {
                val nuvole = pool.filter { TAG_NUVOLE in libreria[it].orEmpty() }
                if (nuvole.isNotEmpty()) return nuvole
            }
            val scelti = pool.filter { img ->
                val tags = libreria[img].orEmpty()
                TAG_NUVOLE in tags || tags.none { it in TAG_METEO }
            }
            return if (scelti.size >= minimo) scelti else pool
        }
        // Negli eventi pioggia e temporale non restringono: decide primaIlMeteo
        if (evento) return pool
        val gruppi = if (stato == StatoMeteo.TEMPORALE) {
            listOf(setOf(StatoMeteo.TEMPORALE.tag), TAG_METEO)
        } else {
            listOf(setOf(StatoMeteo.PIOGGIA.tag))
        }
        for (gruppo in gruppi) {
            val scelti = conTag(gruppo)
            if (scelti.size >= minimo) return scelti
        }
        return pool
    }

    /** La regola col tempo dell'ora. Una copia, come _con_meteo. */
    private fun conMeteo(regola: Regola, stato: StatoMeteo?, momenti: List<String>?, nuvole: Boolean = false): Regola {
        stato ?: return regola
        val r = regola.copy(meteo = stato, nuvole = nuvole)
        return if (momenti.isNullOrEmpty()) r else r.copy(momenti = momenti)
    }

    /**
     * _priorita_nuvole: la probabilita' (%) che in quell'ora nuvolosa una
     * finestra peschi solo fra le immagini di nuvole, da quante ore nuvolose di
     * fila ci sono fino a quella, lei compresa. 0 dopo le prime, e se l'ora
     * non e' nuvolosa.
     */
    private fun prioritaNuvole(oreMeteo: Map<Int, StatoMeteo>, ora: Int): Int {
        if (oreMeteo[ora] != StatoMeteo.NUVOLOSO) return 0
        var n = 1
        while (oreMeteo[ora - n] == StatoMeteo.NUVOLOSO) n++
        return config.meteoPrioritaNuvole.getOrElse(n - 1) { 0 }
    }

    /** _estratta_nuvole: il tiro della finestra, fisso: sha256("nuvole|fascia|ordinale") in centesimi, sotto `percento`. */
    private fun estrattaNuvole(regola: Regola, ordinale: Int, percento: Int): Boolean {
        if (percento <= 0) return false
        val d = digest("nuvole|${chiaveFascia(regola)}|$ordinale")
        var n = 0L
        for (i in 0 until 4) n = (n shl 8) or (d[i].toLong() and 0xFF)
        return n % 100 < percento
    }

    /** _ha_nuvole: se nel pool c'e' un'immagine di nuvole. */
    private fun haNuvole(pool: List<String>): Boolean =
        pool.any { TAG_NUVOLE in config.libreria[it].orEmpty() }

    /**
     * _momenti_meteo: quando piove, i momenti della fascia (o della prima sotto
     * di lei che ne chiede). `regole` sono quelle che coprono lo stesso istante,
     * in ordine di priorita'.
     */
    private fun momentiMeteo(regole: List<Regola>, pos: Int): List<String> {
        for (r in regole.subList(pos, regole.size)) {
            val momenti = TAG_ORARI intersect r.include.toSet()
            if (momenti.isNotEmpty()) return momenti.ordinate()
        }
        return emptyList()
    }

    /** _rule_signature: l'identita' della regola, seme del mazzo. */
    fun firma(regola: Regola): String {
        val parti = mutableListOf(
            regola.from ?: "",
            regola.to ?: "",
            regola.include.ordinate().joinToString(","),
            regola.exclude.ordinate().joinToString(","),
            regola.match,
        )
        if (regola.seasonExclude.isNotEmpty()) parti += "se:" + regola.seasonExclude.ordinate().joinToString(",")
        if (regola.veto.isNotEmpty()) parti += "v:" + regola.veto.ordinate().joinToString(",")
        if (regola.prefer.isNotEmpty()) {
            parti += "p:" + regola.prefer.ordinate().joinToString(",")
            if (regola.preferMin != null && regola.preferMin != 0) parti += "pm:" + regola.preferMin
        }
        if (!regola.periodo.isNullOrEmpty()) parti += "s:" + regola.periodo
        regola.meteo?.let { parti += "m:" + it.tag }
        if (regola.momenti.isNotEmpty()) parti += "mo:" + regola.momenti.joinToString(",")
        if (regola.nuvole) parti += "nu:1"
        return parti.joinToString("|")
    }

    // ── Finestre di rotazione ────────────────────────────────────────────────

    /** Durata della fascia in minuti. Inizio e fine uguali: tutto il giorno. */
    private fun lunghezza(start: Int, end: Int): Int = Math.floorMod(end - start, 1440).let { if (it == 0) 1440 else it }

    /**
     * Quante finestre ha la regola quel giorno: parti uguali di durata vicina a
     * rotate. Contate alle coordinate di riferimento, non a quelle del
     * dispositivo: il conteggio decide il numero della finestra, e quindi la
     * carta del mazzo, e deve essere lo stesso ovunque.
     */
    private fun finestreDelGiorno(regola: Regola, giorno: LocalDate, rotate: Int): Int {
        val start = soleDiRiferimento.minuti(regola.from ?: "00:00", giorno)
        val end = soleDiRiferimento.minuti(regola.to ?: "00:00", giorno)
        if (Sole.fasciaAssente(regola.from, regola.to, start, end)) return 0
        return maxOf(1, (lunghezza(start, end).toDouble() / rotate + 0.5).toInt())
    }

    /**
     * Le finestre di ogni giorno da EPOCH e le loro somme, come _tabella di
     * app.py. Indice = giorni da EPOCH:
     *   per[i]  finestre del giorno i
     *   cum[i]  finestre dei giorni prima di i
     *   gru[i]  finestre dei giorni prima di i che hanno il gruppo di i
     */
    private class Tabella {
        val per = ArrayList<Int>()
        val cum = arrayListOf(0)
        val gru = arrayListOf(0)
    }

    // Per (from, to, rotate): e' tutto cio' che determina il numero delle finestre
    private val tabelle = HashMap<Triple<String?, String?, Int>, Tabella>()

    /** La tabella della regola, calcolata almeno fino all'indice `fino` compreso. */
    private fun tabella(regola: Regola, rotate: Int, fino: Int): Tabella {
        val t = tabelle.getOrPut(Triple(regola.from, regola.to, rotate)) { Tabella() }
        while (t.per.size < fino) {
            val i = t.per.size
            t.per.add(finestreDelGiorno(regola, EPOCH.plusDays(i.toLong()), rotate))
            t.cum.add(t.cum[i] + t.per[i])
            val k = i + 1
            t.gru.add(if (k >= GRUPPI) t.gru[k - GRUPPI] + t.per[k - GRUPPI] else 0)
        }
        return t
    }

    private fun indiceDi(giorno: LocalDate): Int = (giorno.toEpochDay() - EPOCH.toEpochDay()).toInt()

    /** Quante finestre ha avuto la regola da EPOCH al giorno PRECEDENTE a `giorno`. */
    private fun finestreFinoA(regola: Regola, giorno: LocalDate, rotate: Int): Int {
        if (!giorno.isAfter(EPOCH)) return 0
        val indice = indiceDi(giorno)
        return tabella(regola, rotate, indice).cum[indice]
    }

    /** Come finestreFinoA, contando solo i giorni di quel gruppo: il numero della finestra nel mazzo del gruppo. */
    private fun finestreDelGruppoFinoA(regola: Regola, giorno: LocalDate, gruppo: Int, rotate: Int): Int {
        var indice = maxOf(0, indiceDi(giorno))
        // il primo giorno del gruppo da `giorno` in poi: prima non ce ne sono altri
        indice += Math.floorMod(gruppo - indice, GRUPPI)
        return tabella(regola, rotate, indice).gru[indice]
    }

    /**
     * _giorno_dell_ordinale: il giorno a cui appartiene la finestra numero
     * `ordinale` (in giorni da EPOCH) e il suo posto fra le finestre di quel
     * giorno. `vicino` e' da dove cominciare a cercare.
     */
    private fun giornoDellOrdinale(regola: Regola, ordinale: Int, rotate: Int, vicino: LocalDate): Pair<Int, Int> {
        var i = maxOf(0, indiceDi(vicino))
        val cum = tabella(regola, rotate, i + 1).cum
        while (i > 0 && cum[i] > ordinale) i--
        // In avanti finche' la finestra non cade nel giorno. Il limite serve solo
        // a una fascia min/max che dal riferimento non si vede piu' per mesi.
        for (passo in 0 until 800) {
            if (tabella(regola, rotate, i + 1).cum[i + 1] > ordinale) break
            i++
        }
        return i to ordinale - cum[i]
    }

    /** _window_ordinal: numero progressivo della finestra, contando solo quelle che la regola copre. */
    fun ordinale(regola: Regola, adesso: LocalDateTime, rotate: Int): Int {
        var giorno = adesso.toLocalDate()
        var (start, end) = confini(regola, giorno)
        var cur = adesso.hour * 60 + adesso.minute

        if (start >= end && cur < end) {
            // Coda dopo la mezzanotte: la finestra e' iniziata ieri
            giorno = giorno.minusDays(1)
            val ieri = confini(regola, giorno)
            start = ieri.first
            end = ieri.second
            cur += 1440
        } else if (cur < start) {
            cur = start // fuori fascia: si resta sulla prima finestra
        }

        // La fascia, coi suoi orari locali, e' divisa in tante parti quante sono
        // le finestre del giorno alle coordinate di riferimento. Almeno una: se
        // al riferimento oggi la fascia non c'e' (min/max) ma qui si'.
        val perGiorno = maxOf(1, finestreDelGiorno(regola, giorno, rotate))
        val offset = minOf(Math.floorDiv((cur - start) * perGiorno, lunghezza(start, end)), perGiorno - 1)
        return finestreFinoA(regola, giorno, rotate) + offset
    }

    // ── Il mazzo della fascia ────────────────────────────────────────────────
    //
    // Come in app.py: il mazzo e' della fascia oraria, non della regola, e
    // contiene l'unione dei pool delle sue regole. I giri si ripercorrono da
    // EPOCH e un'immagine con la data di ingresso entra solo da quel giorno,
    // in fondo al giro in corso.

    /** _chiave_fascia: orari senza spazi e rotazione. */
    fun chiaveFascia(regola: Regola): String {
        val da = (regola.from ?: "").filterNot { it.isWhitespace() }
        val a = (regola.to ?: "").filterNot { it.isWhitespace() }
        return "$da|$a|${regola.rotate}"
    }

    private fun digest(testo: String): ByteArray = sha256.digest(testo.toByteArray(Charsets.UTF_8))

    private val cacheGruppi = HashMap<String, Int>()

    /** _gruppo_immagine: il gruppo dell'immagine, fisso, dai primi 4 byte di sha256("gruppo|immagine"). */
    fun gruppoImmagine(img: String): Int = cacheGruppi.getOrPut(img) {
        val d = digest("gruppo|$img")
        var n = 0L
        for (i in 0 until 4) n = (n shl 8) or (d[i].toLong() and 0xFF)
        (n % GRUPPI).toInt()
    }

    /** Quanti giorni separano, in un senso o nell'altro, i giorni di due gruppi. */
    private fun distanzaGruppi(a: Int, b: Int): Int =
        minOf(Math.floorMod(a - b, GRUPPI), Math.floorMod(b - a, GRUPPI))

    private fun perHash(carte: List<String>, chiave: (String) -> String): List<String> =
        carte.map { it to digest(chiave(it)) }
            .sortedWith { a, b -> confrontaByte(a.second, b.second) }
            .map { it.first }

    /**
     * _ordine_membri: due meta' fisse per sha256("seme|immagine"), ciascuna
     * rimescolata a ogni giro per sha256("seme|giro|immagine"). `inFondo` (le
     * entrate a giro iniziato nel giro prima) stanno nella seconda.
     */
    fun ordineMembri(membri: List<String>, seme: String, giro: Int, inFondo: List<String> = emptyList()): List<String> {
        if (membri.size <= 2) return membri.ordinate() // l'unica sequenza sensata e' l'alternanza
        val davanti = perHash(membri) { "$seme|$it" }.take((membri.size + 1) / 2).toSet() - inFondo.toSet()
        val (prima, seconda) = membri.partition { it in davanti }
        return perHash(prima) { "$seme|$giro|$it" } + perHash(seconda) { "$seme|$giro|$it" }
    }

    /**
     * _giro_di: il mazzo del giro che contiene l'ordinale e la posizione
     * dell'ordinale nel giro. `ingresso`: l'ordinale della prima finestra del
     * giorno di ingresso di ogni carta (assente o <= 0: da sempre).
     */
    fun giroDi(carte: List<String>, ingresso: Map<String, Int>, seme: String, ordinale: Int): Pair<List<String>, Int> {
        val attese = carte.filter { (ingresso[it] ?: 0) > 0 }
            .sortedWith(compareBy<String> { ingresso.getValue(it) }.then(perCodePoint))
        val membri = carte.filter { (ingresso[it] ?: 0) <= 0 }.toMutableList()
        var k = 0
        var giro = 0
        var inizio = 0
        var recenti: List<String> = emptyList()

        while (true) {
            while (k < attese.size && ingresso.getValue(attese[k]) <= inizio) membri += attese[k++]
            val n = membri.size
            if (n == 0) {
                if (k >= attese.size || ingresso.getValue(attese[k]) > ordinale) return emptyList<String>() to 0
                inizio = ingresso.getValue(attese[k])
                continue
            }

            // Giri interi senza ingressi, prima di quello dell'ordinale
            var salto = Math.floorDiv(ordinale - inizio, n)
            if (k < attese.size) salto = minOf(salto, Math.floorDiv(ingresso.getValue(attese[k]) - inizio, n))
            if (salto > 0) {
                giro += salto
                inizio += salto * n
                recenti = emptyList()
                continue
            }

            var fine = inizio + n
            val tardive = mutableListOf<String>()
            while (k < attese.size && ingresso.getValue(attese[k]) < fine) {
                tardive += attese[k++]
                fine++
            }
            if (ordinale < fine) return ordineMembri(membri, seme, giro, recenti) + tardive to ordinale - inizio

            membri += tardive
            recenti = tardive
            giro++
            inizio = fine
        }
    }

    /** _ordine_di_ricerca: la carta di turno, poi da meta' mazzo in avanti. */
    fun ordineDiRicerca(mazzo: List<String>, pos: Int): List<String> {
        val n = mazzo.size
        if (n == 0) return emptyList()
        val meta = (n + 1) / 2
        return listOf(mazzo[pos]) + (0 until n).map { (pos + meta + it) % n }.filter { it != pos }.map { mazzo[it] }
    }

    private val cacheUniversi = HashMap<List<String>, Map<String, Set<String>>>()

    /**
     * _universi_del_giorno: per ogni fascia l'unione dei pool di tutte le sue
     * regole, di ogni giorno della settimana, viste attraverso gli strati del
     * giorno, senza meteo.
     */
    fun universi(giorno: LocalDate): Map<String, Set<String>> {
        val strati = stratiDelGiorno(giorno)
        return cacheUniversi.getOrPut(strati.map { it.nome }) {
            val out = HashMap<String, MutableSet<String>>()
            val pools = HashMap<String, List<String>>()
            fun aggiungi(regole: RegoleCasuali, strato: Strato) {
                val liste = listOf(regole.weekday, regole.weekend) + NOMI_GIORNI.values.map { regole.overrides[it] }
                for (lista in liste) {
                    for (regola in lista.orEmpty()) {
                        val vista = applicaStrato(regola, strato)
                        val pool = pools.getOrPut(firma(vista)) { candidate(vista) }
                        out.getOrPut(chiaveFascia(regola)) { HashSet() } += pool
                    }
                }
            }
            for (strato in strati) {
                for (periodo in strato.periodi) {
                    if (!periodo.regole.vuote) aggiungi(periodo.regole, strato)
                }
            }
            aggiungi(config.regole, strati.last())
            out
        }
    }

    /**
     * _ricerca_finestra: le immagini del pool nell'ordine in cui la finestra
     * le cerca. Il mazzo e' quello della fascia se il pool ci sta dentro,
     * altrimenti (pioggia con immagini fuori dalla fascia) uno della regola,
     * col seme della firma.
     *
     * Prima le carte del gruppo del giorno, dal mazzo di quel gruppo. Poi le
     * altre, dal mazzo intero, cominciando dai gruppi piu' lontani da oggi. In
     * fondo le immagini con un ingresso futuro. `giorno` e' quello della
     * sequenza.
     *
     * Con la priorita' delle nuvole il mazzo e' solo quello delle nuvole, col
     * seme della firma e senza gruppi: nel mazzo della fascia una sola di loro
     * stava di solito nel gruppo del giorno, e usciva a ogni finestra.
     */
    fun ricercaFinestra(giorno: LocalDate, regola: Regola, firma: String, pool: List<String>, ordinale: Int): List<String> {
        if (regola.nuvole) {
            val ingresso = pool.mapNotNull { c ->
                config.ingressi[c]?.let { c to finestreFinoA(regola, it, regola.rotate) }
            }.toMap()
            val (mazzo, pos) = giroDi(pool, ingresso, firma, ordinale)
            val ordine = ordineDiRicerca(mazzo, pos)
            val visti = ordine.toSet()
            return primaIlMeteo(regola, ordine + pool.filter { it !in visti })
        }
        val chiave = chiaveFascia(regola)
        val universo = universi(giorno)[chiave].orEmpty()
        val (seme, carte) = if (universo.containsAll(pool)) chiave to universo.ordinate() else firma to pool
        val nelPool = pool.toSet()
        val rotate = regola.rotate

        // Il gruppo e' quello del giorno di calendario, anche per la coda dopo
        // la mezzanotte. Il posto nel mazzo del gruppo si conta dal giorno a cui
        // la finestra appartiene.
        val gruppo = Math.floorMod(indiceDi(giorno), GRUPPI)
        val (indice, posto) = giornoDellOrdinale(regola, ordinale, rotate, giorno)
        val delGruppo = carte.filter { gruppoImmagine(it) == gruppo }
        val ingressoGruppo = delGruppo.mapNotNull { c ->
            config.ingressi[c]?.let { c to finestreDelGruppoFinoA(regola, it, gruppo, rotate) }
        }.toMap()
        val nelGruppo = posto + finestreDelGruppoFinoA(regola, EPOCH.plusDays(indice.toLong()), gruppo, rotate)
        val (mazzoGruppo, posGruppo) = giroDi(delGruppo, ingressoGruppo, seme, nelGruppo)
        val ordine = ordineDiRicerca(mazzoGruppo, posGruppo).filter { it in nelPool }.toMutableList()
        val visti = ordine.toMutableSet()

        val ingresso = carte.mapNotNull { c ->
            config.ingressi[c]?.let { c to finestreFinoA(regola, it, rotate) }
        }.toMap()
        val (mazzo, pos) = giroDi(carte, ingresso, seme, ordinale)
        // sortedByDescending e' stabile: a pari distanza resta l'ordine del mazzo
        val altre = ordineDiRicerca(mazzo, pos).filter { it in nelPool && it !in visti }
            .sortedByDescending { distanzaGruppi(gruppoImmagine(it), gruppo) }
        ordine += altre
        visti += altre
        return primaIlMeteo(regola, ordine + pool.filter { it !in visti })
    }

    /**
     * _prima_il_meteo: nella fascia di un evento, col brutto tempo, l'ordine di
     * ricerca con davanti le sue immagini col tempo che fa (pioggia; temporale
     * poi pioggia; nuvole nelle ore con la priorita'), poi le altre sue, e in
     * fondo quelle senza i suoi tag che la fascia ammette coi propri.
     */
    private fun primaIlMeteo(regola: Regola, ordine: List<String>): List<String> {
        if (regola.meteoCon.isEmpty()) return ordine
        val gruppi = when {
            regola.meteo == StatoMeteo.TEMPORALE -> listOf(setOf(StatoMeteo.TEMPORALE.tag), setOf(StatoMeteo.PIOGGIA.tag))
            regola.meteo == StatoMeteo.PIOGGIA -> listOf(setOf(StatoMeteo.PIOGGIA.tag))
            regola.meteo == StatoMeteo.NUVOLOSO && regola.nuvole -> listOf(setOf(TAG_NUVOLE))
            else -> return ordine
        }
        val libreria = config.libreria
        val propri = regola.meteoCon.toSet()
        val sue = ordine.filter { img -> libreria[img].orEmpty().any { it in propri } }
        val davanti = mutableListOf<String>()
        val presi = mutableSetOf<String>()
        for (gruppo in gruppi + listOf(null)) {
            for (c in sue) {
                if (c !in presi && (gruppo == null || libreria[c].orEmpty().any { it in gruppo })) {
                    davanti += c
                    presi += c
                }
            }
        }
        return davanti + ordine.filter { it !in presi }
    }

    // ── Priorita' ────────────────────────────────────────────────────────────

    private val cacheRegole = object : LinkedHashMap<LocalDate, List<RegolaDelGiorno>>() {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<LocalDate, List<RegolaDelGiorno>>?) = size > 4
    }

    /**
     * Le regole del giorno in ordine di priorita', coi confini risolti. Strato
     * per strato, dall'evento piu' interno alla stagione: override del giorno,
     * feriali/weekend, e nel weekend il ripiego sulle feriali (un festivo
     * conta come domenica). In fondo le regole di base, viste attraverso la stagione.
     */
    fun regoleDelGiorno(giorno: LocalDate): List<RegolaDelGiorno> = cacheRegole.getOrPut(giorno) {
        // nome_del_giorno: un festivo conta come domenica
        val giornoSettimana = if (festivoDelGiorno(giorno) != null) DayOfWeek.SUNDAY else giorno.dayOfWeek
        val nomeGiorno = NOMI_GIORNI.getValue(giornoSettimana)
        val chiave = if (giornoSettimana in WEEKEND) "weekend" else "weekday"
        val strati = stratiDelGiorno(giorno)

        fun fontiDi(regole: RegoleCasuali, etichetta: String): List<Pair<List<Regola>?, String>> {
            val fonti = mutableListOf(
                regole.overrides[nomeGiorno] to "${etichetta}override $nomeGiorno",
                (if (chiave == "weekend") regole.weekend else regole.weekday) to "$etichetta$chiave",
            )
            if (chiave == "weekend") fonti += regole.weekday to "${etichetta}fallback weekday"
            return fonti
        }

        val out = mutableListOf<RegolaDelGiorno>()
        fun aggiungi(fonti: List<Pair<List<Regola>?, String>>, strato: Strato, suffisso: String = "") {
            for ((regole, origine) in fonti) {
                for (regola in regole.orEmpty()) {
                    val (start, end) = confini(regola, giorno)
                    if (Sole.fasciaAssente(regola.from, regola.to, start, end)) continue
                    out += RegolaDelGiorno(applicaStrato(regola, strato), origine + suffisso, start, end)
                }
            }
        }

        for (strato in strati) {
            for (periodo in strato.periodi) {
                if (!periodo.regole.vuote) aggiungi(fontiDi(periodo.regole, "${strato.tipo} ${periodo.nome} "), strato)
            }
        }
        val stagione = strati.last()
        aggiungi(fontiDi(config.regole, ""), stagione, " [${stagione.nome}]")
        out
    }

    /** _copre: se la fascia contiene quel minuto. La fine e' esclusa. */
    private fun copre(start: Int, end: Int, minuto: Int): Boolean = when {
        start == end -> true
        start < end -> minuto in start until end
        else -> minuto >= start || minuto < end
    }

    /** {ora: stato} delle 24 ore, o null col meteo disattivato: come meteo.del_giorno. */
    fun meteoDelGiorno(giorno: LocalDate): Map<Int, StatoMeteo>? {
        if (!config.meteoAttivo) return null
        val noti = fonteMeteo.ore(giorno)
        return (0 until 24).associateWith { noti[it] ?: StatoMeteo.ASCIUTTO }
    }

    /** regole_candidate: le regole che coprono quell'istante, in priorita', col meteo dell'ora. */
    fun regoleCandidate(quando: LocalDateTime): List<Pair<Regola, String>> {
        val minuto = quando.hour * 60 + quando.minute
        val oreMeteo = meteoDelGiorno(quando.toLocalDate())
        val stato = oreMeteo?.get(quando.hour)
        val coprono = regoleDelGiorno(quando.toLocalDate()).filter { copre(it.start, it.end, minuto) }
        if (stato?.colTempo != true) return coprono.map { conMeteo(it.regola, stato, null) to it.origine }
        val regole = coprono.map { it.regola }
        val percento = prioritaNuvole(oreMeteo.orEmpty(), quando.hour)
        return coprono.mapIndexed { i, r ->
            val momenti = momentiMeteo(regole, i)
            var variante = conMeteo(r.regola, stato, momenti)
            // La priorita' delle nuvole, come nella sequenza ma senza sapere cosa
            // e' gia' uscito oggi ne' cosa ha deciso la finestra al suo inizio
            if (percento > 0 && estrattaNuvole(r.regola, ordinale(r.regola, quando, r.regola.rotate), percento) &&
                haNuvole(candidate(variante))
            ) {
                variante = conMeteo(r.regola, stato, momenti, nuvole = true)
            }
            variante to r.origine
        }
    }

    // ── La sequenza del giorno ───────────────────────────────────────────────

    /**
     * Tutte le finestre di rotazione della giornata fino a `finoA` (minuto),
     * con l'immagine assegnata a ognuna: in ogni minuto vince la prima regola
     * che lo copre e ha immagini, e ogni finestra nuova pesca dal mazzo la prima
     * carta non ancora uscita oggi. Non legge e non scrive nulla.
     *
     * Il meteo delle ore passate non entra nel conto di cosa e' gia' uscito:
     * ogni dispositivo ne ha un ricordo suo (chi era spento non ce l'ha). Le
     * immagini gia' uscite prima di una finestra sono quelle di una giornata
     * di riferimento che ha da mezzanotte il tempo di quest'ora: e' uguale per
     * tutti. In piu' una finestra salta le immagini uscite davvero oggi col
     * meteo che il dispositivo conosce, perche' dopo un cambio di tempo non
     * tornino quelle di prima: con lo stesso meteo due dispositivi danno
     * sempre la stessa immagine, con un passato diverso possono divergere solo
     * quando la carta di turno era gia' uscita su uno dei due.
     */
    fun sequenzaGiornaliera(giorno: LocalDate, finoA: Int = 1439): List<Finestra> {
        val oreMeteo = meteoDelGiorno(giorno).orEmpty()
        val stati = (0..minOf(finoA, 1439) / 60).mapNotNull { oreMeteo[it] }.toSet()
        val riferimenti = stati.associateWith { stato -> sequenza(giorno, finoA, (0 until 24).associateWith { stato }) }
        if (riferimenti.isEmpty()) return sequenza(giorno, finoA, oreMeteo)
        if (riferimenti.size == 1 && oreMeteo.size == 24 && oreMeteo.values.toSet().size == 1) {
            return riferimenti.values.first()
        }
        return sequenza(giorno, finoA, oreMeteo, riferimenti)
    }

    /**
     * La passata di sequenzaGiornaliera col meteo `oreMeteo`. Senza
     * `riferimenti` ogni finestra salta le immagini uscite in quelle prima:
     * cosi' si fanno le giornate di riferimento, con lo stesso tempo a tutte
     * le ore. Con `riferimenti` una finestra salta le immagini che la giornata
     * del suo stato ha dato alle finestre gia' finite, e anche quelle uscite
     * davvero, qui, nelle finestre prima: senza, un'immagine mostrata col sole
     * tornava nella finestra di pioggia dopo (atletica_ostacoli il 14/11). Se
     * le libere finiscono si rinuncia prima a quelle uscite qui, poi a tutte.
     * Come _sequenza in app.py.
     */
    private fun sequenza(
        giorno: LocalDate,
        finoA: Int,
        oreMeteo: Map<Int, StatoMeteo>,
        riferimenti: Map<StatoMeteo, List<Finestra>>? = null,
    ): List<Finestra> {
        val regole = regoleDelGiorno(giorno)
        if (regole.isEmpty()) return emptyList()

        val pools = HashMap<String, List<String>>() // una volta per firma, non per finestra
        var usate: MutableSet<String> = HashSet()
        // Con `riferimenti`: le immagini date qui alle finestre gia' assegnate,
        // e quelle che la giornata del proprio stato ha dato alle finestre finite
        val vere = HashSet<String>()
        var proprie: Set<String> = emptySet()
        // Per stato: le finestre della sua giornata di riferimento cominciate
        // fin qui, e le immagini di quelle gia' finite
        val iniziate = HashMap<StatoMeteo, Int>()
        val uscite = HashMap<StatoMeteo, MutableSet<String>>()
        val sequenza = mutableListOf<Finestra>()
        var ultimaFinestra: Pair<String, Int>? = null
        // La priorita' delle nuvole: se la finestra pesca solo fra le immagini
        // di nuvole. Lo decide una volta, al suo primo minuto nuvoloso con
        // priorita', e resta cosi' finche' e' nuvoloso
        val soloNuvole = HashMap<Pair<Int, Int>, Boolean>()

        for (minuto in 0..minOf(finoA, 1439)) {
            val t = giorno.atStartOfDay().plusMinutes(minuto.toLong())
            val stato = oreMeteo[minuto / 60]
            if (riferimenti != null) {
                // Uscita, nella giornata di riferimento, e' l'immagine di una
                // finestra finita: quella della finestra in corso resta libera
                for ((s, giornata) in riferimenti) {
                    var i = iniziate[s] ?: 0
                    while (i < giornata.size && giornata[i].minuto <= minuto) {
                        if (i > 0) uscite.getOrPut(s) { HashSet() } += giornata[i - 1].immagine
                        i++
                    }
                    iniziate[s] = i
                }
                proprie = uscite[stato] ?: emptySet()
                usate = (proprie + vere).toMutableSet()
            }
            val percento = prioritaNuvole(oreMeteo, minuto / 60)
            val coprono = regole.withIndex().filter { (_, r) -> copre(r.start, r.end, minuto) }

            var scelto: Triple<RegolaDelGiorno, Regola, String>? = null
            var pool: List<String> = emptyList()
            for ((pos, voce) in coprono.withIndex()) {
                val (k, rdg) = voce
                val momenti = if (stato?.colTempo == true) momentiMeteo(coprono.map { it.value.regola }, pos) else null
                var regola = conMeteo(rdg.regola, stato, momenti)
                var firma = firma(regola)
                pool = pools.getOrPut(firma) { candidate(regola).ordinate() }
                if (pool.isEmpty()) continue
                if (stato == StatoMeteo.NUVOLOSO && (percento > 0 || soloNuvole.isNotEmpty())) {
                    // Le prime ore nuvolose: la finestra tira, e se le va bene (e
                    // nel pool c'e' un'immagine di nuvole) pesca solo fra quelle
                    val nFinestra = ordinale(rdg.regola, t, rdg.regola.rotate)
                    val chiave = k to nFinestra
                    if (percento > 0 && chiave !in soloNuvole) {
                        soloNuvole[chiave] = haNuvole(pool) && estrattaNuvole(rdg.regola, nFinestra, percento)
                    }
                    if (soloNuvole[chiave] == true) {
                        regola = conMeteo(rdg.regola, stato, momenti, nuvole = true)
                        firma = firma(regola)
                        pool = pools.getOrPut(firma) { candidate(regola).ordinate() }
                    }
                }
                scelto = Triple(rdg, regola, firma)
                break
            }
            val (rdg, regola, firma) = scelto ?: continue

            val ordinale = ordinale(regola, t, regola.rotate)
            val finestra = firma to ordinale
            if (finestra == ultimaFinestra) continue // stessa finestra del minuto prima
            ultimaFinestra = finestra

            // La prima non ancora uscita oggi; se sono uscite tutte, la carta di
            // turno. Con la priorita' delle nuvole decide solo il loro mazzo: nei
            // giorni misti le "uscite" sono quelle della giornata di riferimento,
            // che le nuvole le ha date nelle sue prime ore, non in queste.
            val ricerca = ricercaFinestra(giorno, regola, firma, pool, ordinale)
            // Negli eventi il pool e' quello intero, con davanti le immagini di
            // nuvole (primaIlMeteo): si cerca la prima non uscita, come sempre
            val scelta = if (regola.nuvole && regola.meteoCon.isEmpty()) {
                ricerca[0]
            } else {
                ricerca.firstOrNull { it !in usate } ?: ricerca.firstOrNull { it !in proprie } ?: ricerca[0]
            }
            if (riferimenti == null) usate += scelta else vere += scelta

            sequenza += Finestra(minuto, regola, rdg.origine, firma, ordinale, scelta, pool.size, giorno)
        }
        return sequenza
    }

    /**
     * La finestra di adesso, con l'immagine che le tocca, o null se nessuna
     * regola copre quell'istante con almeno un'immagine. E' la scelta di
     * resolve_random, senza il memo di log.json: un'estrazione forzata o un
     * file mancante li gestisce chi sta sopra.
     */
    fun scelta(quando: LocalDateTime): Finestra? =
        sceltaIn(quando, sequenzaGiornaliera(quando.toLocalDate(), quando.hour * 60 + quando.minute))

    /**
     * Come scelta, su una sequenza del giorno gia' calcolata, intera o fino ad
     * adesso: le finestre fino a un minuto non dipendono da quelle dopo.
     */
    fun sceltaIn(quando: LocalDateTime, sequenza: List<Finestra>): Finestra? {
        if (regoleCandidate(quando).none { (regola, _) -> candidate(regola).isNotEmpty() }) return null
        val minuto = quando.hour * 60 + quando.minute
        return sequenza.lastOrNull { it.minuto <= minuto }
    }

    /**
     * Il pool della finestra nell'ordine in cui la finestra lo cerca: il primo
     * elemento non ancora uscito oggi e' l'immagine della finestra. Serve a chi
     * sta sopra per scegliere un ripiego senza toccare la sequenza.
     */
    fun mazzoDi(finestra: Finestra): List<String> =
        ricercaFinestra(
            finestra.giorno, finestra.regola, finestra.firma,
            candidate(finestra.regola).ordinate(), finestra.ordinale,
        )

    companion object {
        private const val ANNO_BISESTILE = 2024
        private val WEEKEND = setOf(DayOfWeek.SATURDAY, DayOfWeek.SUNDAY)
        private val NOMI_GIORNI = DayOfWeek.values().associateWith { it.name.lowercase() }

        private fun confrontaByte(a: ByteArray, b: ByteArray): Int {
            for (i in 0 until minOf(a.size, b.size)) {
                val c = (a[i].toInt() and 0xFF).compareTo(b[i].toInt() and 0xFF)
                if (c != 0) return c
            }
            return a.size.compareTo(b.size)
        }
    }
}
