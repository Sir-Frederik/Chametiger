# 🦎 Chametiger

**v4.16.1** — 30 dicembre 2026

> **Nuvoloso dall'80% (4.16.1, app 1.12):** il cielo conta come nuvoloso da quando le nubi basse e medie coprono l'80%, e non più il 90%, con tutte e due le fonti. Con Met Norway serve sempre anche il simbolo `cloudy`. Si cambia con `soglia_nuvole` nella sezione `meteo` del config. Aggiorna insieme i PC e il telefono: con soglie diverse, nelle ore fra l'80 e il 90% sceglierebbero immagini diverse.

> **Fasce del periodo in schede (4.16.0, solo editor):** le fasce orarie di un evento o di una stagione non si aprono più in una seconda finestra. **Modifica** mostra una finestra sola con le schede **Generale**, **Fasce feriali**, **Fasce festive** e **Override giorno**, col numero di fasce accanto al nome; il pulsante **Fasce** apre la stessa finestra già sulle fasce. Anche a un periodo nuovo si possono dare subito le fasce. **OK** tiene tutto, **Annulla** scarta tutto.

> **Giorni festivi personali (4.15.0, app 1.11):** in **Impostazioni → Generale → Giorni festivi personali...** si segnano a mano i giorni da trattare come festivi (ferie, compleanni), con un commento facoltativo. Valgono ogni anno, anche con le feste nazionali spente. **Le feste nazionali ora valgono anche dentro un evento:** il 25 dicembre usa le fasce Festivi di Natale, e non più quelle feriali con le immagini di lavoro. Aggiorna insieme i PC e il telefono: una versione vecchia in quei giorni mostrerebbe immagini diverse. Vedi [Festivi](#festivi).

> **Il PC cambia all'inizio esatto della finestra (4.14.0, solo PC):** dopo ogni controllo il tray calcola quando comincia la prossima finestra (anche di un'altra fascia, o di un'ora con un altro meteo) e quando tocca il prossimo download del meteo, e si risveglia proprio a quell'ora, un secondo dopo. Prima se ne accorgeva fino a `check_interval_minutes` dopo, e un cambio alle 21:04 poteva arrivare alle 21:10. L'intervallo resta come rete di sicurezza. Il telefono non cambia. Riavvia il tray dopo l'aggiornamento.

> **Eventi prima del meteo (4.13.2, app 1.10):** con nuvole o pioggia, nelle fasce di un evento entrano solo le immagini coi suoi tag. Escono prima quelle col tempo che fa (a Natale le `natale` con `pioggia`, o con `nuvole` nelle prime ore nuvolose), e quando sono uscite tutte oggi le altre dell'evento: un evento dura pochi giorni, e così le sue immagini si vedono anche col brutto tempo che dura. Vale per tutti gli eventi, Halloween compreso. Aggiorna insieme i PC e il telefono. Vedi [Meteo](#meteo).

> **Meteo scaricato prima dell'ora (4.12.2, app 1.7):** le previsioni si scaricano 5 minuti prima dell'ora (con 3 ore alle 11:55, 14:55...) e non 5 minuti dopo, così all'inizio dell'ora nuova lo sfondo usa già la previsione nuova e non cambia due volte. Aggiorna insieme i PC e il telefono, che devono scaricare agli stessi orari. Vedi [Meteo](#meteo).

> **Impostazioni riorganizzate (4.12.0):** la tab Impostazioni dell'editor è divisa in sezioni, scelte dalla colonna a sinistra, e non ha più un _Applica_ per ogni campo: tutto si salva con **Salva configurazione**. Le voci del menu del tray sono anche nell'editor (**Sfondo attuale** e **Tray e avvio**), e **Controlla se è cambiata su Drive** si accorge quando su Drive c'è una versione nuova dell'immagine dello sfondo, con lo stesso nome. Vedi [Impostazioni dell'editor](#impostazioni-delleditor). Riavvia il tray dopo l'aggiornamento.

> **Festivi (4.11.0, app 1.6):** accendili dalle Impostazioni solo dopo aver aggiornato tutti i PC e il telefono: una versione vecchia non li conosce, e nelle feste mostrerebbe immagini diverse.

> **⚠️ La 4.10.0 non è compatibile con le versioni precedenti: aggiorna tutti i PC e il telefono (app 1.1) insieme e riavvia ogni tray.**
>
> - **Un'immagine non torna prima di 5 giorni.** Le immagini sono divise in 5 gruppi e ogni giorno escono quelle di un gruppo, in qualunque fascia. Prima le fasce della sera, che pescano quasi dalle stesse immagini, si ripetevano l'una con l'altra da un giorno al successivo. Vedi [I gruppi](#i-gruppi-unimmagine-non-torna-prima-di-5-giorni).
> - **Le finestre si contano allo stesso modo ovunque**, alle coordinate comuni del config: un dispositivo in un altro posto mostra le stesse immagini, e cambiano solo gli orari. Vedi [Le fasce solari e il mazzo](#le-fasce-solari-e-il-mazzo).
> - Tutti i mazzi si sono spostati, una volta sola.
>
> Dalla 4.9.0: il [calendario delle posizioni](#calendario-delle-posizioni), una posizione per giorno della settimana (solo PC).
>
> **Dalla 4.8.0:**
>
> - **Il mazzo è della fascia oraria, non della regola.** Le regole con lo stesso orario (l'override del lunedì, quello del mercoledì, le feriali) pescano dallo stesso mazzo invece di averne uno a testa, e non si ripetono più l'una con l'altra. Vedi [Come viene scelta l'immagine](#come-viene-scelta-limmagine).
> - **Le immagini nuove non rimescolano più il mazzo.** La GUI segna in `config.json` il giorno in cui un'immagine riceve il primo tag (`"ingressi"`), e da quel giorno l'immagine si accoda al giro in corso.
> - Tutti i mazzi si sono spostati, una volta sola.
>
> Il codice si carica all'avvio, quindi dopo l'aggiornamento **ogni tray va chiuso e riaperto**. Un dispositivo che gira ancora col codice vecchio mostra immagini diverse dagli altri **senza segnalare niente**. Per controllare, guarda la versione nel menu del tray di ogni PC.
>
> Dalla 4.7.0: il mazzo si ordina con `sha256` invece di `random.shuffle`, e `config.json` si legge dalla cartella delle immagini su Drive (vedi [Dove sta `config.json`](#dove-sta-configjson)).

Wallpaper scheduler per Windows — cambia lo sfondo in base all'**ora del giorno**, al **giorno della settimana**, alla **stagione**, agli **eventi** dell'anno e agli **orari reali di alba e tramonto**.

Ogni fascia oraria pesca fra le immagini che hanno certi **tag**, e le fa scorrere tutte prima di ripeterle.

---

## Struttura del progetto

```
├── app.py          ← Applicazione principale (tray + scheduler)
├── gui.py          ← Editor grafico della configurazione
├── sun.py          ← Orari solari: alba, tramonto, crepuscolo, mezzogiorno solare
├── verifica_immagini.py ← Simula un anno e trova le immagini che non escono mai
├── versione.py     ← Numero di versione, mostrato nel tray e nell'editor
├── date_mobili.py  ← Date di stagioni ed eventi, comprese quelle relative a Pasqua
├── meteo.py        ← Meteo delle prossime 10 ore (Met Norway + METAR) per le immagini di pioggia
├── posizione_config.py ← Trova e legge config.json nella cartella delle immagini
├── cartella_config.json ← Dove sta quella cartella su ogni PC
├── sfondo_attuale.py ← Impronta dello sfondo applicato, per accorgersi delle versioni nuove su Drive
├── config.json     ← Solo backup: la copia buona sta su Drive (vedi sotto)
├── log.json        ← Storico delle estrazioni casuali (generato)
├── chametiger.log  ← Log testuale (generato)
├── meteo.json      ← Previsioni scaricate (generato)
├── sfondo_attuale.json ← md5 e risoluzione dello sfondo applicato (generato)
├── requirements.txt
└── README.md
```

I file generati si creano da soli al primo avvio: non vanno preparati né versionati.

---

## Installazione

### 1. Requisiti

- Python 3.11 o superiore
- Windows 10/11

### 2. Dipendenze

```bash
py -m pip install -r requirements.txt
```

---

## Avvio

### Avviare l'applicazione

```bash
python app.py
```

L'app si avvia in **system tray** (icona in basso a destra nella taskbar).
Al primo avvio aggiunge automaticamente se stessa all'avvio di Windows (registro HKCU).

### Aprire l'editor

```bash
python gui.py
```

Oppure: click destro sull'icona tray → **Apri editor config**

---

## Configurazione

### Struttura `config.json`

```json
{
  "check_interval_minutes": 5,

  "latitude": 40.8518,
  "longitude": 14.2681,
  "festivi": {
    "attivo": true,
    "paese": "IT",
    "personali": [{ "data": "12-24", "nota": "vigilia di Natale" }]
  },

  "base_path": "G:/Temi",
  "path_map": {
    "NomePC": "C:/Users/Tizio/Pictures/Temi"
  },

  "tags": ["mattino", "lavoro", "notte", "..."],
  "image_library": { "cartella/foto.jpg": ["mattino", "lavoro"] },
  "ingressi": { "cartella/foto.jpg": "2026-11-05" },
  "random_rules": {
    "weekday":   [ ... ],
    "weekend":   [ ... ],
    "overrides": { "monday": [ ... ] }
  },
  "seasons": [
    { "name": "Autunno", "from": "09-15", "to": "11-30", "tags": ["autunno"] }
  ],
  "events": [
    { "name": "Halloween", "from": "10-20", "to": "11-01", "tags": ["horror"],
      "random_rules": { "weekday": [ ... ] } }
  ]
}
```

| Chiave                   | A cosa serve                                                                                                                                 |
| ------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------- |
| `check_interval_minutes` | Ogni quanto lo scheduler ricontrolla comunque. Lo sfondo cambia all'inizio esatto di ogni finestra: l'intervallo serve per il config cambiato su Drive, un download del meteo fallito, il PC uscito dalla sospensione |
| `festivi`                | Le feste nazionali e i giorni in `personali` contano come domenica (vedi [Festivi](#festivi)). Senza la chiave sono spente                                             |
| `history_days`           | Per quanti giorni conservare le righe di `log.json` (default 7). Non è nell'editor: **non** influenza quale immagine esce                    |
| `latitude` / `longitude` | Posizione, per alba, tramonto e meteo. Default: Napoli                                                                                       |
| `position_map`           | Posizione per singolo PC (hostname), sopra `latitude`/`longitude`                                                                            |
| `position_schedule`      | Calendario settimanale delle posizioni per singolo PC, sopra `position_map` (vedi [Calendario delle posizioni](#calendario-delle-posizioni)) |
| `base_path` / `path_map` | Cartella base delle immagini, con override per singolo PC (hostname)                                                                         |
| `seasons` / `events`     | Stagioni ed eventi, che filtrano i tag (vedi sotto)                                                                                          |
| `theme`                  | Tema dell'editor: `dark`, `light` o `system`. Con `system` (**Tema del dispositivo**) ogni PC segue il tema di Windows e cambia da solo mentre l'editor è aperto |
| `meteo`                  | `{"attivo": true, "aggiorna_ore": 5, "minimo": 2, "fonte": "met_norway"}`: previsioni sì/no, ogni quante ore riscaricarle (1–10, a orari fissi dalla mezzanotte), soglia minima del pool, fonte (`met_norway` / `open_meteo`)            |

### Dove sta `config.json`

**La copia che conta è quella su Drive**, nella cartella delle immagini. È un solo file per tutti i PC e per il telefono. Se ogni dispositivo avesse la sua copia, prima o poi le copie divergerebbero, e con loro le immagini mostrate.

**Il `config.json` del repository è solo un backup**, un'istantanea fatta ogni tanto. Può essere indietro rispetto a quello su Drive, e né il tray né l'editor lo leggono. Le modifiche vanno fatte sempre su quello di Drive, con l'editor o a mano.

Il config non può dire dove si trova lui stesso, quindi la cartella di ogni PC è scritta in `cartella_config.json`, accanto ad `app.py`. Ha la stessa forma di `base_path` / `path_map`:

```json
{
  "cartella": "G:/Altri computer/Asus/Temi/Looney tunes",
  "per_pc": { "FedericoAsus": "C:/Users/Asus/Pictures/Temi/Looney tunes" }
}
```

Il tray e l'editor leggono e salvano lo stesso file. Siccome sta su un disco di rete, la lettura può fallire:

| Caso                                                                                                                                     | Tray                                                                                                                           | Editor                                                                                |
| ---------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------- |
| All'avvio la cartella non c'è ancora, per esempio perché Drive non l'ha montata                                                          | Parte senza configurazione e riprova ogni 30 secondi                                                                           | Mostra l'errore e si chiude                                                           |
| A tray avviato il file sparisce, è troncato, non è JSON (Drive lo sta scrivendo, un conflitto) o non ha `image_library` / `random_rules` | Continua con **l'ultima configurazione letta con successo** e scrive un avviso nel log, una volta sola finché il problema dura | Mostra l'errore e si chiude, così non lo apre vuoto e non lo salva sopra quello buono |

Il tray non lavora mai con una configurazione vuota o a metà: senza regole resterebbe senza sfondo. Quando il file torna leggibile lo scrive nel log.

Senza `cartella_config.json` si usa il `config.json` accanto ad `app.py`, come prima della 4.7.0.

### Percorsi multi-PC

`base_path` è la cartella di riferimento; `path_map` la sostituisce sui PC elencati, usando il **nome del computer** come chiave. Nella libreria le immagini si indicano con percorsi **relativi** a quella cartella, così la stessa `config.json` funziona ovunque.

### Posizione multi-PC

Allo stesso modo `latitude` e `longitude` valgono per tutti, e `position_map` le sostituisce sui PC elencati:

```json
"latitude": 40.8518,
"longitude": 14.2681,
"position_map": {
  "FedericoAsus": { "latitude": 45.4642, "longitude": 9.19 }
}
```

Da lì passano orari solari e meteo. Nell'editor, **Impostazioni → Posizione** mostra le coordinate del PC su cui gira; con _Vale solo per questo PC_ le salva in `position_map`, senza la casella cambia quelle comuni.

> Due dispositivi in posti diversi mostrano **le stesse immagini**, in orari diversi: ognuno ha le fasce solari del suo posto, ma le finestre si contano per tutti alle coordinate comuni (vedi [Le fasce solari e il mazzo](#le-fasce-solari-e-il-mazzo)). Possono differire quando il meteo è diverso, e in qualche finestra a cavallo fra due fasce se la distanza è grande.
>
> `latitude` e `longitude` comuni sono quindi anche il **riferimento del conteggio**: cambiarle sposta i mazzi di tutti i dispositivi, una volta. Per spostare un solo PC usa `position_map` o il calendario.

### Calendario delle posizioni

Un PC che cambia posto durante la settimana (ufficio, casa, trasferta) può avere una posizione **per giorno della settimana**. Vale **solo per i PC**: il telefono non legge questa chiave e continua a usare la sua posizione.

```json
"position_schedule": {
  "Federico": {
    "enabled": true,
    "days": {
      "monday":   { "latitude": 40.8564, "longitude": 14.2834, "name": "Napoli" },
      "tuesday":  { "latitude": 40.8196, "longitude": 14.347,  "name": "Portici" },
      "thursday": { "latitude": 45.4642, "longitude": 9.19,    "name": "Milano" }
    }
  }
}
```

- La chiave è il **nome del computer**, come in `position_map`. `name` serve solo al log.
- Per i giorni elencati vale il calendario. Per gli altri, e con `"enabled": false`, vale la posizione normale (`position_map`, altrimenti `latitude`/`longitude`).
- La posizione del giorno decide **gli orari** delle fasce solari e il meteo. Non decide le immagini: quelle sono le stesse in ogni posto.
- Il cambio avviene **a mezzanotte**.

Nell'editor: **Impostazioni → Calendario delle posizioni (solo PC)**. Per ogni giorno si sceglie una città o si scrivono le coordinate, poi **Salva configurazione**. La casella _Usa il calendario su questo PC_ lo accende e lo spegne senza perdere i giorni. Il tray scrive nel log la posizione in uso quando cambia:

```
[INFO] Posizione 40.8196,14.3470 (calendario, martedi' Portici).
```

> Il telefono non legge il calendario e usa la sua posizione. Mostra comunque le stesse immagini del PC; per avere anche gli stessi orari, e lo stesso meteo, nel calendario usa per ogni luogo le coordinate che ha il config: il telefono si aggancia alle posizioni di `latitude`/`longitude` e `position_map` entro 1 km.

---

## Regole e tag

Invece di scegliere l'immagine, descrivi che tipo di immagine vuoi. Serve una **libreria taggata**:

```json
"image_library": {
  "looney/speedy_deserto.png": ["pomeriggio", "svago"],
  "paesaggi/alba_mare.jpg":    ["mattino", "alba"]
}
```

e delle **regole**:

```json
{
  "from": "09:00",
  "to": "13:00",
  "include": ["lavoro", "mattino"],
  "exclude": ["smart"],
  "match": "all",
  "rotate_minutes": 60
}
```

| Campo            | Significato                                                                                                             |
| ---------------- | ----------------------------------------------------------------------------------------------------------------------- |
| `include`        | Tag che l'immagine deve avere                                                                                           |
| `exclude`        | Tag che l'immagine non deve avere (i momenti della giornata [per insieme](#momenti-della-giornata-esclusi-per-insieme)) |
| `match`          | `"all"` = tutti gli include, `"any"` = ne basta uno                                                                     |
| `rotate_minutes` | Ogni quanto cambiare immagine dentro la fascia (circa: la fascia si divide in parti uguali, senza spezzoni corti)       |
| `prefer`         | Tag preferiti: restringe il pool a quelli, se ne resta abbastanza                                                       |
| `prefer_min`     | Quante immagini devono restare perché `prefer` si applichi (default 1)                                                  |

Se nessuna regola copre l'orario, lo sfondo resta quello che c'è.

> I tag **stagionali** (`inverno`, `estate`, `natale`…) non vanno messi nell'`exclude` delle regole: è il lavoro di [stagioni ed eventi](#stagioni-ed-eventi). Ripetuti in ogni regola diventano decine di righe da tenere allineate a mano, e una stagione dimenticata si nota solo sei mesi dopo.

### Momenti della giornata: esclusi per insieme

I momenti sono `alba`, `mattino`, `giorno`, `pranzo`, `pomeriggio`, `tramonto`, `crepuscolo`, `sera`, `notte` (`TAG_ORARI` in `app.py`). Nell'`exclude` non sono un divieto per tag ma **per insieme**, come le stagioni: un'immagine cade solo se **tutti** i suoi momenti sono esclusi. Gli altri tag esclusi (`smart`, `svago`…) restano un divieto secco.

```
exclude: alba, mattino
  lavoro + alba                ->  fuori: il suo unico momento è escluso
  lavoro + alba + tramonto     ->  dentro: tramonto non è escluso
  mattino + pomeriggio         ->  dentro: pomeriggio non è escluso
  alba + svago                 ->  fuori se svago è escluso, qualunque momento abbia
```

Le fasce si escludono a vicenda i momenti, e col divieto secco un'immagine `mattino + pomeriggio` non usciva né di mattina né di pomeriggio: ogni immagine doveva avere un momento solo.

> Di conseguenza, **un momento che la fascia non esclude la apre** a tutte le immagini che lo portano. In una fascia `"match": "any"` con un'attività nell'include (`lavoro`, `svago`) conviene escludere _tutti_ i momenti che non c'entrano: se la sera esclude `pomeriggio` e `tramonto` ma non `pranzo`, un'immagine `svago + pranzo + tramonto` esce alle 21.

### Come viene scelta l'immagine

Non è un sorteggio. Ogni **fascia oraria** ha un **mazzo**, mescolato in modo deterministico; ogni finestra di rotazione pesca la carta successiva. Così tutta la raccolta scorre prima che qualcosa si ripeta, senza bisogno di tenere conteggi.

**Il mazzo è della fascia, non della regola.** Due regole sono la stessa fascia se hanno gli stessi `from`, `to` e `rotate_minutes` (gli spazi non contano: `sunset - 58m` e `sunset -58m` sono uguali). Il mazzo contiene tutte le immagini che una qualunque di quelle regole ammette, in qualunque giorno della settimana: l'override del lunedì `13:00 → 14:00`, quello del mercoledì e le feriali `13:00 → 14:00 -smart` pescano dallo stesso mazzo. Prima ognuna aveva il suo, e tre mazzi con quasi le stesse immagini davano la stessa carta lunedì, mercoledì e giovedì. Se la carta di turno non va bene alla regola del giorno (un'immagine `smart` di martedì), si prende quella a metà mazzo: la successiva sarebbe la carta di domani, che uscirebbe due volte di fila.

Fasce con orari diversi hanno mazzi diversi, anche se pescano le stesse immagini: il pranzo del weekend `13:00 → noon+2h` e quello feriale `13:00 → 14:00` non si conoscono. A tenerle lontane pensano [i gruppi](#i-gruppi-unimmagine-non-torna-prima-di-5-giorni).

**Ogni giro è diviso in due metà fisse**, mescolate ciascuna per conto suo: una carta torna dopo almeno mezzo giro, anche a cavallo fra un giro e il successivo. Mescolando tutto insieme, la carta uscita per ultima poteva essere la prima del giro dopo.

**Le immagini nuove si accodano.** Quando un'immagine riceve il suo primo tag, la GUI scrive il giorno in `config.json`:

```json
"ingressi": { "cartella/nuova.jpg": "2026-11-05" }
```

Da quel giorno l'immagine entra in fondo al giro in corso, e le altre carte non si spostano. Senza la data, passare da 13 a 14 immagini rimescolava tutto il mazzo: la posizione si ricava dividendo per il numero di carte. Le immagini senza data contano come presenti da sempre. Togliere un'immagine o cambiare i tag di una vecchia rimescola ancora il mazzo delle sue fasce, una volta. Lo fa anche il cambio di stagione, o un evento, quando cambia le immagini ammesse in una fascia.

Dentro la stessa giornata non ci sono ripetizioni: se la carta che toccherebbe è già uscita oggi, si prende la prima non ancora vista, sempre partendo da metà mazzo. Vale anche fra regole diverse — un'immagine vista stamattina non torna nel pomeriggio.

Col meteo attivo, "già uscita" si conta su una giornata che ha da mezzanotte il tempo di quest'ora (tutta asciutta per una finestra asciutta, tutta di pioggia per una di pioggia), non sul tempo che ha fatto davvero nelle ore passate: quello ogni dispositivo lo ricorda a modo suo, e un PC acceso a mezzogiorno sceglieva un'immagine diversa dal telefono acceso dall'alba. In più una finestra salta anche le immagini uscite davvero oggi col meteo che il dispositivo conosce, così dopo un cambio di tempo non tornano quelle di prima. Due dispositivi con lo stesso meteo danno sempre la stessa immagine; con un passato diverso possono divergere solo quando la carta di turno era già uscita su uno dei due.

Il calcolo è **deterministico e senza stato**: dipende solo dalla regola, dalla libreria e dalla data. Due PC con la stessa configurazione ottengono la stessa sequenza senza parlarsi, ed è questo che fa funzionare la sincronizzazione multi-PC.

#### I gruppi: un'immagine non torna prima di 5 giorni

Le immagini sono divise in **5 gruppi** fissi (dal nome del file, con `sha256`), e i giorni girano sui gruppi a turno: in un giorno escono le immagini del suo gruppo, **in qualunque fascia**. Un'immagine uscita oggi torna quindi fra 5 giorni, o 10, o 15.

Perché 5 e non 4: con 4 il martedì cadeva nello stesso gruppo del venerdì prima (distano 4 giorni), e nelle fasce "lavoro" ne ripeteva circa il 40% delle immagini. Con 5 i giorni d'ufficio (martedì, giovedì, venerdì) cadono sempre in gruppi diversi. Con 1 gruppo solo (nessuna rotazione) un'immagine tornava il giorno dopo nel 10% dei casi.

Serve perché i mazzi delle fasce non si conoscono. Le fasce della sera (`16:00 → 18:00`, crepuscolo `→ 20:00`, `20:00 → 23:00`, quelle del weekend) pescano quasi dalle stesse immagini, e la carta uscita ieri alle 19 in una fascia poteva essere quella di turno oggi alle 20 in un'altra: di sera una finestra su quattro mostrava un'immagine vista nei tre giorni prima.

Ogni fascia ha un mazzo per gruppo, con le sole carte di quel gruppo e un suo conteggio delle finestre (quelle dei giorni del gruppo). Per il resto vale tutto come sopra: le due metà, gli ingressi, la carta a metà mazzo quando quella di turno non va bene.

Resta **senza stato**: non serve sapere cosa è uscito ieri, lo dicono il giorno e il nome dell'immagine. Per questo vale uguale su ogni dispositivo.

**Quando il gruppo non basta.** Se la finestra non ha (più) immagini del gruppo di oggi, pesca dal mazzo intero della fascia, cominciando dai gruppi più lontani: con 5 gruppi, quelli di due e tre giorni prima o dopo. Succede coi pool piccoli (la fascia `16:00 → 18:00` ha una decina di immagini, 2 per gruppo) e nelle fasce degli eventi: a Natale la sera ha una dozzina di immagini per sei finestre, e lì le ripetizioni restano. Per quelle fasce l'unico rimedio è avere più immagini.

`log.json` **non** partecipa alla scelta: serve a ricordare quale immagine è stata assegnata alla finestra corrente, così lo sfondo resta fermo fra un controllo e l'altro dello scheduler, e a far durare un'estrazione forzata fino alla fine della sua finestra.

### Priorità (dalla più alta)

1. **eventi del giorno**, dal più interno → override del giorno, poi feriali/festivi, poi feriali se i festivi non coprono
2. **stagione** (o le due stagioni di una transizione) → idem
3. **regole di base** → idem, filtrate dalla stagione

A ogni livello, se la regola vincente non ha immagini valide si prova la successiva invece di lasciare lo sfondo fermo.

---

## Fasce ancorate al sole

Nei campi `from` e `to` puoi scrivere un'**ancora solare** invece di un orario:

```json
{ "from": "sunset-40m", "to": "dusk+30m", "include": ["tramonto"], "match": "all" }
```

| Ancora    | Momento                                                 |
| --------- | ------------------------------------------------------- |
| `dawn`    | Crepuscolo del mattino (sole 6° sotto l'orizzonte)      |
| `sunrise` | Alba                                                    |
| `noon`    | Mezzogiorno **solare vero**, non le 12:00 dell'orologio |
| `sunset`  | Tramonto                                                |
| `dusk`    | Crepuscolo della sera                                   |

Lo scostamento si scrive in minuti (`sunset-40m`, oppure `sunset-40`) o in ore (`dusk+1h`).

### Perché

A Napoli il tramonto va dalle **16:34** di inizio dicembre alle **20:38** di fine giugno: **4 ore e 4 minuti** di escursione. Una regola `"from": "19:00", "to": "20:00"` con tag `tramonto` è corretta per circa due settimane l'anno; a dicembre alle 19:00 è notte da due ore.

Vale anche per l'alba, che a Napoli si sposta di **1 ora e 57 minuti** (dalle 05:30 alle 07:27), e per `noon`, che è il mezzogiorno **solare vero**: oscilla fra le **11:46** e le **13:09** fra ora solare e ora legale, e non coincide quasi mai con le 12:00 dell'orologio.

### Ora legale

Gestita automaticamente e **senza dipendenze**. L'orario dell'evento si calcola in UTC (algoritmo NOAA, in `sun.py`) e si converte con `datetime.fromtimestamp()`, che applica le regole del fuso del sistema operativo. Non servono `tzdata`, `zoneinfo` né `astral`. Passando all'ora legale il tramonto salta di un'ora come deve:

```
2026-03-28   tramonto 18:23
2026-03-29   tramonto 19:24     ← ora legale
```

### Mescolare orologio e sole

Va benissimo: le fasce legate al **tuo orario** (lavoro, pranzo) restano a orologio, quelle **astronomiche** vanno al sole. Un solo accorgimento: **le fasce solari vanno prima nella lista**, perché vince la prima che copre l'ora. Così il riempitivo `18:00-21:00` cede il passo quando il tramonto entra nel suo intervallo, senza doverlo spostare per stagione.

> ⚠️ Evita gli estremi misti tipo `"from": "18:00", "to": "sunset-40m"`: d'inverno `sunset-40m` cade _prima_ delle 18:00, la fascia si inverte e si mangia tutta la notte. Meglio due estremi solari, o due d'orologio, oppure `min`/`max` (sotto).

### Il primo o l'ultimo di più orari: `min` e `max`

Quando una fascia deve seguire il sole **ma non oltre** (o **non prima di**) un orario fisso:

```json
{ "from": "sunset-58m", "to": "min(sunset+2m, 18:00)", "include": ["tramonto", "lavoro"], "match": "any" }
```

| Scrittura               | Vale                                                        |
| ----------------------- | ----------------------------------------------------------- |
| `min(sunset+2m, 18:00)` | il **primo** dei due: al tramonto, ma non dopo le 18        |
| `max(dusk+2m, 16:00)`   | l'**ultimo** dei due: dal crepuscolo, ma non prima delle 16 |

Dentro le parentesi vanno orari d'orologio o ancore solari, due o più, separati da virgola. Si usano in `from`, in `to` o in entrambi.

**Una fascia con `min`/`max` non scavalca mai la mezzanotte.** Se in un giorno finisce prima di cominciare, o coincide, **quel giorno la fascia non c'è** e si passa alla regola successiva. È proprio ciò che serve: la fascia sopra, "tramonto in orario di lavoro", a gennaio va dalle 16:07 alle 17:07; a marzo si ferma alle 18:00; a giugno diventerebbe 19:38 → 18:00, e sparisce. Senza `min`/`max`, quella stessa inversione verrebbe letta come una fascia a cavallo della mezzanotte e coprirebbe quasi tutto il giorno. Le fasce senza `min`/`max` restano come sempre: `23:00 → dawn-20m` scavalca la mezzanotte.

Nei giorni in cui manca, la fascia non conta nel mazzo: le sue immagini riprendono da dove erano. Nell'editor, l'anteprima dell'orario e la lista delle regole segnalano _"oggi non c'è"_.

Lo schema tipico è una coppia di regole, la limitata **prima** della normale:

```
sunset-58m → min(sunset+2m, 18:00)   tramonto o lavoro, niente svago   ← finché si lavora
sunset-58m → sunset+2m               tramonto                         ← il resto, e d'estate tutto
```

### Le fasce solari e il mazzo

Con le fasce ancorate al sole la durata cambia ogni giorno: la fascia `notte` ha **6 finestre a giugno e 8 a dicembre**. La posizione nel mazzo si ricava quindi da una **somma cumulativa** delle finestre effettive dall'origine, non da `giorni × finestre_al_giorno` — che al primo giorno in cui il conteggio cambia farebbe saltare il mazzo di centinaia di posizioni, bruciando immagini mai viste.

**Le finestre si contano alle coordinate comuni** (`latitude`/`longitude`), non a quelle del dispositivo. Il numero della finestra decide la carta, e contato sul posto cambiava da un luogo all'altro: fra Napoli e Portici, a 6 km, la fascia della sera era 22 finestre avanti, e un PC che cambia sede o il telefono in giro saltavano avanti e indietro nel mazzo rivedendo le stesse carte. Ora ogni dispositivo ha ogni giorno lo stesso numero di finestre, con gli stessi numeri: la fascia, coi suoi orari locali, viene divisa in tante parti quante ne ha quel giorno alle coordinate comuni.

Il calcolo resta **deterministico e senza stato**: due PC con la stessa libreria ottengono la stessa sequenza senza parlarsi, che è la proprietà su cui si regge la sincronizzazione multi-PC.

---

## Stagioni ed eventi

Due livelli di periodi, entrambi intervalli di date che si ripetono ogni anno:

- le **stagioni** coprono l'anno intero; dove due si sovrappongono c'è una **transizione** e valgono entrambe;
- gli **eventi** sono facoltativi e si appoggiano sopra la stagione. Si possono **annidare**: Capodanno dentro Natale dentro l'Inverno.

```json
"seasons": [
  { "name": "Inverno",   "from": "11-16", "to": "04-05", "tags": ["inverno"] },
  { "name": "Primavera", "from": "03-06", "to": "07-06", "tags": ["primavera"] }
],
"events": [
  { "name": "Natale", "from": "12-01", "to": "01-06", "tags": ["natale"],
    "random_rules": {
      "weekday": [
        { "from": "dusk", "to": "02:00", "include": ["natale"],
          "match": "all", "rotate_minutes": 60 }
      ]
    } },
  { "name": "Capodanno", "from": "01-01", "to": "01-01", "tags": ["capodanno"],
    "random_rules": { "weekday": [ ... ] } }
]
```

| Campo          | Effetto                                                                                                                                                 |
| -------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `from` / `to`  | `MM-GG`, **senza anno**: il periodo si ripete ogni anno. Se la fine precede l'inizio scavalca il capodanno. Per le feste mobili: `pasqua-5`, `pasqua+2` |
| `tags`         | I tag del periodo: valgono solo nei suoi giorni                                                                                                         |
| `veto`         | Tag vietati senza appello nei giorni del periodo: basta averne uno e l'immagine è fuori                                                                 |
| `random_rules` | Fasce proprie, con la stessa forma di `random_rules`. Si editano nelle schede delle fasce del periodo                                                   |
| `prefer`       | Tag preferiti: il pool si restringe a quelli solo se ne resta abbastanza                                                                                |
| `prefer_min`   | Soglia di `prefer`. Senza, con pochi tag preferiti la fascia resta fissa                                                                                |
| `require`      | Tag obbligatori, si sommano all'`include` (in AND). Raro                                                                                                |

### Feste mobili

Pasqua cade fra il 22 marzo e il 25 aprile, quindi una data fissa sarebbe giusta un anno su tanti. Nei campi `from` e `to` si può scrivere una data **relativa alla domenica di Pasqua**:

```json
{ "name": "Pasqua", "from": "pasqua-5", "to": "pasqua+2", "tags": ["pasqua"], "veto": ["horror"] }
```

| Scrittura  | Giorno                                    |
| ---------- | ----------------------------------------- |
| `pasqua`   | La domenica di Pasqua                     |
| `pasqua-5` | Cinque giorni prima (anche `pasqua - 5g`) |
| `pasqua+1` | Il lunedì dell'Angelo                     |

La data si ricalcola **ogni anno**, così l'evento dura sempre quanto hai deciso: `pasqua-5 → pasqua+2` sono 8 giorni, dal 31 marzo al 7 aprile nel 2026 e dal 23 al 30 marzo nel 2027. Una data fissa e una mobile si possono anche mescolare (`03-01 → pasqua`). Il dialogo dell'evento mostra dove cadono le date quest'anno e il prossimo; il grafico le disegna nell'anno corrente.

### Festivi

Con **Feste nazionali come festivi** acceso nelle Impostazioni (`"festivi": { "attivo": true, "paese": "IT" }`), le feste "rosse" contano come una **domenica**: fasce **Festivi** (la chiave `weekend`) e override della domenica, al posto delle feriali e dell'override del giorno vero.

Italia: 1° gennaio, Epifania, Pasqua, lunedì dell'Angelo, 25 aprile, 1° maggio, 2 giugno, Ferragosto, San Francesco (4 ottobre, dal 2026), Ognissanti, Immacolata, Natale, Santo Stefano. I patroni restano fuori: cambiano da città a città, e un evento li copre già.

**Dentro un evento** una festa resta un festivo: il 25 dicembre usa le fasce **Festivi** di Natale, poi le sue feriali dove i festivi non coprono, poi le regole di base allo stesso modo. Fino alla 4.14.0 vinceva l'evento e il giorno restava feriale.

**Giorni personali.** Con **Giorni festivi personali...**, nella stessa sezione, si segnano a mano altri giorni da trattare come festivi, ognuno con un commento facoltativo: 24/12 (vigilia di Natale), 13/10 (compleanno). Nel config stanno in `"personali"`, con le date `MM-GG` di stagioni ed eventi, e valgono **ogni anno**. Come le feste nazionali valgono anche dentro un evento. Non dipendono da **Feste nazionali come festivi**: valgono anche se è spento.

Il nome della festa, o il commento del giorno personale, compare nell'intestazione dell'**Anteprima**.

### La pila del giorno

Ogni giorno è una pila di **strati**, dall'evento più interno alla stagione. Il 1° gennaio:

```
Capodanno   ammette capodanno, natale, inverno
Natale      ammette natale, inverno
Inverno     ammette inverno            <- qui sotto anche le regole di base
```

Le fasce si leggono dall'alto: prima quelle di Capodanno, poi quelle di Natale, poi quelle dell'Inverno, infine le regole di base. Vince la prima che copre l'ora e ha immagini. **Ogni fascia pesca con i tag ammessi dal suo strato**: nelle ore che Natale non copre si torna all'Inverno, con i divieti dell'Inverno. Così un evento cambia solo le ore che gli interessano, e un evento senza fasce proprie non cambia niente.

Fra due eventi sovrapposti sta sopra **il più corto**, che è il più specifico; a parità di durata, quello che viene prima nell'elenco. In una transizione le fasce proprie delle due stagioni si leggono nell'ordine dell'elenco.

### Un'immagine in più stagioni

I tag stagionali **non sono un divieto per tag, ma per insieme**: un'immagine cade solo se **tutti** i suoi tag di stagione o di evento sono fuori periodo.

```
inverno + primavera   ->  esce in Inverno, in Primavera e nella transizione
solo primavera        ->  resta fuori dall'inverno
primavera + sanValentino -> esce in primavera, e a San Valentino anche d'inverno
nessun tag stagionale ->  esce sempre
```

Quali tag contino come stagione non è una lista fissa nel codice: sono **tutti quelli dichiarati da stagioni ed eventi**. Un tag come `tramonto`, che nessuno dichiara, non rende stagionale l'immagine che lo porta.

L'`exclude` della singola **regola** resta invece un divieto secco per tag: `-smart` toglie l'immagine e basta.

### Vietati sempre

I tag di stagione ed evento sono un divieto **morbido**: un'immagine cade solo se _tutti_ i suoi tag di stagione sono fuori periodo. Per dire invece _"in questo periodo, questo tag no, punto"_ c'è il **veto**, la lista **Vietati sempre** nel dialogo della stagione o dell'evento:

```json
{ "name": "Natale", "from": "12-01", "to": "01-06", "tags": ["natale"], "veto": ["horror"] }
```

Un'immagine con anche un solo tag vietato è fuori, qualunque altro tag porti: `horror + inverno + natale` a Natale non esce. Finito il periodo, il veto non c'è più.

Il veto **scende** lungo la pila: vale nelle fasce del suo strato e in tutte quelle sotto, quindi il "no horror" di Natale tiene anche nelle ore che si torna all'Inverno e alle regole di base. Uno strato annidato **sopra** non lo eredita e decide per conto suo: un "no horror" sull'Autunno lascia intatte le fasce di Halloween, che gli sta sopra.

```
Halloween   veto: -           <- le sue fasce pescano l'horror
Autunno     veto: horror      <- qui e nelle regole di base, no
```

In **Anteprima** e nel log un tag vietato dal periodo compare come `!horror`.

### Le stagioni devono coprire l'anno intero

Un giorno che **nessuna** stagione copre non applica nessun filtro di stagione: a luglio tornerebbero le immagini invernali. La tab **Stagioni ed eventi** lo segnala in fondo (_"12 giorni senza stagione: …"_), e il pulsante **Verifica anno** controlla ogni combinazione di stagioni ed eventi dell'anno e avvisa sulle fasce rimaste con meno di 5 immagini.

---

## Meteo

Lo scheduler scarica il meteo **ora per ora** delle prossime 10 ore, quella attuale compresa, per la latitudine e longitudine del config, e lo salva in `meteo.json`. I download vanno a **orari fissi** contati dalla mezzanotte, ogni `aggiorna_ore` ore (default 5, da 1 a 10, si cambia in **Impostazioni → Meteo**), 5 minuti **prima** dell'ora: con 3 ore alle 23:55, 02:55, 05:55 e così via fino alle 20:55. Il PC e il telefono usano gli stessi orari, quindi scaricano nello stesso quarto d'ora e scelgono con la stessa previsione. Scaricando prima dell'ora, quando l'ora nuova comincia la previsione è già quella nuova: lo sfondo cambia una volta sola, e non prima con la previsione vecchia e qualche minuto dopo con quella nuova. L'ora che sta finendo resta quella del download di prima, così il download delle 14:55 non cambia lo sfondo per gli ultimi minuti delle 14. All'avvio si scarica solo se `meteo.json` è di prima dell'ultimo orario fisso; il pulsante **Carica meteo** scarica subito, ma fino all'orario dopo quel dispositivo avrà una previsione diversa dagli altri. Fra un download e l'altro non serve la rete: le ore sono già programmate. Per esempio, con 5 ore: download alle 9:55, meteo dalle 10:00 alle 19:00; alle 14:55 nuovo download, meteo dalle 15:00 alle 00:00. Le ore già passate di oggi restano quelle del download di prima: la sequenza del giorno si ricalcola dalla mezzanotte, e se la pioggia delle 11 sparisse alle 12 la finestra di adesso potrebbe cambiare immagine anche col tempo dell'ora invariato.
Il METAR è stato inserito inizialmente perchè ritenuto affidabile, ma ciò è vero solo nei luoghi vicini all'aereoporto. Successivamente è stato disabilitato per usare invece di dati elaborati di Met Norway.

| Fonte                                                      | Cosa dà                                                                                                                                       |
| ---------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------- |
| [Met Norway](https://api.met.no) (`locationforecast`)      | Le previsioni ora per ora                                                                                                                     |
| METAR ([aviationweather.gov](https://aviationweather.gov)) | Il tempo **osservato** adesso, dalla stazione più vicina entro 30 km e non più vecchio di 90 minuti. Per l'ora attuale vince sulla previsione |

| Tempo dell'ora                 | Effetto sul pool della fascia                                                  |
| ------------------------------ | ------------------------------------------------------------------------------ |
| temporale                      | prima le immagini `temporale`; se non bastano, `temporale` e `pioggia` insieme |
| pioggia                        | prima le immagini `pioggia`                                                    |
| sereno, nuvoloso, neve, nebbia | le immagini `pioggia` e `temporale` si mettono da parte                        |
| previsioni assenti             | nessun effetto: i due tag contano come tutti gli altri                         |

Come `prefer` con `prefer_min`, il meteo **restringe** il pool della fascia solo se restano almeno `minimo` immagini (default 2): se alle 10 piove ma una sola immagine `mattino` ha anche `pioggia`, esce una `mattino` qualsiasi, invece di tenere ferma quella per tutte le ore di pioggia. Un'immagine di pioggia con più momenti esce in ognuno, come tutte le altre: vedi [Momenti della giornata](#momenti-della-giornata-esclusi-per-insieme).

**Fasce che non chiedono un momento.** Una fascia può chiedere un'attività invece di un momento: quella del venerdì 9–11 vuole `jolly`/`sport`, e nessuna immagine di pioggia ce l'ha. Quando piove, un'immagine di pioggia entra anche senza i tag richiesti dalla fascia, purché abbia il **momento** della fascia:

- il momento è il tag orario che la fascia richiede (`pranzo`, `tramonto`…);
- se non ne richiede, è quello della prima fascia sotto di lei che copre la stessa ora: alle 10 del venerdì la feriale 10–13, cioè `mattino`. Gli orari non sono scritti nel codice: li dicono le tue regole.

Le esclusioni restano (i momenti per insieme, il resto secco). Il resto della libreria, e le immagini di pioggia col bel tempo o senza previsioni, seguono le regole di sempre.

**Eventi prima del meteo.** Nelle fasce degli eventi questo non vale: con nuvole o pioggia entrano solo le immagini con uno dei `tags` dell'evento, e il meteo non restringe il pool ma decide chi passa avanti. Con la pioggia escono prima le `natale` + `pioggia` (col temporale prima le `temporale`, poi le `pioggia`), nelle prime ore nuvolose (priorità delle nuvole) le `natale` + `nuvole`; quando sono uscite tutte oggi escono le altre immagini di Natale, e per ultime quelle senza `natale` che una fascia `match: any` ammette coi suoi tag. Nelle ore nuvolose dopo le prime il pool è quello dell'evento, misto come sempre. Prima nella fascia `crepuscolo + natale`, col nuvoloso, entrava ogni immagine `nuvole` + `crepuscolo` anche senza `natale`, e spesso vinceva. Negli eventi con poche immagini (compleanni, Pasqua, Capodanno) col brutto tempo si ripetono quanto col sereno. Le fasce degli strati sotto, nelle ore che l'evento non copre, restano come sono.

Il meteo è l'**ultimo setaccio**: sceglie fra le immagini che fascia, stagione, evento e veto hanno già ammesso, e non ne aggiunge. A Natale, col temporale, la sera escono le immagini `natale` con `temporale`; un'immagine `estate + temporale` o `horror + temporale` resta fuori come sempre. Per vedere la pioggia in ogni momento della giornata servono quindi almeno due immagini `pioggia` per fascia: di mattina, di pomeriggio, di sera…

**Carica meteo**, dal pulsante nella GUI o dal menu del tray, scarica subito le previsioni senza aspettare l'intervallo. Se il tempo dell'ora cambia, lo sfondo passa all'immagine che quel tempo assegna alla finestra, la stessa degli altri PC; resta solo un'immagine estratta a mano.

**Previsioni scaricate.** In **Impostazioni → Meteo** l'editor mostra le ore di `meteo.json` da adesso in poi, fino a 10, con fonte e ora del download, come la schermata del telefono: niente download in più, legge il file che scrive il tray, e lo rilegge ogni minuto. Se il tray non le sta usando (fonte o posizione cambiate, download di più di 12 ore fa) lo dice in rosso: fino al download dopo sceglie come col sereno.

**Nuvoloso.** Fra asciutto e pioggia c'è un terzo stato: `nuvoloso`, cioè cielo coperto o pioggia leggera. Con Met Norway sono i simboli `cloudy` e la pioggia leggera (`lightrain`, `lightrainshowers`, `lightsleet`); con Open-Meteo le ore sotto `soglia_mm` con almeno 0,1 mm. In più, con tutte e due le fonti, le ore in cui le **nubi basse e medie** coprono almeno `soglia_nuvole` del cielo (default 80%): le nubi alte (cirri, velature) non contano, perché il cielo resta chiaro anche quando lo coprono tutto. Per questo da Met Norway si scarica la risposta `complete`, l'unica con le nubi per strato: un `cloudy` fatto solo di nubi alte conta come asciutto. Le immagini di cielo coperto hanno il tag **`nuvole`**. A differenza della pioggia il nuvoloso **non restringe** il pool: mette da parte le immagini `pioggia`/`temporale` e ammette quelle `nuvole` **accanto** a quelle di sempre. Sono poche, e così in una giornata coperta escono ogni tanto, in proporzione, invece che a ogni finestra. Col tempo asciutto le immagini `nuvole` restano da parte, come quelle di pioggia. Come per la pioggia, col nuvoloso un'immagine `nuvole` entra in una fascia anche senza i tag che questa richiede, purché abbia il suo momento della giornata.

**Priorità delle nuvole.** Nelle prime ore nuvolose di fila le immagini `nuvole` passano avanti: ogni finestra che comincia (o diventa nuvolosa) nella prima ora pesca **solo** fra le immagini `nuvole` della fascia, nella seconda ora con probabilità 60%, nella terza 40%; dalla quarta in poi il pool è quello misto. Le percentuali sono `"nuvole_priorita": [100, 60, 40]` nel blocco `meteo` del config: una per ora, quante se ne vuole; `[]` toglie la priorità. Il tiro è fisso per finestra (uno SHA-256 di fascia e numero della finestra), quindi è lo stesso su ogni dispositivo, e la finestra decide una volta sola: non cambia immagine quando l'ora dopo ha un'altra percentuale. Le finestre con la priorità pescano da un mazzo fatto solo delle immagini `nuvole` della fascia, che gira con le finestre: quelle di fila prendono immagini diverse, e una torna solo dopo che sono uscite tutte le altre (con una o due immagini `nuvole` nella fascia, quindi, si ripetono presto). Se la fascia non ha immagini `nuvole` si pesca dal pool misto. Il conto delle ore riparte a mezzanotte, dalla prima ora di cui ci sono previsioni e dopo ogni ora non nuvolosa (una pioggia in mezzo lo azzera).

**Fonte.** In **Impostazioni → Meteo** si sceglie da dove arrivano le previsioni (`"fonte"` nel config): `met_norway` (default) oppure `open_meteo`, cioè Open-Meteo col modello **ICON-2I** di ItaliaMeteo/ARPAE (griglia di 2,2 km, 72 ore, solo Italia e dintorni). Da Open-Meteo si leggono i millimetri di pioggia ora per ora: un'ora conta come pioggia da `soglia_mm` in su (default 1 mm), come temporale coi codici WMO 95–99. Cambiando fonte i dati scaricati dall'altra non valgono più: al giro dopo, o con **Carica meteo**, si riscarica. La scelta vale anche per il telefono, che legge lo stesso config.

**Ripiego.** Senza connessione si riprova ogni 30 minuti e intanto si sceglie come col sereno: le immagini di pioggia e temporale restano da parte finché una fonte non dà pioggia. Lo stesso succede se i dati hanno più di 12 ore o se le coordinate sono cambiate. Solo con `"attivo": false` si sceglie come se il meteo non esistesse, e i tag `pioggia`/`temporale` contano come tutti gli altri.

**Peso.** Il download lo fa `curl.exe`, già incluso in Windows 10/11, in un processo separato che termina subito: l'app nel tray non carica le librerie di rete di Python (~4 MB) e la sua memoria non cambia. Il meteo sono 10 righe.

**Più PC.** Ogni PC scarica il meteo della sua posizione (vedi [Posizione multi-PC](#posizione-multi-pc)). Due PC con le stesse coordinate ricevono le stesse previsioni e restano allineati. Le previsioni però si aggiornano: due download fatti a ore diverse possono dare un tempo diverso per la stessa ora (alle 9:49 pioggia alle 10, alle 10:12 sereno), e fino al download successivo i due PC scelgono da mazzi diversi. Se uno dei due è offline, nelle ore di pioggia sceglie come col sereno, quindi immagini diverse, finché non riscarica.

Nel log e in **Anteprima** un'ora di pioggia compare come `@pioggia` (o `@temporale`) accanto ai tag della regola; ogni download scrive una riga `[METEO]` col riassunto delle ore di pioggia previste.

---

## L'editor grafico

| Tab                    | A cosa serve                                                                                    |
| ---------------------- | ----------------------------------------------------------------------------------------------- |
| Tag                    | Il vocabolario. Rinominare o cancellare un tag lo aggiorna anche in stagioni ed eventi          |
| Libreria               | Assegna i tag alle immagini                                                                     |
| **Stagioni ed eventi** | Il grafico dell'anno e le due tabelle. Avvisa sui giorni senza stagione, e ha **Verifica anno** |
| Feriali / Festivi      | Le regole di base. Mostrano l'orario reale di oggi accanto alle ancore solari. Festivi vale sabato, domenica, le feste nazionali e i giorni festivi personali |
| Override giorno        | Regole di base per un singolo giorno della settimana                                            |
| **Anteprima**          | Una data qualsiasi risolta ora per ora, con il motore vero                                      |

Nel **grafico** ogni stagione ed evento è una riga, coi mesi in colonna: le transizioni e gli eventi annidati si vedono incolonnati, e cliccando una barra si seleziona la riga nella tabella.

**Fasce** apre le fasce orarie proprie della stagione o dell'evento selezionato — feriali, festivi e override di giorno — con lo stesso editor delle regole di base, ancore solari e conteggio immagini compresi. Si aprono anche su un periodo che non ne ha: le liste rimaste vuote vengono tolte alla chiusura, così un periodo senza fasce resta pulito nel `config.json`.

**Anteprima** è lo strumento da usare quando qualcosa non torna: per ogni finestra della giornata mostra la pila del giorno (_Inverno > Natale_), regola vincente, fascia con l'orario solare risolto, tag effettivi, dimensione del pool e immagine scelta. In fondo riporta quante immagini distinte escono e qual è il pool più piccolo.

In **Impostazioni → Posizione** si impostano latitudine e longitudine, per tutti i PC o solo per quello su cui gira l'editor, con un elenco delle principali città italiane e gli orari solari di oggi come conferma. In **Impostazioni → Meteo** si sceglie ogni quante ore scaricare le previsioni (da 1 a 10).

### Impostazioni dell'editor

La tab **Impostazioni** è divisa in sezioni, scelte dalla colonna a sinistra:

| Sezione              | Cosa contiene                                                                    |
| -------------------- | -------------------------------------------------------------------------------- |
| Generale             | Tema dell'editor, ogni quanti minuti ricontrollare comunque, feste nazionali     |
| Cartella immagini    | La cartella delle immagini, comune o solo per questo PC                          |
| Posizione            | Latitudine e longitudine, con gli orari solari di oggi                           |
| Calendario posizioni | Una posizione per giorno della settimana (solo PC)                               |
| Meteo                | Ogni quante ore scaricare le previsioni, la fonte, le previsioni scaricate, **Carica meteo** |
| Sfondo attuale       | **Applica adesso**, **Cambia immagine adesso**, il controllo della versione su Drive |
| Tray e avvio         | Stato del tray (Avvia, Riavvia, Chiudi) e **Avvio con Windows**                  |

Le prime cinque sezioni sono configurazione: i campi non hanno un _Applica_ ciascuno, passano nel config tutti insieme con **Salva configurazione**, in basso. Una sezione con modifiche non salvate ha un pallino accanto al nome. Un campo non valido blocca il salvataggio e la GUI mostra la sezione con l'errore. Le ultime due sono le voci del menu del tray: valgono subito e non toccano il config. Passano dal tray, quindi il tray deve essere in esecuzione (e della stessa versione: altrimenti _Riavvia_).

**La versione su Drive.** Quando su Drive si carica una versione nuova di un'immagine con lo stesso nome (una risoluzione più alta, un ritocco), Windows continua a mostrare quella vecchia: dello sfondo tiene una copia sua, e il tray non lo riapplica perché il percorso non è cambiato. Per accorgersene il tray, a ogni sfondo applicato, scrive in `sfondo_attuale.json` (accanto a `app.py`, uno per PC) md5, dimensione e risoluzione del file. **Controlla se è cambiata su Drive** rilegge il file dalla cartella di Drive e confronta l'md5: se è diverso mostra le due versioni (risoluzione, peso, data) e **Riapplica la versione di Drive** la rimette come sfondo. Conta la copia che Google Drive per desktop ha già sincronizzato sul PC: subito dopo il caricamento può non essere ancora arrivata. Per uno sfondo applicato prima della 4.12.0 l'impronta non c'è, e il controllo confronta le date del file e della copia di Windows (lo dice).

---

## Menu tray (tasto destro sull'icona)

Le stesse voci sono nell'editor, in **Impostazioni → Sfondo attuale** e **Tray e avvio**.

| Voce                   | Descrizione                                         |
| ---------------------- | --------------------------------------------------- |
| Applica adesso         | Forza il controllo immediato                        |
| Cambia immagine adesso | Nuova estrazione subito                             |
| Carica meteo           | Riscarica le previsioni e adegua lo sfondo al tempo |
| Apri editor config     | Apre la GUI di configurazione                       |
| \* Avvio con Windows   | Toggle avvio automatico                             |
| Esci                   | Chiude l'applicazione                               |

---

## Log

`chametiger.log` registra ogni cambio di sfondo indicando **quale regola** ha vinto:

```
[2026-12-25 15:00:03] Avvio Chametiger 4.5.
[2026-12-25 15:00:04] [METEO] Aggiornato (Met Norway, adesso METAR LIRN -RA): pioggia 15-19.
[2026-12-25 15:00:03] [OK] Sfondo impostato (weekday [Inverno] 14:00-18:00 [lavoro/pomeriggio -smart]): G:\Temi\...
[2026-12-25 16:00:07] [OK] Sfondo impostato (evento Natale weekday sunset-40m (15:57)-23:30 [natale @pioggia]): G:\Temi\...
```

Nei tag, `+` significa che servono **tutti** quelli elencati, `/` che ne basta **uno**, `-tag` sono le esclusioni della regola, `!tag` i tag vietati dal periodo, `~tag` i preferiti e `@pioggia` / `@temporale` / `@nuvoloso` il meteo dell'ora.

La categoria dice anche **da quale strato** viene la regola. `evento Natale weekday` è una fascia propria dell'evento; `weekday [Inverno]` è una regola di base filtrata dalla stagione. Accanto alle ancore solari c'è l'orario a cui sono cadute davvero.

Lo si apre dalla GUI con **Mostra log**, in fondo alla finestra.

---

## Compilare in .exe (opzionale)

Per un eseguibile standalone senza Python installato:

```bash
pip install pyinstaller
pyinstaller --onefile --noconsole --icon=icon.ico app.py
```

L'eseguibile comparirà in `dist/app.exe`.

---

## Troubleshooting

| Problema                                         | Soluzione                                                                                                                                                                                                                                                                                 |
| ------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Lo sfondo non cambia                             | Verifica che il percorso immagine esista                                                                                                                                                                                                                                                  |
| `ModuleNotFoundError`                            | Esegui `pip install -r requirements.txt`                                                                                                                                                                                                                                                  |
| Icona tray non appare                            | Assicurati di avere Pillow installato                                                                                                                                                                                                                                                     |
| `winreg` non trovato                             | Solo Windows; non funziona su Linux/macOS                                                                                                                                                                                                                                                 |
| Esce sempre la stessa                            | La regola ha pochi candidati: usa **Verifica anno** in Stagioni ed eventi                                                                                                                                                                                                                 |
| Le immagini si ripetono troppo spesso            | Il pool è piccolo: il mazzo si riavvolge presto. Taggane altre, o allarga i tag della regola. Se la stessa immagine esce in giorni vicini, controlla che le regole di quel momento abbiano gli stessi orari: fasce con orari diversi hanno mazzi separati. `history_days` **non** c'entra |
| Su un altro PC non trova le immagini             | Aggiungi il suo hostname in `path_map`                                                                                                                                                                                                                                                    |
| Due PC mostrano immagini diverse alla stessa ora | Uno dei due gira con codice vecchio: confronta la versione nel menu del tray, aggiorna e riavvia il tray                                                                                                                                                                                  |
| `config.json non leggibile` nel log              | Drive non ha montato la cartella, o il file è a metà sincronizzazione. Il tray continua con l'ultima configurazione buona; controlla `cartella_config.json` se non passa                                                                                                                  |
| Le fasce serali cadono nell'ora sbagliata        | Coordinate sbagliate: **Impostazioni → Posizione**                                                                                                                                                                                                                                        |
| Un'immagine stagionale non esce mai              | Tutti i suoi tag di stagione o evento sono fuori periodo, ha un tag vietato (`!tag`), oppure è ammessa solo in uno strato le cui fasce non la pescano: guarda **Anteprima**                                                                                                               |
| A luglio escono immagini invernali               | Un giorno dell'anno non è coperto da nessuna stagione: la tab Stagioni ed eventi lo segnala                                                                                                                                                                                               |
| Una fascia resta ferma tutto il giorno           | Pool troppo piccolo, o `prefer` che stringe troppo: alza `prefer_min`                                                                                                                                                                                                                     |
