# ARMistizio

Esegue programmi **Linux x86-64** su computer e tablet **ARM64**, tramite un
*runner*: per ora [box64](https://github.com/ptitSeb/box64).

**Stato: in sviluppo (0.8.1).** Ci sono la finestra e il comando da terminale;
per ciò che manca vedi [requirements.md](requirements.md). Programmi provati
finora: Geany, KDiff3, Meld, Vivaldi, ArtCraft Launcher (con PhotoCraft e
WordCraft) e Ferdium (Electron).

> I programmi x86 girano con i permessi dell'utente e **senza isolamento**.
> Vivaldi parte senza la sua sandbox, che su Android senza root non può
> funzionare: le pagine web sono meno isolate dai tuoi file.

## Uso

Apri **ARMistizio** dal menu. In **Installa un programma** trascina un programma
per PC (`.deb`, AppImage, archivio `.tar`/`.zip` o cartella), scrivi il suo
percorso o cercalo nei repository; in **Installati** lo avvii e lo gestisci. Un
pacchetto senza programmi (una libreria, dei codec) si può tenere come aggiunta per
gli altri: sta nella scheda **Librerie**. Gli script di installazione contenuti nei
file non vengono eseguiti.

Le stesse cose da terminale:

```bash
armistizio gui              # apre la finestra
armistizio import FILE      # importa un file o una cartella; di nuovo: lo sostituisce
armistizio search editor    # cerca nei repository ufficiali Arch x86-64
armistizio install geany    # installa, con le librerie necessarie
armistizio run geany        # avvia (oppure dal menu: "Geany (x86)")
armistizio open FILE        # avvia un'AppImage, importandola la prima volta
armistizio stop geany       # chiude (--force: termina subito)
armistizio list
armistizio update           # aggiorna programmi e librerie
armistizio remove geany     # mostra cosa cancella e chiede conferma
armistizio pact geany     # mostra le correzioni applicate e il perché
armistizio doctor           # controlla se il sistema è pronto
```

**Giochi Windows di GOG (sperimentale).** Trascina nella finestra l'installer
offline scaricato da gog.com (`setup_....exe`, non quello di GOG Galaxy): il gioco
viene installato in un ambiente Windows tutto suo e compare nel menu. Lo esegue
[GE-Proton](https://github.com/GloriousEggroll/proton-ge-custom), che si installa
dalle Impostazioni (651 MB da scaricare); senza, si usa il Proton ARM64 di Steam,
se c'è. I
salvataggi stanno nella cartella del gioco e si perdono rimuovendolo.

**Patch, traduzioni, editor.** Nel menu di un gioco o programma Windows scegli
«Apri un programma in questo ambiente» e indica l'`.exe`; gli ultimi quattro
restano nel menu. Le modifiche non si annullano, a meno di attivare prima la copia
nelle Impostazioni: occupa quanto il gioco, e «Torna alla copia» lo ripristina.

**Altri programmi Windows (sperimentale).** Trascina nella finestra l'installer
`.exe` (x86, 32 o 64 bit) e segui le sue pagine; se alla fine si apre il programma,
chiudilo per completare. Ognuno ha un ambiente Windows suo, circa 400 MB. La
grandezza di testi e finestre si sceglie nelle Impostazioni. Molti
programmi potrebbero non funzionare.

I pacchetti sono scaricati dai server di Arch Linux e la firma è sempre
verificata. Tutto resta in `~/.local/share/armistizio`: il sistema non cambia.

## Installazione

Dalla cartella dei sorgenti, come utente normale:

```bash
./install.sh            # per tutti, in /usr/local (sudo solo per copiare i file)
./install.sh --local    # solo per te, senza root
./install.sh -U         # disinstalla (con --local per l'installazione locale)
./install.sh --dry-run  # mostra cosa farebbe, senza cambiare nulla
./install.sh --help     # tutte le opzioni
```

Per compilare servono `clang`, `lld` e Python 3.11 o successivo; se manca
qualcosa, l'installer indica il comando da usare. La disinstallazione rimuove
solo i file installati: i dati in `~/.local/share/armistizio` restano.

Per la finestra servono `pyside6` e `kirigami`, per le AppImage
`squashfs-tools`, per scegliere i file in alcuni programmi `kdialog`, per
pagine web veloci in programmi come Lutris `webkit2gtk-4.1`. Quando manca qualcosa ARMistizio dice a cosa serve e il comando
per installarlo, senza installare nulla da solo; il controllo completo è in
**Controllo del sistema** nel menu della finestra, o `armistizio doctor`.

Test: `bash tests/test_install.sh`, `python3 tests/test_core.py` e
`python3 tests/test_gui.py`

## Crediti

- [box64](https://github.com/ptitSeb/box64) (ptitSeb): il runner. Non è incluso.
- [AQTRunCat](https://github.com/PsykeDady/AQTRunCat) (PsykeDady, Apache-2.0):
  struttura e parti di codice di `install.sh` e dei suoi test, adattate; idea del
  controllo delle dipendenze per funzione.

## Licenza

GPL-3.0-or-later, vedi [LICENSE](LICENSE).
