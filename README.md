# Medaillenspiegel, Ergebnisse & Meldungen

Live-Ansicht für einen Wettkampf von [ergebnisse.leichtathletik.de](https://ergebnisse.leichtathletik.de):
Medaillenspiegel (je Altersklasse), Ergebnisse und Meldungen mit Filtern für Altersklasse, Disziplin, Verein und Name,
dazu eine Beamer-Ansicht für die Halle.

## Wettkampf und Design einstellen

**Am einfachsten über die Einstellungsseite:** <https://live.tk-dd.de/settings.html>

1. Link (oder Nummer) des Wettkampfs einfügen, Design wählen – darunter steht eine Vorschau.
2. *Übernehmen* öffnet GitHub mit einer fertig ausgefüllten Anfrage (Issue). Dort nur noch auf *Create* klicken.
3. Nach 1–2 Minuten ist die Zuschauerseite umgestellt; die Anfrage wird beantwortet und geschlossen.

Die Anmeldung ist dein normaler GitHub-Login. Angenommen werden nur Anfragen vom Eigentümer des Repositorys, fremde werden
geschlossen. Der Wettkampf wird vorher beim DLV geprüft; stimmt etwas nicht, bleibt alles, wie es ist.

**Andere Wege:** *Actions → Wettkampf einstellen → Run workflow* oder `einstellungen.json` direkt bearbeiten:

```json
{ "wettkampf": "https://ergebnisse.leichtathletik.de/Competitions/Details/21235", "design": "standard" }
```

Designs: `standard`, `standard-modern`, `kfvl-so`, `sg-weissig`, `dsc`, `dlv` (Vereine/Verbände auch mit `-modern`, `-hell`, `-geteilt`).

**Kein Wettkampf anzeigen** (z. B. in der Saisonpause): auf der Einstellungsseite *Kein Wettkampf* ankreuzen (`"wettkampf": ""`).
Die Seite zeigt dann das Stadionbild, beim DLV wird nichts abgefragt, es kommen keine Discord-Nachrichten und die Schleife
ruht, bis wieder ein Wettkampf eingetragen wird. Die Teilnehmerdaten des letzten Wettkampfs verschwinden dabei von der Seite
und aus den Zwischenständen bei GitHub.

14 Tage nach dem letzten Wettkampftag passiert das von selbst (stündlicher Reserve-Start, Job `beenden`; dazu kommt eine
Nachricht in Discord). Bei einem älteren Wettkampf zählen die Tage ab dem Einstellen – dafür trägt der Workflow `seit` in
`einstellungen.json` ein. Die Frist steht in `abholen.py` (`ZEIGEN_TAGE`) und in `datenschutz.html`.

## Automatischer Betrieb

Der Workflow startet sich nach jedem Durchlauf selbst neu. Die Pause richtet sich nach dem Wettkampf:

| Betriebsart | Wann | Durchläufe |
|---|---|---|
| **ruhe** | vor dem Wettkampf, abends zwischen zwei Wettkampftagen | alle 30 Minuten (Meldungen aktuell halten) |
| **live** | am Wettkampftag ab 3 Std. vor dem ersten Wettbewerb | etwa alle 1–2 Minuten |
| **aus** | kein Wettkampf eingestellt | Schleife endet |
| **fertig** | alles seit einer Stunde offiziell oder Wettkampf vorbei (ab dem Tag danach) | Schleife endet |

- Mehrtägige Wettkämpfe: Alle Tage des Zeitplans werden gelesen (Reiter „Tag 1“, „Tag 2“ … beim DLV).
- Ausgefallene Wettbewerbe halten die Schleife nicht fest: Eine Liste, die 3 Stunden nach ihrer geplanten Startzeit
  noch keine Ergebnisse hat, zählt als ausgefallen – sobald beim Wettkampf seit einer Stunde nichts mehr live ist oder
  neu offiziell wurde. Bei Verspätungen bleibt die Seite also live.
- Listen **mit** Ergebnissen, die noch nicht offiziell sind (z. B. abends gesammelt freigegeben), bleiben offen: Nach dem
  Wettkampftag endet zwar die Schleife, der stündliche Start sieht aber noch bis zu 2 Tage lang nach und holt sie ab.
- Ist beim DLV noch kein Zeitplan veröffentlicht, wartet die Seite in Ruhe (alle 30 Minuten) und meldet das einmal als Auffälligkeit.
- Es werden nur Listen neu geholt, deren Status sich im Zeitplan geändert hat (z. B. „offiziell“);
  laufende Wettbewerbe zusätzlich alle 10 Minuten, fertige alle 30 Minuten.
- Veröffentlicht wird nur bei Änderungen – am Wettkampftag zusätzlich alle 9 Minuten ein Lebenszeichen.
  Bleibt es länger als 15 Minuten aus, zeigt die Seite einen Hinweis.
- Falls die Schleife doch abreißt: *Actions → Ergebnisse aktualisieren → Run workflow*
  (stündlich versucht GitHub das auch selbst, leider unzuverlässig). Ist beim eingestellten Wettkampf nichts mehr zu
  erwarten (alles offiziell), endet dieser stündliche Start sofort, ohne den DLV abzufragen.
- Ganz anhalten: *Actions → Ergebnisse aktualisieren → ⋯ → Disable workflow*.
- Unvollständiger Zeitplan beim DLV: Fehlen plötzlich viele Wettbewerbe (mindestens 5 und mehr als 30 %, oder alle
  Mehrkämpfe), bleibt der letzte Stand stehen. Ändert sich das 20 Minuten lang nicht (in „ruhe“ 1 Stunde), wird es
  übernommen und in Discord gemeldet. Einzelne gelöschte Wettbewerbe werden sofort übernommen.
- **Saisonpause:** GitHub schaltet Workflows mit Zeitplan („Ergebnisse aktualisieren“ und „Selbsttest“) nach 60 Tagen
  ohne Aktivität im Repository ab – und zwar ganz, sie starten dann auch nicht mehr durch einen Commit oder von Hand.
  *Wettkampf einstellen* (auch über die Einstellungsseite) schaltet beide wieder ein. Wer `einstellungen.json` direkt
  bearbeitet, klickt unter *Actions* bei beiden Workflows auf *Enable workflow*. Solange ein Wettkampf eingestellt ist, setzt
  die Schleife die Frist für „Ergebnisse aktualisieren“ selbst zurück.
- Kosten: Während der Pausen wartet ein GitHub-Rechner (in „ruhe“ bis zu 30 Minuten am Stück). Für öffentliche
  Repositories ist das kostenlos; in einem privaten Repository würde es das Freikontingent an Actions-Minuten schnell
  aufbrauchen.

## Benachrichtigungen in Discord

Bei Problemen schickt GitHub eine Nachricht in einen Discord-Kanal – jeweils nur beim Wechsel, nicht bei jedem Durchlauf:

- 🔴 Problem bei der Aktualisierung (DLV-Seite nicht erreichbar, Veröffentlichung gestört) – 🟢 läuft wieder
- 🔴 Automatische Aktualisierung gestoppt (Neustart von Hand nötig)
- 🟠 Auffällige Daten (z. B. offizielle Listen ohne erkannte Ergebnisse) – 🟢 wieder unauffällig
- 🔴 Selbsttest fehlgeschlagen (wöchentlich und bei Änderungen am Abholskript) – mit Ursache:
  *Fehler im Abholskript* (gespeicherte DLV-Seiten werden falsch gelesen) oder *DLV-Seiten geändert*
  (nur die aktuellen Seiten weichen ab)

Dazu Info-Nachrichten im Wettkampfablauf (jeweils nur einmal):

- ℹ️ *jetzt live* – Live-Modus gestartet, mit Uhrzeit des ersten Wettbewerbs
- ℹ️ *erste Ergebnisse online* – einmal je Wettkampftag
- 🟢 *Wettkampftag beendet* / *Wettkampf beendet* – mit Zusammenfassung und den ersten drei im Medaillenspiegel

**Einrichten (einmalig):**

1. Discord: *Servereinstellungen → Integrationen → Webhooks → Neuer Webhook*, Kanal wählen, *Webhook-URL kopieren*.
2. GitHub: *Settings → Secrets and variables → Actions → New repository secret*, Name `DISCORD_WEBHOOK`, Wert: die kopierte URL.
3. Prüfen: *Actions → Selbsttest → Run workflow*, Haken bei „Nur eine Testnachricht …“ setzen.

Ohne das Secret läuft alles wie bisher, nur ohne Nachrichten.

## Medaillen bei mehreren Runden

- Gibt es ein Finale, vergibt nur das Finale Medaillen – auch wenn die Runde davor „Zeitläufe“ heißt.
- Findet das Finale nicht statt, zählt die letzte Runde davor (Vorlauf, Zeitläufe, Halbfinale). Als ausgefallen gilt es
  ohne Ergebnisse 3 Stunden nach der geplanten Startzeit, sobald beim Wettkampf seit einer Stunde nichts mehr live ist
  oder neu offiziell wurde – spätestens am Tag nach dem Wettkampf. Kommen doch noch Ergebnisse, zählt wieder das Finale.
- Wird das Finale aus dem Zeitplan gelöscht, zählt die letzte Runde davor nach gut 5 Minuten (am Wettkampftag).
- Stand das Finale nie im Zeitplan, zählt die letzte Runde, sobald alles andere erledigt ist.

## Impressum und Datenschutz

`impressum.html` (mit Quelle und Haftungshinweis) und `datenschutz.html` sind unten auf jeder Seite verlinkt. Name und Anschrift
stehen bewusst nicht im Repository, sondern werden beim Veröffentlichen auf beiden Seiten eingesetzt:

1. *Settings → Secrets and variables → Actions → New repository secret*, Name `IMPRESSUM`, eine Angabe je Zeile
   (Name, Straße, PLZ und Ort, E-Mail).
2. *Actions → Ergebnisse aktualisieren → Run workflow*.

Fehlt das Secret, steht im Impressum nur ein Platzhalter, und der Workflow zeigt eine Warnung. Ändert sich etwas daran, welche
Daten die Seite speichert oder woher sie Inhalte lädt, muss `datenschutz.html` angepasst werden.

Wird nach dem Wettkampf im Portal des DLV noch etwas berichtigt oder gelöscht, holt die Seite das nicht mehr von selbst ab:
dann einmal *Actions → Ergebnisse aktualisieren → Run workflow*.

**Einzelne Personen ausblenden:** Möchte jemand nicht auf der Seite stehen, kommt der Name in das Secret `AUSBLENDEN`
(gleiche Stelle wie `IMPRESSUM`), eine Person je Zeile. Bei Namensgleichheit den Jahrgang dazuschreiben:

```
Max Mustermann
Erika Beispiel 2012
```

- Statt des Namens steht dann „Name ausgeblendet“, ohne Jahrgang, Startnummer und Meldeleistung, auch in Staffeln. Verein, Platz
  und Ergebnis bleiben, damit Reihenfolge und Medaillenspiegel stimmen. Im Portal des DLV ändert sich nichts.
- Am Wettkampftag wirkt es beim nächsten Durchlauf, sonst *Actions → Ergebnisse aktualisieren → Run workflow*.
- Reihenfolge, Groß- und Kleinschreibung, Umlaute und Bindestriche sind egal, alle Vor- und Nachnamen müssen aber dastehen wie
  beim DLV. Ob es gepasst hat, zeigt das Protokoll im Schritt *Ergebnisse abholen*, zum Beispiel
  `Ausblenden: Zeile 1 5-mal gefunden, Zeile 2 nicht gefunden`.
- GitHub zeigt den Inhalt eines Secrets nicht mehr an. Zum Ändern wird die ganze Liste neu eingetragen – also auch selbst aufheben.

**Teilnehmerdaten bei GitHub:** Damit nicht jedes Mal alles neu geholt werden muss, merkt sich der Workflow einen Zwischenstand
(*Actions → Caches*, `zustand-…`). Nach jedem Durchlauf löscht `aufraeumen.py` alle älteren und die Veröffentlichungspakete. Nach
einem Wechsel bleibt also nur der neue Wettkampf, bei *Kein Wettkampf* gar nichts. Klappt das Löschen nicht und folgt kein
weiterer Durchlauf, kommt eine Nachricht in Discord. In Protokollen und Discord stehen nur Wettkampfnamen, Disziplinen, Vereine
und Anzahlen, keine Personen.

## Mehrkämpfe

Bei Mehrkämpfen (Drei-, Vier-, Fünfkampf …) zählt für den Medaillenspiegel die **Gesamtwertung** (Punkte).
Die Einzeldisziplinen erscheinen bei Ergebnissen, Meldungen und im Zeitplan wie normale Disziplinen –
nur im Medaillenspiegel zählen sie nicht. Weil die DLV-Seite bei Mehrkämpfen keine Uhrzeit für „offiziell“
angibt, gilt dort der Zeitpunkt, zu dem die Liste zum ersten Mal als offiziell abgeholt wurde.

## Seite

- `#medaillen`, `#ergebnisse`, `#meldungen`, `#zeitplan` – die vier Reiter
- Zeitplan: nach Tagen, mit Status (Angesetzt, Startliste, Live!, Offiziell …) und Sprung zu Ergebnissen/Meldungen
- Doppelklick auf einen Reiter öffnet ihn im Vollbild (Esc beendet)
- Meldungen: sobald die Startliste offiziell ist, wird sie statt der Meldeliste gezeigt (mit Lauf und Bahn/Position)
- Wind (Freiluft): bei Läufen der Wind des jeweiligen Laufs, bei Sprüngen der des besten Versuchs
- Die Filter stehen in der Adresse, z. B. `#ergebnisse?klasse=M11&verein=…` – so bleibt die Auswahl (auch die Namenssuche)
  beim Neuladen erhalten
- Beamer: QR-Code zur Seite („Ergebnisse aufs Handy“); abschaltbar mit `beamerQr: false`
- Klick auf einen Namen zeigt alle Ergebnisse bzw. Meldungen dieser Person (Zusätze wie „[GK]“ stehen klein dahinter
  und stören die Suche nicht); Plätze ohne Zahl wie „aW“ (außer Wertung) werden so angezeigt
- Staffeln: Mehrere Staffeln eines Vereins („LSV Pirna I“, „LSV Pirna II“) zählen im Medaillenspiegel für den Verein
- `#beamer` – Vollbild-Ansicht für die Halle: Medaillenspiegel und neueste Ergebnisse im Wechsel
  (Doppelklick = Vollbild, Esc = zurück)
- Die Seite fragt jede Minute nur eine kleine Datei (`daten/version.json`) ab und lädt die Ergebnisse nur bei Änderungen.

## Als App (PWA)

Die Seite lässt sich als App installieren – ohne App-Store, auf Android und iPhone:

- **Android (Chrome):** unten auf der Seite „📲 Als App installieren“ (oder Menü ⋮ → „App installieren“)
- **iPhone (Safari):** „Teilen“ → „Zum Home-Bildschirm“

Die App startet ohne Adressleiste mit eigenem Symbol („LA Live“). Ohne Netz zeigt sie den zuletzt geladenen Stand
mit dem Hinweis „Offline“ und aktualisiert sich, sobald wieder Netz da ist.
Dateien: `manifest.webmanifest`, `sw.js` (Offline-Speicher), `icons/`.

## Designs

Das Standard-Design wird auf der Einstellungsseite festgelegt (siehe oben). Über die Adresse lässt sich trotzdem jedes Design aufrufen – praktisch zum Einbetten auf Vereins-/Verbandsseiten:

| Design | Adresse |
|---|---|
| Standard | `https://live.tk-dd.de/?design=standard` |
| Standard modern | `https://live.tk-dd.de/?design=standard-modern` |
| KFVL Sächsische Schweiz-Osterzgebirge | `https://live.tk-dd.de/?design=kfvl-so` |
| SG Freital-Weißig 1861 | `https://live.tk-dd.de/?design=sg-weissig` |
| Dresdner Sportclub 1898 | `https://live.tk-dd.de/?design=dsc` |
| Deutscher Leichtathletik-Verband | `https://live.tk-dd.de/?design=dlv` |

Für jeden Verein bzw. Verband gibt es zusätzlich drei Varianten – einfach `-modern`, `-hell` oder `-geteilt` anhängen
(als Einstellung oder in der Adresse, z. B. `?design=dsc-hell`):

| Variante | Aussehen |
|---|---|
| *(ohne Zusatz)* | wie bisher |
| `-modern` | farbiger Kopf mit Verlauf, Logo frei (Wappen von DSC, SG Weißig) bzw. weiß (DLV, KFVL); Reiter als Schalter, Karten mit Schatten |
| `-hell` | weißer Kopf mit Farbkante unten, Logo in Originalfarben, sonst wie `-modern` |
| `-geteilt` | links weiße Logofläche mit schräger Kante, rechts die Farbfläche, sonst wie `-modern` |

Das Standard-Design hat kein Logo, deshalb gibt es dort nur `-modern`: blauer Kopf mit Laufbahn und goldener Kante wie das
App-Symbol. Wie das klassische Standard-Design folgt es dem Dunkelmodus des Geräts, der Beamer ist immer dunkel.

Auch mit Reiter, z. B. `?design=kfvl-so#beamer`.

**Neues Design hinzufügen:** Logo nach `designs/<name>/logo.png` legen, in `index.html` im `<style>` einen Block
`:root[data-design="<name>"]{...}` mit den Farben anlegen (Vorlage: `kfvl-so`), in `DESIGNS` Logo, Name und Link eintragen
und den Namen in `settings.html` (`BASIS`) und `einstellen.yml` (`options`) ergänzen – der Selbsttest prüft das.
Eigene Schriften bitte nicht von Google Fonts einbinden (überträgt die IP-Adressen der Besucher an Google), sondern
wie bei `dlv` und `dsc` als `.woff2` nach `designs/<name>/schrift/` legen (mit `schrift.css` und Lizenzdatei).

## Einstellungen

- Oben in `index.html` im Block `CONFIG`: Wertung nach Verein oder Landesverband (gilt auch für die Discord-Zusammenfassung), Wartezeit nach „offiziell“ (5 Min.),
  Abfrageintervall, Hinweis bei veralteten Daten, Beamer-Wechselzeit.
- Oben in `.github/workflows/aktualisieren.yml`: Pausen (`PAUSE_LIVE`, `PAUSE_RUHE`) und Lebenszeichen.

## Dateien

- `abholen.py` – holt und bereitet die Daten auf (`python abholen.py <ID> <ordner> --zustand zustand.json --modus modus.json`).
  Nach einer Änderung am Datenformat dort `FORMAT` hochzählen – dann werden beim nächsten Lauf alle Listen sofort neu geholt.
- `index.html` – die Seite
- `settings.html`, `einstellen.py`, `einstellungen.json`, `.github/workflows/einstellen.yml` – Wettkampf und Design einstellen
- `impressum.html`, `datenschutz.html` – beides getrennt; `rechtliches.py` setzt dort Name und Anschrift ein
- `robots.txt` – Teilnehmerdaten nicht in Suchmaschinen
- `beispiel.json` – erfundene Daten für die Design-Vorschau (`?beispiel=1`)
- `bilder/` – Bild für die Seite ohne Wettkampf (Wimmelbild „leeres Stadion“ mit Anzeigetafel und Fundstücken)
- `designs/` – Logos und Schriften der Designs (Barlow und PT Sans, SIL Open Font License)
- `.github/workflows/aktualisieren.yml` – der automatische Betrieb
- `.github/workflows/selbsttest.yml`, `tests/` – Selbsttest mit bekannten Wettkämpfen (Ergebnisse, Meldungen, Startlisten, Wind, Mehrkampf):
  - `tests/einheiten.py` – Einzeltests der Logik (Betriebsart, Nachrichten, Staffeln …)
  - `tests/pruefen.py --offline` – liest gespeicherte DLV-Seiten (`tests/html/`, aufgenommen mit `tests/aufnehmen.py`;
    Namen und Jahrgänge der Teilnehmer sind erfunden)
  - `tests/pruefen.py` – dieselben Wettkämpfe live vom DLV (Frühwarnung bei Umbauten)
- `melden.py` – Nachrichten an Discord
- `aufraeumen.py` – löscht alte Zwischenstände und Veröffentlichungspakete bei GitHub
- `vendor/qrcode.js` – QR-Code-Erzeugung (qrcode-generator 1.4.4, MIT-Lizenz, Kazuhiko Arase)
