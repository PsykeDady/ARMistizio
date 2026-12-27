# ARMistizio

Esegue programmi **Linux x86-64** su computer e tablet **ARM64**, tramite un
*runner*: per ora [box64](https://github.com/ptitSeb/box64).

**Stato: in sviluppo (0.4.0).** C'è il comando da terminale; l'interfaccia
grafica non c'è ancora: vedi [requirements.md](requirements.md). Programmi
provati finora: Geany, KDiff3, Meld e Vivaldi.

> I programmi x86 girano con i permessi dell'utente e **senza isolamento**.
> Vivaldi parte senza la sua sandbox, che su Android senza root non può
> funzionare: le pagine web sono meno isolate dai tuoi file.

## Uso

```bash
armistizio search editor    # cerca nei repository ufficiali Arch x86-64
armistizio install geany    # installa, con le librerie necessarie
armistizio run geany        # avvia (oppure dal menu: "Geany (x86)")
armistizio list
armistizio update           # aggiorna programmi e librerie
armistizio remove geany     # mostra cosa cancella e chiede conferma
armistizio recipe geany     # mostra le correzioni applicate e il perché
armistizio doctor           # controlla se il sistema è pronto
```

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

Test: `bash tests/test_install.sh` e `python3 tests/test_core.py`

## Crediti

- [box64](https://github.com/ptitSeb/box64) (ptitSeb): il runner. Non è incluso.
- [AQTRunCat](https://github.com/PsykeDady/AQTRunCat) (PsykeDady, Apache-2.0):
  struttura e parti di codice di `install.sh` e dei suoi test, adattate.

## Licenza

GPL-3.0-or-later, vedi [LICENSE](LICENSE).
