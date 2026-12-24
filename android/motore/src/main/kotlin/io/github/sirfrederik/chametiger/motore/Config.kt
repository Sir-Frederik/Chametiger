package io.github.sirfrederik.chametiger.motore

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.jsonObject
import java.time.LocalDate

// config.json letto come lo legge app.py: stesse chiavi, stessi default di
// ensure_defaults, stesse conversioni di str()/int()/bool() sui valori.

const val DEFAULT_LAT = 40.8518
const val DEFAULT_LON = 14.2681
const val DEFAULT_MINIMO_METEO = 2
const val DEFAULT_ORE_METEO = 5.0

/** Le fonti delle previsioni, come meteo.FONTI: la chiave nel config. */
const val FONTE_MET_NORWAY = "met_norway"
const val FONTE_OPEN_METEO = "open_meteo"
/** I mm in un'ora da cui Open-Meteo conta come pioggia, come meteo.DEFAULT_SOGLIA_MM. */
const val DEFAULT_SOGLIA_MM = 1.0
/** La copertura del cielo (%) da cui Open-Meteo conta come nuvoloso, come meteo.DEFAULT_SOGLIA_NUVOLE. */
const val DEFAULT_SOGLIA_NUVOLE = 90.0
/**
 * Nelle prime ore nuvolose di fila, la probabilita' (%) che una finestra peschi
 * solo fra le immagini di nuvole, come meteo.DEFAULT_PRIORITA_NUVOLE.
 */
val DEFAULT_PRIORITA_NUVOLE = listOf(100, 60, 40)

/** Il tag delle immagini di cielo coperto, come meteo.TAG_NUVOLE. Per pioggia e temporale il tag e' il nome dello stato. */
const val TAG_NUVOLE = "nuvole"

enum class StatoMeteo(val tag: String) {
    ASCIUTTO("asciutto"),
    /** Cielo coperto o pioggia leggera: ammette le immagini TAG_NUVOLE accanto a quelle di sempre. */
    NUVOLOSO("nuvoloso"),
    PIOGGIA("pioggia"),
    TEMPORALE("temporale");

    /** Pioggia o temporale: gli stati che restringono il pool, come _TAG_METEO. */
    val piove: Boolean get() = this == PIOGGIA || this == TEMPORALE

    /** Gli stati in cui le immagini del tempo entrano nella fascia coi momenti, come _STATI_METEO. */
    val colTempo: Boolean get() = this != ASCIUTTO
}

/**
 * Una fascia oraria. I campi dopo `veto` non esistono nel config: li aggiungono
 * patch_rule (lo strato del giorno) e _con_meteo (il tempo dell'ora), sempre
 * su una copia.
 */
data class Regola(
    val from: String?,
    val to: String?,
    val include: List<String> = emptyList(),
    val exclude: List<String> = emptyList(),
    val match: String = "all",
    val rotate: Int = 60,
    val prefer: List<String> = emptyList(),
    val preferMin: Int? = null,
    val veto: List<String> = emptyList(),
    val seasonExclude: List<String> = emptyList(),
    val seasonal: List<String> = emptyList(),
    val periodo: String? = null,
    val meteo: StatoMeteo? = null,
    val momenti: List<String> = emptyList(),
    /** La priorita' delle nuvole: la finestra pesca solo fra le immagini TAG_NUVOLE. */
    val nuvole: Boolean = false,
    /** meteo_con: col tempo entrano solo le immagini con uno di questi tag (i tag dell'evento). */
    val meteoCon: List<String> = emptyList(),
) {
    val matchAny: Boolean get() = match == "any"
}

/** Le fasce di base o quelle proprie di un periodo: feriali, weekend, override. */
data class RegoleCasuali(
    val weekday: List<Regola>?,
    val weekend: List<Regola>?,
    val overrides: Map<String, List<Regola>?>,
    /** `random_rules` assente o `{}`: il periodo non ha fasce proprie. */
    val vuote: Boolean,
)

/** Una stagione o un evento. */
data class Periodo(
    val nome: String,
    val from: String,
    val to: String,
    val tags: List<String>,
    val veto: List<String>,
    val require: List<String>,
    val prefer: List<String>,
    val preferMin: Int,
    val regole: RegoleCasuali,
)

/** Una voce di festivi.personali: un giorno segnato a mano come festivo, ogni anno. */
data class FestivoPersonale(val data: String, val nota: String)

data class Config(
    val basePath: String,
    val pathMap: Map<String, String>,
    /** Nell'ordine del file: conta per i pareggi, come i dict di Python. */
    val libreria: Map<String, List<String>>,
    /** config["ingressi"]: il giorno in cui ogni immagine e' entrata nei mazzi. */
    val ingressi: Map<String, LocalDate> = emptyMap(),
    val regole: RegoleCasuali,
    val stagioni: List<Periodo>,
    val eventi: List<Periodo>,
    val meteoAttivo: Boolean,
    val meteoMinimo: Int,
    /** meteo.impostazioni: ogni quante ore riscaricare le previsioni, fra 1 e 10. */
    val meteoOre: Double,
    /** meteo.fonte: FONTE_MET_NORWAY se manca o non e' una fonte nota. */
    val meteoFonte: String = FONTE_MET_NORWAY,
    /** meteo.soglia_mm: vale solo per Open-Meteo. */
    val meteoSogliaMm: Double = DEFAULT_SOGLIA_MM,
    /** meteo.soglia_nuvole: vale solo per Open-Meteo. */
    val meteoSogliaNuvole: Double = DEFAULT_SOGLIA_NUVOLE,
    /** meteo.priorita_nuvole: una percentuale per ora nuvolosa di fila; vuota, nessuna priorita'. */
    val meteoPrioritaNuvole: List<Int> = DEFAULT_PRIORITA_NUVOLE,
    /** festivi.paese se festivi.attivo, altrimenti null: i festivi nazionali contano come domenica. */
    val festivi: String? = null,
    /** festivi.personali: contano come domenica anche con festivi.attivo falso e dentro un evento. */
    val festiviPersonali: List<FestivoPersonale> = emptyList(),
    private val latitude: JsonElement?,
    private val longitude: JsonElement?,
    private val positionMap: JsonElement?,
) {
    /**
     * Latitudine e longitudine del dispositivo, come sun.coords: position_map
     * sopra latitude/longitude, Napoli se i valori non sono numeri.
     */
    fun coordinate(dispositivo: String): Pair<Double, Double> {
        val voce = (positionMap as? JsonObject)?.get(dispositivo)
        val mappa = when {
            voce == null || !pyBool(voce) -> JsonObject(emptyMap())
            voce is JsonObject -> voce
            else -> return DEFAULT_LAT to DEFAULT_LON
        }
        val lat = pyFloat(mappa["latitude"] ?: latitude ?: JsonPrimitive(DEFAULT_LAT))
        val lon = pyFloat(mappa["longitude"] ?: longitude ?: JsonPrimitive(DEFAULT_LON))
        if (lat == null || lon == null) return DEFAULT_LAT to DEFAULT_LON
        return lat to lon
    }

    /**
     * Le coordinate comuni del config (latitude/longitude), uguali su ogni
     * dispositivo, come sun.coords_riferimento: con queste si contano le
     * finestre. Napoli se i valori non sono numeri.
     */
    fun coordinateDiRiferimento(): Pair<Double, Double> {
        val lat = pyFloat(latitude ?: JsonPrimitive(DEFAULT_LAT))
        val lon = pyFloat(longitude ?: JsonPrimitive(DEFAULT_LON))
        if (lat == null || lon == null) return DEFAULT_LAT to DEFAULT_LON
        return lat to lon
    }

    /** Se il dispositivo ha una sua voce in position_map: senza, valgono latitude/longitude. */
    fun inPositionMap(dispositivo: String): Boolean =
        (positionMap as? JsonObject)?.containsKey(dispositivo) == true

    /** Le coordinate scritte nel config, col loro nome: latitude/longitude e ogni voce di position_map. */
    fun posizioniNote(): Map<String, Pair<Double, Double>> {
        val note = LinkedHashMap<String, Pair<Double, Double>>()
        val lat = latitude?.let { pyFloat(it) }
        val lon = longitude?.let { pyFloat(it) }
        if (lat != null && lon != null) note["latitude/longitude"] = lat to lon
        (positionMap as? JsonObject)?.keys?.forEach { note["position_map $it"] = coordinate(it) }
        return note
    }

    /** Lo stesso config con queste coordinate come voce del dispositivo in position_map. */
    fun conPosizione(dispositivo: String, lat: Double, lon: Double): Config {
        val voce = JsonObject(mapOf("latitude" to JsonPrimitive(lat), "longitude" to JsonPrimitive(lon)))
        return copy(positionMap = JsonObject((positionMap as? JsonObject).orEmpty() + (dispositivo to voce)))
    }

    /** Tutti i tag dichiarati da stagioni ed eventi: il vocabolario "stagionale". */
    val tagStagionali: Set<String> by lazy {
        (stagioni + eventi).flatMapTo(mutableSetOf()) { it.tags }
    }

    companion object {
        fun leggi(testo: String): Config = da(Json.parseToJsonElement(testo).jsonObject)

        fun da(cfg: JsonObject): Config {
            val meteo = cfg["meteo"]
            val m = if (meteo != null && meteo !is JsonNull) meteo as? JsonObject else null
            return Config(
                basePath = cfg["base_path"]?.let { pyStr(it) } ?: "",
                pathMap = (cfg["path_map"] as? JsonObject)
                    ?.mapValues { pyStr(it.value) } ?: emptyMap(),
                libreria = (cfg["image_library"] as? JsonObject)
                    ?.entries?.associateTo(LinkedHashMap()) { it.key to listaStr(it.value) }
                    ?: LinkedHashMap(),
                ingressi = dateIngresso(cfg["ingressi"]),
                regole = regoleCasuali(cfg["random_rules"]),
                stagioni = listaPeriodi(cfg["seasons"]),
                eventi = listaPeriodi(cfg["events"]),
                // ensure_defaults mette {"attivo": true, ...} solo se la chiave manca
                meteoAttivo = if (meteo == null) true else pyBool(m?.get("attivo") ?: JsonPrimitive(true)),
                meteoMinimo = minimoMeteo(m),
                meteoOre = (m?.get("aggiorna_ore")?.let { pyFloat(it) } ?: DEFAULT_ORE_METEO)
                    .let { minOf(maxOf(it, 1.0), 10.0) },
                meteoFonte = (m?.get("fonte") as? JsonPrimitive)?.takeIf { it.isString }?.content
                    ?.takeIf { it == FONTE_OPEN_METEO } ?: FONTE_MET_NORWAY,
                meteoSogliaMm = (m?.get("soglia_mm")?.let { pyFloat(it) } ?: DEFAULT_SOGLIA_MM)
                    .let { if (it > 0) it else DEFAULT_SOGLIA_MM },
                meteoSogliaNuvole = (m?.get("soglia_nuvole")?.let { pyFloat(it) } ?: DEFAULT_SOGLIA_NUVOLE)
                    .let { if (it > 0 && it <= 100) it else DEFAULT_SOGLIA_NUVOLE },
                meteoPrioritaNuvole = prioritaNuvole(m),
                festivi = paeseFestivi(cfg["festivi"]),
                festiviPersonali = festiviPersonali(cfg["festivi"]),
                latitude = cfg["latitude"],
                longitude = cfg["longitude"],
                positionMap = cfg["position_map"],
            )
        }

        private val RE_DATA = Regex("[0-9]{4}-[0-9]{2}-[0-9]{2}")

        /** _date_ingresso: {immagine: "AAAA-MM-GG"}; le date non valide si ignorano. */
        private fun dateIngresso(e: JsonElement?): Map<String, LocalDate> {
            val voci = e as? JsonObject ?: return emptyMap()
            val out = HashMap<String, LocalDate>()
            for ((img, valore) in voci) {
                val testo = (valore as? JsonPrimitive)?.takeIf { it.isString }?.content ?: continue
                if (!RE_DATA.matches(testo)) continue
                runCatching { LocalDate.parse(testo) }.getOrNull()?.let { out[img] = it }
            }
            return out
        }

        /** meteo.priorita_nuvole: se non e' una lista di numeri valgono quelle di default. */
        private fun prioritaNuvole(m: JsonObject?): List<Int> {
            val lista = (m?.get("nuvole_priorita") ?: return DEFAULT_PRIORITA_NUVOLE) as? JsonArray
                ?: return DEFAULT_PRIORITA_NUVOLE
            return lista.map { e ->
                val x = pyFloat(e)?.takeIf { it.isFinite() } ?: return DEFAULT_PRIORITA_NUVOLE
                x.toInt().coerceIn(0, 100) // int(float(x)): verso lo zero
            }
        }

        /** festivo_del_giorno: str(paese or "IT") se festivi e' un oggetto con attivo vero, altrimenti null. */
        private fun paeseFestivi(e: JsonElement?): String? {
            val f = e as? JsonObject ?: return null
            if (!pyBool(f["attivo"] ?: return null)) return null
            return f["paese"]?.takeIf { pyBool(it) }?.let { pyStr(it) } ?: "IT"
        }

        /** festivi.personali: [{"data": "12-24", "nota": "vigilia"}]; le voci che non sono oggetti si ignorano. */
        private fun festiviPersonali(e: JsonElement?): List<FestivoPersonale> {
            fun testo(v: JsonElement?) = v?.takeIf { pyBool(it) }?.let { pyStr(it) } ?: ""
            return ((e as? JsonObject)?.get("personali") as? JsonArray).orEmpty()
                .mapNotNull { it as? JsonObject }
                .map { FestivoPersonale(testo(it["data"]), testo(it["nota"])) }
        }

        private fun minimoMeteo(m: JsonObject?): Int {
            val valore = m?.get("minimo") ?: return DEFAULT_MINIMO_METEO
            return maxOf(1, pyIntOf(valore) ?: return DEFAULT_MINIMO_METEO)
        }

        private fun listaPeriodi(e: JsonElement?): List<Periodo> =
            (e as? JsonArray)?.mapNotNull { (it as? JsonObject)?.let(::periodo) } ?: emptyList()

        private fun periodo(p: JsonObject) = Periodo(
            nome = p["name"]?.let { pyStr(it) } ?: "?",
            from = p["from"]?.let { pyStr(it) } ?: "",
            to = p["to"]?.let { pyStr(it) } ?: "",
            tags = listaStr(p["tags"]),
            veto = listaStr(p["veto"]),
            require = listaStr(p["require"]),
            prefer = listaStr(p["prefer"]),
            // int(period.get("prefer_min") or 0)
            preferMin = p["prefer_min"]?.takeIf { pyBool(it) }?.let { pyIntOf(it) } ?: 0,
            regole = regoleCasuali(p["random_rules"]),
        )

        private fun regoleCasuali(e: JsonElement?): RegoleCasuali {
            val o = e as? JsonObject
            val overrides = o?.get("overrides") as? JsonObject
            return RegoleCasuali(
                weekday = listaRegole(o?.get("weekday")),
                weekend = listaRegole(o?.get("weekend")),
                overrides = overrides?.mapValues { listaRegole(it.value) } ?: emptyMap(),
                vuote = o == null || o.isEmpty(),
            )
        }

        private fun listaRegole(e: JsonElement?): List<Regola>? =
            (e as? JsonArray)?.mapNotNull { (it as? JsonObject)?.let(::regola) }

        private fun regola(r: JsonObject) = Regola(
            from = r["from"]?.let { pyStr(it) },
            to = r["to"]?.let { pyStr(it) },
            include = listaStr(r["include"]),
            exclude = listaStr(r["exclude"]),
            match = r["match"]?.let { pyStr(it) } ?: "all",
            rotate = rotateDi(r["rotate_minutes"]),
            prefer = listaStr(r["prefer"]),
            preferMin = r["prefer_min"]?.takeIf { it !is JsonNull }?.let { pyIntOf(it) ?: 1 },
            veto = listaStr(r["veto"]),
        )

        /** _rotate_of: int(rotate_minutes), 60 se assente, non valido o minore di 1. */
        private fun rotateDi(e: JsonElement?): Int {
            val r = (e ?: return 60).let { pyIntOf(it) } ?: return 60
            return if (r >= 1) r else 60
        }
    }
}

// ── Conversioni alla Python ─────────────────────────────────────────────────

/** `str(x)` di Python. */
internal fun pyStr(e: JsonElement): String = when (e) {
    is JsonNull -> "None"
    is JsonPrimitive -> when {
        e.isString -> e.content
        e.booleanOrNull != null -> if (e.booleanOrNull == true) "True" else "False"
        else -> e.content
    }
    else -> e.toString()
}

/** `int(x)` di Python, o null dove Python solleverebbe un'eccezione. */
internal fun pyIntOf(e: JsonElement): Int? = when (e) {
    is JsonNull -> null
    is JsonPrimitive -> when {
        e.isString -> pyInt(e.content)
        e.booleanOrNull != null -> if (e.booleanOrNull == true) 1 else 0
        else -> e.content.toIntOrNull() ?: e.content.toDoubleOrNull()?.toInt()
    }
    else -> null
}

/** `float(x)` di Python, o null dove Python solleverebbe un'eccezione. */
internal fun pyFloat(e: JsonElement): Double? = when (e) {
    is JsonNull -> null
    is JsonPrimitive -> when {
        e.booleanOrNull != null && !e.isString -> if (e.booleanOrNull == true) 1.0 else 0.0
        else -> e.content.trim().toDoubleOrNull()
    }
    else -> null
}

/** `bool(x)` di Python. */
internal fun pyBool(e: JsonElement): Boolean = when (e) {
    is JsonNull -> false
    is JsonArray -> e.isNotEmpty()
    is JsonObject -> e.isNotEmpty()
    is JsonPrimitive -> when {
        e.isString -> e.content.isNotEmpty()
        e.booleanOrNull != null -> e.booleanOrNull == true
        else -> (e.content.toDoubleOrNull() ?: 0.0) != 0.0
    }
}

/** `list(x or [])` per una lista di tag. */
private fun listaStr(e: JsonElement?): List<String> =
    (e as? JsonArray)?.map { pyStr(it) } ?: emptyList()
