# Supporto sperimentale per la tesi ADS-B

Questo repository raccoglie gli script utilizzati a supporto della tesi
**"Studio delle vulnerabilità del protocollo ADS-B"**, con sottotitolo
**"Tecniche di rilevamento dello spoofing basate sull'analisi e
sull'elaborazione dei dati acquisiti via SDR"**.

Il codice è pensato come materiale riproducibile a corredo dell'elaborato:
analizza un dataset reale di messaggi ADS-B ricevuti tramite SDR, ricava una
baseline cinematica del traffico osservato e genera le figure discusse nel
capitolo dedicato all'analisi tecnica dei messaggi.

## Struttura del repository

```text
.
├── logging/
│   ├── csv.py     # logging periodico dello stato decodificato da readsb
│   └── raw.py     # logging dei frame Mode-S/ADS-B raw
├── analyses/
│   ├── 1.py       # baseline statistica del dataset
│   ├── 2.py       # rilevamento offline delle anomalie
│   ├── 3a.py      # generazione delle figure statistiche
│   └── 3b.py      # generazione delle mappe interattive
├── detector/
│   └── detector.py # rilevamento live/batch di anomalie ADS-B
├── injector/
│   └── injector.py # generazione di messaggi ADS-B sintetici per test
├── output/        # risultati prodotti dagli script
├── adsb_log.csv   # dataset decodificato, non versionato
└── raw_log.txt    # log raw Mode-S/ADS-B, non versionato
```

I file `adsb_log.csv`, `raw_log.txt` e la cartella `output/` non sono pensati
per essere versionati, perché contengono dati voluminosi o risultati
rigenerabili.

## Dataset

Il dataset di partenza è composto da due sorgenti:

- `adsb_log.csv`: osservazioni ADS-B già decodificate, con timestamp,
  identificativo ICAO, posizione, quota, velocità e altri campi cinematici;
- `raw_log.txt`: messaggi Mode-S grezzi, conservati per verificare la
  composizione dei frame ricevuti prima della decodifica.

Nel lavoro di tesi il dataset comprende 6.376.422 osservazioni decodificate e
113.287.323 frame grezzi. Gli script non richiedono che questi numeri siano
identici: assumono però la stessa struttura dei file prodotti dalla pipeline di
acquisizione descritta nell'elaborato.

## Acquisizione dei log

La cartella `logging/` contiene i due script usati per registrare i dati
ricevuti da `readsb` durante la fase di acquisizione.

### Log dei frame raw

```bash
python logging/raw.py
```

Lo script si collega al socket TCP Beast/AVR di `readsb` su `localhost:30002` e
salva i frame Mode-S/ADS-B nel formato raw, aggiungendo un timestamp UTC per
ogni messaggio valido. L'output predefinito è:

```text
/home/console/analysis/raw_messages.txt
```

### Log CSV dei dati decodificati

```bash
python logging/csv.py
```

Lo script legge periodicamente `/run/readsb/aircraft.json`, filtra gli aeromobili
osservati negli ultimi 15 secondi e accoda le osservazioni decodificate a:

```text
/home/console/analysis/adsb_log.csv
```

Il CSV include timestamp, identificativo ICAO, posizione, quota, velocità,
rotta, ratei, informazioni del transponder e metadati di qualità del segnale.

## Pipeline di analisi

Gli script nella cartella `analyses/` vanno eseguiti in ordine.

### 1. Baseline statistica

```bash
python analyses/1.py
```

Lo script:

- carica il CSV decodificato;
- misura la copertura dei principali campi ADS-B;
- segmenta le osservazioni in voli usando una soglia di 30 minuti tra due
  messaggi consecutivi dello stesso aeromobile;
- calcola la baseline cinematica di velocità, quota, rateo verticale, rollio e
  accelerazione;
- analizza il file raw distinguendo frame a 56 e 112 bit;
- salva le statistiche principali in `output/stats.csv`.

### 2. Rilevamento offline delle anomalie

```bash
python analyses/2.py
```

Applica soglie cinematiche all'intero dataset e produce:

- `output/anomalie.csv`
- `output/top_voli_anomali.csv`
- `output/anomalie_summary.csv`
- `output/df_flagged.csv`

Le anomalie cercate riguardano velocità al suolo, quota barometrica, rateo di
variazione di quota, angolo di rollio, accelerazione e salti geografici.

### 3. Figure statistiche

```bash
python analyses/3a.py
```

Genera le figure usate nel capitolo di analisi tecnica:

- distribuzione di quota e velocità;
- rateo verticale;
- angolo di rollio;
- accelerazione;
- traffico per fascia oraria e riepilogo delle anomalie;
- distribuzione delle versioni transponder.

Le immagini vengono salvate in `output/figure/`.

### 4. Mappe

```bash
python analyses/3b.py
```

Produce due mappe HTML interattive:

- `output/mappe/mappa_traiettorie.html`
- `output/mappe/mappa_heatmap.html`

Il campionamento è intenzionale: riduce la dimensione dei file HTML senza
alterare la lettura complessiva dell'area osservata.

## Rilevamento e iniezione sperimentale

Le cartelle `detector/` e `injector/` contengono gli script usati per testare
il rilevamento in un flusso operativo, oltre all'analisi offline del dataset.

### Detector

```bash
python detector/detector.py
```

Lo script monitora il file `aircraft.json` prodotto da `readsb`, per impostazione
predefinita:

```text
/run/readsb/aircraft.json
```

Applica soglie cinematiche derivate dalla baseline sperimentale e segnala
anomalie relative a velocità, quota, rateo verticale, rollio, accelerazione,
salti geografici e posizione statica. Gli alert possono essere salvati in CSV:

```bash
python detector/detector.py --log alerts.csv
```

Per analizzare un singolo snapshot JSON e terminare:

```bash
python detector/detector.py --batch --input snapshot.json --log alerts.csv
```

### Injector

```bash
python injector/injector.py
```

Lo script genera una sequenza minima di messaggi Mode-S/ADS-B sintetici
coerenti: identificazione, squawk, posizione pari/dispari e velocità. I frame
vengono inviati a un socket raw compatibile con una pipeline `readsb`/`dump1090`
in ambiente controllato. Per impostazione predefinita usa:

```text
127.0.0.1:30001
```

Host, porta, intervallo e numero di cicli sono configurabili:

```bash
python injector/injector.py --host 127.0.0.1 --port 30001 --interval 1 --loops 10
```

L'injector è pensato solo per test locali e riproducibili della pipeline di
rilevamento, non come encoder Mode-S completo.

## Requisiti

Gli script sono scritti per Python 3 e usano principalmente:

- `pandas`
- `numpy`
- `matplotlib`
- `folium`

Un ambiente minimale può essere preparato con:

```bash
python -m venv .venv
.venv\Scripts\activate
pip install pandas numpy matplotlib folium
```

Su Linux/macOS il comando di attivazione dell'ambiente virtuale cambia:

```bash
source .venv/bin/activate
```

## Note metodologiche

Le soglie usate dagli script non sono considerate limiti assoluti del volo
civile. Sono invece soglie operative, derivate dalla combinazione tra:

- distribuzioni osservate nel dataset reale;
- vincoli cinematici ragionevoli per traffico commerciale;
- necessità di mantenere basso il rumore di fondo del sistema.

Questo approccio rende il rilevamento adatto allo scopo dell'elaborato:
studiare cosa si possa inferire dai soli dati ADS-B ricevuti passivamente,
senza introdurre autenticazione crittografica, infrastrutture esterne o fonti
di sorveglianza indipendenti.

## Riferimenti principali

- Junzi Sun, *The 1090 Megahertz Riddle: A Guide to Decoding Mode S and ADS-B
  Signals*, TU Delft OPEN Publishing, 2021.
- Matthias Schäfer, Martin Strohmeier, Vincent Lenders, Ivan Martinovic,
  Matthias Wilhelm, *Bringing Up OpenSky: A Large-scale ADS-B Sensor Network for
  Research*, IPSN 2014.
- Martin Strohmeier, Vincent Lenders, Ivan Martinovic, *On the Security of the
  Automatic Dependent Surveillance-Broadcast Protocol*, IEEE Communications
  Surveys & Tutorials, 2015.
- ICAO Doc 9871, *Technical Provisions for Mode S Services and Extended
  Squitter*.
- `readsb`, Mode S/ADS-B/TIS decoder:
  <https://github.com/wiedehopf/readsb>
