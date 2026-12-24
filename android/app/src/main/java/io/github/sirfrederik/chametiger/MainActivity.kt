package io.github.sirfrederik.chametiger

import android.Manifest
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import io.github.sirfrederik.chametiger.motore.FONTE_MET_NORWAY
import io.github.sirfrederik.chametiger.motore.FONTE_OPEN_METEO
import io.github.sirfrederik.chametiger.strato.CartellaDrive
import io.github.sirfrederik.chametiger.strato.Ciclo
import io.github.sirfrederik.chametiger.strato.Motivo
import io.github.sirfrederik.chametiger.strato.ORE_PREVISTE
import io.github.sirfrederik.chametiger.strato.Valutazione
import io.github.sirfrederik.chametiger.strato.ZONA
import io.github.sirfrederik.chametiger.ui.theme.ChametigerMobileTheme
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.time.Instant
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.Locale
import kotlin.math.roundToInt

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        LavoroSfondo.programma(this)
        enableEdgeToEdge()
        setContent {
            ChametigerMobileTheme {
                Scaffold(modifier = Modifier.fillMaxSize()) { innerPadding ->
                    SchermataAnteprima(Modifier.padding(innerPadding))
                }
            }
        }
    }
}

/** Il risultato di un calcolo: l'anteprima o il motivo per cui non c'e'. */
private sealed interface Stato {
    data object InCorso : Stato
    data class Pronta(val anteprima: Anteprima) : Stato
    data class Errore(val messaggio: String) : Stato
}

@Composable
private fun SchermataAnteprima(modifier: Modifier = Modifier) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val cartella = remember { cartella(context) }
    var giro by remember { mutableIntStateOf(0) }
    var stato by remember { mutableStateOf<Stato>(Stato.InCorso) }
    var occupato by remember { mutableStateOf(false) }
    var esitoRicontrollo by remember { mutableStateOf<String?>(null) }
    var esitoMeteo by remember { mutableStateOf<String?>(null) }

    // Ricalcola a ogni minuto, quando cambia un'impostazione e dopo un'azione. Il
    // config si rilegge ogni volta: si aggiorna copiandolo via USB.
    LaunchedEffect(giro) {
        while (true) {
            stato = withContext(Dispatchers.Default) { valuta(context) }
            val adesso = LocalDateTime.now(ZONA)
            delay(ChronoUnit.MILLIS.between(adesso, adesso.truncatedTo(ChronoUnit.MINUTES).plusMinutes(1)) + 50)
        }
    }

    // Un'azione sul Ciclo vero, con lo sfondo vero, fuori dal thread principale
    fun esegui(azione: (Ciclo) -> Unit) {
        occupato = true
        scope.launch {
            withContext(Dispatchers.Default) { azione(ciclo(context, SfondoTelefono(context))) }
            occupato = false
            giro++
        }
    }

    // La posizione del telefono se arriva, se no l'ultima salvata, se no il config; poi il download
    fun caricaMeteo() {
        occupato = true
        esitoMeteo = "Cerco la posizione del telefono…"
        scope.launch {
            val fix = posizioneAttuale(context)
            if (fix != null) PosizioneTelefono.scrivi(context, fix.latitude, fix.longitude, System.currentTimeMillis())
            val nota = when {
                fix != null -> ""
                PosizioneTelefono.leggi(context) != null -> " Posizione del telefono non disponibile: uso l'ultima salvata."
                else -> " Posizione del telefono non disponibile e nessuna salvata: uso le coordinate del config."
            }
            esitoMeteo = "Scarico il meteo…"
            esegui { esitoMeteo = it.caricaMeteo() + nota }
        }
    }
    // Col permesso negato si va avanti lo stesso, con l'ultima posizione salvata
    val chiediPosizione = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { caricaMeteo() }
    // Il ritorno ricalcola la schermata, cosi' il pulsante sparisce se il permesso e' arrivato
    val chiediSempre = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { giro++ }

    val a = (stato as? Stato.Pronta)?.anteprima
    val identita = Identita.leggi(context)

    Column(
        modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text("Chametiger", style = MaterialTheme.typography.headlineSmall)
        // La versione e' la stessa del log ("android-federico 1.3"): dice quale APK e' installato
        Text(
            "Versione ${BuildConfig.VERSION_NAME} · " + identita.ifBlank { "identità non impostata" },
            style = MaterialTheme.typography.bodySmall,
        )
        Batteria(context)

        Sezione("Sfondo adesso") {
            when (val s = stato) {
                Stato.InCorso -> Text("Calcolo in corso…")
                is Stato.Errore -> Text(s.messaggio, color = MaterialTheme.colorScheme.error)
                is Stato.Pronta -> SfondoAdesso(s.anteprima)
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = { esegui { it.giro() } }, enabled = !occupato) { Text("Applica ora") }
                OutlinedButton(onClick = { esegui { it.forza() } }, enabled = !occupato) { Text("Estrazione forzata") }
            }
            Text("Lo sfondo cambia da solo ogni 15 minuti circa.", style = MaterialTheme.typography.bodySmall)
        }

        if (a != null) {
            Sezione("Oggi") { Oggi(a) }
        }

        Sezione("Meteo e posizione") {
            if (a != null) {
                Voce("Meteo", a.meteo)
                Voce(
                    "Posizione per meteo e sole",
                    "%.4f, %.4f (%s)".format(Locale.ROOT, a.lat, a.lon, a.fonteCoordinate) +
                        (notaPosizione(context)?.let { "\n$it" } ?: ""),
                )
            }
            FonteMeteo(context, abilitato = !occupato) { giro++ }
            OutlinedButton(
                onClick = {
                    if (permessoGps(context)) caricaMeteo()
                    else chiediPosizione.launch(PERMESSI_POSIZIONE)
                },
                enabled = !occupato,
            ) { Text("Carica meteo") }
            // Su Android 11 la richiesta porta alle impostazioni dell'app: li' va scelto "Consenti sempre"
            if (permessoPosizione(context) && !permessoSempre(context)) {
                OutlinedButton(
                    onClick = { chiediSempre.launch(Manifest.permission.ACCESS_BACKGROUND_LOCATION) },
                    enabled = !occupato,
                ) { Text("Posizione anche in background") }
            }
            esitoMeteo?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
        }

        Sezione("Drive") {
            Text(statoDrive(context, cartella), style = MaterialTheme.typography.bodyMedium)
            // Dopo aver sostituito su Drive delle immagini con versioni migliori e lo stesso nome
            OutlinedButton(
                onClick = {
                    esitoRicontrollo = "Ricontrollo in corso…"
                    esegui { esitoRicontrollo = it.ricontrolla() }
                },
                enabled = !occupato,
            ) { Text("Ricontrolla le immagini") }
            esitoRicontrollo?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
        }

        // Aperte da sole finche' manca qualcosa da impostare
        Sezione("Impostazioni", apertaAllInizio = identita.isBlank() || ImpostazioniDrive.link(context).isBlank()) {
            Campo("Identità del dispositivo", "android-federico", identita) {
                Identita.scrivi(context, it)
                giro++
            }
            Campo("Cartella Drive (link)", "https://drive.google.com/drive/folders/…", ImpostazioniDrive.link(context)) {
                ImpostazioniDrive.scriviLink(context, it)
                giro++
            }
            Campo(
                "Tetto della cache (MB)", ImpostazioniDrive.TETTO_MB_DEFAULT.toString(),
                ImpostazioniDrive.tettoMb(context).toString(), numerico = true,
            ) {
                it.toIntOrNull()?.let { mb -> ImpostazioniDrive.scriviTettoMb(context, mb) }
                giro++
            }
            Voce(
                "Festivi",
                when (val paese = (stato as? Stato.Pronta)?.anteprima?.paeseFestivi) {
                    null -> "Spenti."
                    else -> "Attivi (${nomePaeseFestivi(paese)})."
                } + when (val n = (stato as? Stato.Pronta)?.anteprima?.festiviPersonali ?: 0) {
                    0 -> ""
                    1 -> " Più 1 giorno personale."
                    else -> " Più $n giorni personali."
                } + " Si impostano dall'editor del PC (Impostazioni): stanno nel config, " +
                    "così valgono uguali su tutti i dispositivi.",
            )
            Anticipo(context, abilitato = !occupato) { esegui { it.giro() } }
            Velo(context, abilitato = !occupato) { esegui { it.giro() } }
        }

        Sezione("Dettagli tecnici", apertaAllInizio = false) {
            a?.let { DettagliTecnici(it) }
            Voce("Cartella", cartella.path, mono = true)
            Voce("Log", "chametiger.log, in questa cartella")
        }
    }
}

/**
 * Un gruppo della schermata col suo titolo. `apertaAllInizio` non nullo: si
 * apre e si chiude toccando il titolo.
 */
@Composable
private fun Sezione(titolo: String, apertaAllInizio: Boolean? = null, contenuto: @Composable ColumnScope.() -> Unit) {
    var aperta by rememberSaveable(titolo) { mutableStateOf(apertaAllInizio ?: true) }
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        HorizontalDivider()
        if (apertaAllInizio == null) {
            Text(titolo, style = MaterialTheme.typography.titleMedium)
        } else {
            Row(
                Modifier.fillMaxWidth().clickable { aperta = !aperta }.padding(vertical = 4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(titolo, style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
                Text(
                    if (aperta) "Nascondi" else "Mostra",
                    style = MaterialTheme.typography.labelLarge,
                    color = MaterialTheme.colorScheme.primary,
                )
            }
        }
        if (aperta) contenuto()
    }
}

/** Un'impostazione con il suo pulsante Salva, attivo solo quando il testo cambia. */
@Composable
private fun Campo(etichetta: String, esempio: String, iniziale: String, numerico: Boolean = false, salva: (String) -> Unit) {
    var salvato by remember { mutableStateOf(iniziale) }
    var bozza by remember { mutableStateOf(iniziale) }
    Row(verticalAlignment = Alignment.CenterVertically) {
        OutlinedTextField(
            value = bozza,
            onValueChange = { bozza = it },
            label = { Text(etichetta) },
            placeholder = { Text(esempio) },
            singleLine = true,
            keyboardOptions = if (numerico) KeyboardOptions(keyboardType = KeyboardType.Number) else KeyboardOptions.Default,
            modifier = Modifier.weight(1f),
        )
        Button(
            onClick = {
                salvato = bozza.trim()
                bozza = salvato
                salva(salvato)
            },
            enabled = bozza.trim() != salvato,
            modifier = Modifier.padding(start = 8.dp),
        ) { Text("Salva") }
    }
}

/**
 * Da dove arrivano le previsioni: come dice il config, o una fonte scelta qui
 * solo per questo telefono. I dati dell'altra fonte non valgono piu': si
 * riscarica al giro dopo, o subito con Carica meteo.
 */
@Composable
private fun FonteMeteo(context: Context, abilitato: Boolean, cambiata: () -> Unit) {
    var scelta by remember { mutableStateOf(ImpostazioniMeteo.fonte(context)) }
    val voci = listOf(null to "Dal config", FONTE_MET_NORWAY to "Met Norway", FONTE_OPEN_METEO to "Open-Meteo")
    Column(Modifier.fillMaxWidth()) {
        Text("Fonte del meteo", style = MaterialTheme.typography.labelLarge)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            for ((fonte, nome) in voci) {
                FilterChip(
                    selected = scelta == fonte,
                    onClick = {
                        scelta = fonte
                        ImpostazioniMeteo.scriviFonte(context, fonte)
                        cambiata()
                    },
                    label = { Text(nome) },
                    enabled = abilitato,
                )
            }
        }
        if (scelta != null) {
            Text(
                "Vale solo per questo telefono: se i PC usano l'altra fonte possono vedere un tempo diverso.",
                style = MaterialTheme.typography.bodySmall,
            )
        }
    }
}

/**
 * Quante ore avanti scaricare le immagini da Drive: le prossime finestre come
 * le calcola l'Anteprima, col meteo previsto, finche' stanno nel tetto.
 * Cambiandola parte subito un giro, che scarica quelle che mancano.
 */
@Composable
private fun Anticipo(context: Context, abilitato: Boolean, cambiata: () -> Unit) {
    var scelta by remember { mutableIntStateOf(ImpostazioniDrive.oreAnticipo(context)) }
    Column(Modifier.fillMaxWidth()) {
        Text("Scarica in anticipo", style = MaterialTheme.typography.labelLarge)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            for (ore in ImpostazioniDrive.ORE_ANTICIPO) {
                FilterChip(
                    selected = scelta == ore,
                    onClick = {
                        scelta = ore
                        ImpostazioniDrive.scriviOreAnticipo(context, ore)
                        cambiata()
                    },
                    label = { Text(if (ore == 0) "Prossima" else "${ore}h") },
                    enabled = abilitato,
                )
            }
        }
        Text(
            if (scelta == 0) {
                "Solo l'immagine della prossima finestra."
            } else {
                "Le immagini delle prossime $scelta ore, finché stanno nel tetto della cache. " +
                    "Il meteo conta per le prime $ORE_PREVISTE ore, dopo si prevede come col sereno."
            },
            style = MaterialTheme.typography.bodySmall,
        )
    }
}

/**
 * Il velo scuro sopra lo sfondo. Si salva quando si lascia lo slider, e
 * `applica` rimette subito lo sfondo col velo nuovo.
 */
@Composable
private fun Velo(context: Context, abilitato: Boolean, applica: () -> Unit) {
    var velo by remember { mutableFloatStateOf(ImpostazioniSfondo.velo(context).toFloat()) }
    Column(Modifier.fillMaxWidth()) {
        Text(
            "Velo scuro sullo sfondo: ${velo.roundToInt()}%" + if (velo.roundToInt() == 0) " (nessuno)" else "",
            style = MaterialTheme.typography.labelLarge,
        )
        Slider(
            value = velo,
            onValueChange = { velo = it },
            valueRange = 0f..ImpostazioniSfondo.VELO_MAX.toFloat(),
            // A passi di 5: 0, 5, ..., 60
            steps = ImpostazioniSfondo.VELO_MAX / 5 - 1,
            enabled = abilitato,
            onValueChangeFinished = {
                ImpostazioniSfondo.scriviVelo(context, velo.roundToInt())
                applica()
            },
        )
    }
}

/** Se Drive e' in uso, e quanto occupa la cache. */
private fun statoDrive(context: Context, cartella: File): String {
    if (BuildConfig.DRIVE_API_KEY.isBlank()) return "Nessuna chiave API in questa build: valgono i file copiati via USB."
    val link = ImpostazioniDrive.link(context)
    if (link.isBlank()) return "Incolla il link della cartella nelle impostazioni per scaricare config e immagini."
    val drive = CartellaDrive.daLink(link) ?: return "Il link nelle impostazioni non è di una cartella Drive."
    val esclusi = setOf(Ciclo.NOME_CONFIG, Ciclo.NOME_LOG, "meteo.json")
    val occupati = cartella.walkTopDown().filter { it.isFile && it.name !in esclusi }.sumOf { it.length() }
    return "Cartella ${drive.id.take(8)}…, cache %.0f MB su un tetto di %d MB."
        .format(Locale.ROOT, occupati / 1048576.0, ImpostazioniDrive.tettoMb(context))
}

private val GIORNO_ORA = DateTimeFormatter.ofPattern("d/M HH:mm")

/** Da quando c'e' la posizione del telefono e come si aggiorna; null se non ce n'e' una salvata. */
private fun notaPosizione(context: Context): String? {
    val p = PosizioneTelefono.leggi(context) ?: return null
    val quando = LocalDateTime.ofInstant(Instant.ofEpochMilli(p.quando), ZONA).format(GIORNO_ORA)
    val come = if (permessoSempre(context)) "si aggiorna da sola prima di ogni download del meteo"
    else "si aggiorna solo con Carica meteo"
    return "Letta dal telefono il $quando, $come."
}

private fun valuta(context: Context): Stato {
    val identita = Identita.leggi(context)
    return when (val v = ciclo(context, SfondoTelefono(context)).valuta()) {
        is Valutazione.Errore -> Stato.Errore(v.messaggio)
        is Valutazione.Pronta -> try {
            Stato.Pronta(anteprima(v, identita))
        } catch (e: Exception) {
            Stato.Errore("Errore nel motore: $e")
        }
    }
}

/** Se il sistema puo' sopprimere i risvegli, e il modo per evitarlo. */
@Composable
private fun Batteria(context: Context) {
    val power = context.getSystemService(PowerManager::class.java)
    if (power.isIgnoringBatteryOptimizations(context.packageName)) return
    Text(
        "Ottimizzazione della batteria attiva: il sistema può saltare i risvegli e lo sfondo restare indietro.",
        color = MaterialTheme.colorScheme.error,
        style = MaterialTheme.typography.bodySmall,
    )
    OutlinedButton(onClick = {
        context.startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
    }) { Text("Apri le impostazioni della batteria") }
}

private val DATA_ORA = DateTimeFormatter.ofPattern("EEEE d/M/yyyy HH:mm", Locale.ITALIAN)

@Composable
private fun SfondoAdesso(a: Anteprima) {
    if (a.avvisoConfig != null) Voce("Config", "non si legge, uso l'ultimo letto: ${a.avvisoConfig}", errore = true)
    val s = a.scelta
    if (s == null) {
        Text("${a.niente ?: "Nessuna immagine"}: lo sfondo resta quello che c'è.")
        return
    }
    Voce("Immagine", s.immagine)
    when (s.motivo) {
        Motivo.CANONICA -> {}
        Motivo.RIPIEGO -> Voce("Ripiego", "manca ${s.canonica}: questa vale solo adesso", errore = true)
        Motivo.FORZATA -> Voce("Estrazione forzata", "fino a fine finestra, al posto di ${s.canonica}")
    }
    Voce("Regola", "${s.origine}\n${s.fascia}")
    if (s.tag.isNotEmpty()) Voce("Tag", s.tag)
    Voce("Pool", "${s.pool} immagini, finestra dalle ${s.inizio}")
}

@Composable
private fun Oggi(a: Anteprima) {
    Voce("Adesso", "${a.adesso.format(DATA_ORA)} (${ZONA.id})")
    if (ZoneId.systemDefault() != ZONA) {
        Voce("Fuso del telefono", "${ZoneId.systemDefault().id}: ignorato, vale ${ZONA.id} come sui PC")
    }
    Voce("Pila del giorno", a.pila)
    Voce("Festivi", a.festivi)
    Voce("Sole", a.orariSolari.joinToString("  ") { (nome, ora) -> "$nome $ora" })
}

@Composable
private fun DettagliTecnici(a: Anteprima) {
    Voce("Config", a.impronta, mono = true)
    a.scelta?.let {
        Voce("Finestra", "ordinale ${it.ordinale}")
        Voce("Firma", it.firma, mono = true)
    }
}

@Composable
private fun Voce(etichetta: String, valore: String, errore: Boolean = false, mono: Boolean = false) {
    Column(Modifier.fillMaxWidth()) {
        Text(etichetta, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary)
        Text(
            valore,
            style = MaterialTheme.typography.bodyMedium,
            color = if (errore) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurface,
            fontFamily = if (mono) FontFamily.Monospace else null,
        )
    }
}
