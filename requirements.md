# ARMistizio — Requisiti

Stato: **in sviluppo**, comando da terminale, importazione da file e finestra funzionanti; manca la distribuzione tramite ArchDroid (27/12/2026).

**Patto:** ciò che serve a un programma per PC per andare d'accordo con ARM: impostazioni, librerie e correzioni già pronte.

**Runner:** programma che avvia il software x86. box64 per i programmi Linux, Proton ARM64 (GE-Proton, o quello di Steam) per i giochi Windows.

## 1. Idea

Un'interfaccia grafica che esegue programmi **Linux x86-64** su computer e tablet **ARM64** tramite [box64](https://github.com/ptitSeb/box64), in modo semplice, come Rosetta su Mac.

La filosofia è quella di Lutris, Bottles e winetricks (libreria di programmi, ambienti separati, correzioni pronte), ma applicata ai programmi Linux per PC e **non** a quelli Windows, con una sola eccezione sperimentale: i giochi di GOG.

L'utente non deve conoscere box64, variabili d'ambiente o librerie.

## 2. Uso tipico

1. L'utente apre ARMistizio e trascina dentro un programma per PC.
2. ARMistizio riconosce il tipo di programma e sceglie il patto adatto.
3. Il programma compare nella libreria e nel menu del desktop, con nome e icona.
4. Si avvia con un clic, come un programma nativo.
5. Se va in crash, ARMistizio spiega in parole semplici cosa è successo e propone un rimedio.

## 3. Requisiti funzionali

Priorità: **M** = prima versione, **S** = subito dopo, **F** = futuro.

### Importazione
- **M** Cartella già pronta, `.tar.gz`/`.tar.xz`/`.tar.zst`, `.deb`, AppImage.
- **M** Riconoscere l'architettura e rifiutare con un messaggio chiaro ciò che non è x86-64 Linux.
- **M** Trovare l'eseguibile principale, il nome e l'icona; chiedere solo in caso di dubbio.
- **M** Non eseguire gli script di installazione contenuti nei pacchetti.
- **S** `.rpm` e pacchetti Arch x86-64.
- **F** Programmi a 32 bit (i386) tramite Box32.

### Libreria e avvio
- **M** Elenco dei programmi con icona: avvia, arresta, impostazioni, rimuovi.
- **M** Voce nel menu del desktop, creata e rimossa insieme al programma.
- **M** Una cartella per programma, con programma, dati e log. La rimozione mostra prima cosa verrà cancellato.
- **S** Apertura di file e link con il programma scelto.
- **S** Aggiornare un programma mantenendone i dati.

### Patti e correzioni
- **M** Patti in file di testo: aggiungerne uno non richiede di modificare l'app.
- **M** Patto generale, patti con "tag" condivisi da più programmi (GTK 3, Qt 6, Chromium, Electron...) e patti per singolo programma. I tag sono assegnati da soli in base alle librerie usate.
- **M** Ogni correzione riporta sintomo, causa e soluzione, per sapere quando si può togliere.
- **M** Correzioni riutilizzabili fra più patti (variabili di box64, argomenti, librerie da precaricare, librerie da nascondere).
- **M** Prima correzione disponibile: libreria di compatibilità per Chromium (vedi `memory.md`).
- **S** Impostazioni avanzate modificabili per singolo programma, con ritorno ai valori del patto.
- **S** Patti per programmi specifici e per altre famiglie (Unity, Qt, Java...).
- **F** Aggiornamento e condivisione dei patti.

### Ambiente x86 e catalogo
- **M** Ambiente x86 in una cartella separata dal sistema (come un "prefix" di Wine), con librerie condivise fra i programmi e dati separati.
- **M** Cercare e installare per nome i programmi dei repository ufficiali Arch x86-64, tramite il pacman ARM con configurazione e database propri. Nessun repository mantenuto da noi.
- **M** Installare solo le dipendenze necessarie, con verifica della firma.
- **M** Far trovare ai programmi i file che cercano in `/usr`, senza root né namespace.
- **S** Aggiornare i programmi installati dal catalogo.

### Librerie x86 mancanti
- **M** Elencare le librerie che mancano, distinguendo quelle già fornite da box64.
- **M** Scaricarle dai pacchetti ufficiali x86-64 di Arch Linux nell'ambiente x86.

### Diagnosi
- **M** Log per programma, senza i messaggi innocui più ripetitivi (sempre consultabile per intero).
- **M** Distinguere: avviato, uscita normale, crash.
- **S** Riconoscere gli errori noti e proporre la correzione corrispondente.
- **S** Esportare un rapporto, mostrando prima all'utente il contenuto.

### Versione nativa
- **S** Se il programma esiste per ARM64, consigliarla: è più veloce e più stabile.

## 4. Requisiti non funzionali

- **Ambiente principale:** ArchDroid (Arch Linux ARM + KDE Plasma sotto PRoot, Android senza root). Deve poter funzionare anche su un normale Linux ARM64, senza dipendere da ArchDroid.
- **Installabile dal solo tablet:** niente PC, niente comandi manuali, niente AI.
- **Solo fonti ufficiali:** repository della distribuzione e sorgenti o pacchetti degli autori. Versioni fissate e checksum verificati.
- **Nessun root** e nessuna funzione che Android nega: namespace, `binfmt_misc`, FUSE, systemd.
- **Interfaccia** nativa ARM, coerente con Plasma, usabile con le dita, in italiano e inglese.
- **Leggera:** la RAM del tablet è condivisa con Android; ARMistizio non deve restare attiva dopo l'avvio di un programma, se non serve.
- **Onesta:** non promettere compatibilità; indicare per ogni patto con quale versione e dispositivo è stato provato.
- **Sicurezza:** i programmi importati girano con i permessi dell'utente e **senza isolamento**. L'app deve dirlo. I patti sono dati, non script arbitrari.

## 5. Fuori dall'ambito

- Programmi Windows diversi dai giochi con installer offline di GOG e dalle patch per quei giochi, per esempio le traduzioni (sperimentali, dal 28/12/2026).
- Emulare un sistema operativo intero o una macchina virtuale.
- Distribuire programmi di terzi o aggirarne licenze e protezioni.
- Modificare box64, salvo correzioni da proporre agli autori.

## 6. Prima versione: criteri di accettazione

- [ ] Vivaldi x86-64 si importa da cartella e da `.deb`, si avvia dal menu e apre una pagina web. (Fatto tranne l'avvio dal menu; crash saltuario all'avvio da capire.)
- [x] Un'app Electron x86-64 si importa e si avvia (Ferdium).
- [x] Geany (GTK) e KDiff3 (Qt) x86-64 si installano dal catalogo e si avviano.
- [x] Un'AppImage si importa senza FUSE (ArtCraft Launcher).
- [x] Un file ARM64, uno Windows (che non sia un installer GOG o una patch per un gioco installato) e uno danneggiato vengono rifiutati con un messaggio comprensibile.
- [x] Un crash provocato produce un log e un messaggio leggibile.
- [x] La rimozione elimina cartella e voce di menu, e nient'altro.
- [ ] Tutto verificato sul tablet, partendo da un'installazione pulita.

## 7. Decisioni aperte

| Tema | Proposta | Stato |
|---|---|---|
| Nome | ARMistizio (prima GUIBox64) | deciso il 26/12/2026 |
| Linguaggio | Python | deciso il 26/12/2026 |
| Interfaccia | PySide6 + Kirigami | deciso il 27/12/2026 |
| Formato dei patti | TOML (lettura inclusa in Python) | da confermare |
| Cartella dei dati | `~/.local/share/armistizio/` | da confermare |
| Distribuzione | casella in ArchDroid, insieme a box64 | da confermare |
| Licenza | GPL-3.0-or-later, come ArchDroid | deciso il 26/12/2026 |
| Programmi di prova oltre a Vivaldi | Geany, KDiff3, Meld; SuperTuxKart (dopo) | Geany e SuperTuxKart e gli altri scelti dall'operatore; app Electron e AppImage da scegliere |
