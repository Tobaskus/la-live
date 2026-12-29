#!/usr/bin/env python3
"""Löscht bei GitHub alte Kopien der Wettkampfdaten (Namen, Jahrgänge, Ergebnisse), sobald sie nicht mehr gebraucht werden.

Aufruf (nur im Workflow "Ergebnisse aktualisieren", Job "weiter", mit dem Recht actions: write):  python3 aufraeumen.py

  Zwischenstände (Actions-Cache "zustand-<Lauf>-<Versuch>"): nur der neueste bleibt, ohne Wettkampf (MODUS=aus) keiner.
  Veröffentlichungspakete (Artefakt "github-pages"): nach dem Veröffentlichen unnötig, GitHub böte sie sonst noch einen
  Tag lang zum Herunterladen an. Die veröffentlichte Seite ist davon nicht betroffen.

Solange die Schleife läuft (MODUS live oder ruhe), darf das Aufräumen sie nicht aufhalten: ein Versuch je Anfrage, beim
ersten Fehler Schluss, und RESERVE Anfragen bleiben übrig. Versäumtes holt der nächste Durchlauf nach.

Umgebung: GH_TOKEN, MODUS, VEROEFFENTLICHT (Ergebnis des Jobs "veroeffentlichen") sowie GITHUB_REPOSITORY, GITHUB_RUN_ID,
GITHUB_RUN_ATTEMPT und GITHUB_API_URL (setzt GitHub). Rückgabewert 1, wenn etwas nicht gelöscht werden konnte.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime

ZWISCHENSTAND = re.compile(r"zustand-(\d+)-(\d+)")   # Schlüssel in aktualisieren.yml
PAKET = "github-pages"
PAKET_SCHONFRIST = 15 * 60   # Pakete anderer Läufe erst nach 15 Minuten löschen – sie könnten gerade veröffentlicht werden
RESERVE = 200                # GitHub erlaubt 1.000 Anfragen je Stunde; so viele bleiben für den Neustart der Schleife frei


def anfrage(methode, pfad, versuche=1):
    """Anfrage an die GitHub-Schnittstelle dieses Repositorys; liefert die Antwort (JSON) oder None.
    anfrage.uebrig: so viele Anfragen sind in dieser Stunde noch erlaubt"""
    req = urllib.request.Request(
        "%s/repos/%s/%s" % (os.environ.get("GITHUB_API_URL", "https://api.github.com"), os.environ["GITHUB_REPOSITORY"], pfad),
        method=methode, headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"], "Accept": "application/vnd.github+json",
                                 "User-Agent": "la-live"})
    for i in range(versuche):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                anfrage.uebrig = int(r.headers.get("X-RateLimit-Remaining") or RESERVE)
                inhalt = r.read()
                return json.loads(inhalt) if inhalt else None
        except Exception as e:  # noqa: BLE001
            if methode == "DELETE" and isinstance(e, urllib.error.HTTPError) and e.code == 404:
                return None   # schon weg
            if i == versuche - 1:
                raise
            time.sleep(5 * (i + 1))


def alle(api, pfad, feld, versuche):
    """alle Seiten einer Liste holen (höchstens 100 Einträge je Seite)"""
    liste, seite = [], 1
    while True:
        teil = api("GET", "%s&per_page=100&page=%d" % (pfad, seite), versuche)[feld]
        liste += teil
        if len(teil) < 100:
            return liste
        seite += 1


def alte_zwischenstaende(caches, lauf, modus):
    """Nummern der Zwischenstände, die weg können. lauf: (Lauf-ID, Versuch) des aktuellen Laufs.
    Neuere bleiben immer (ein späterer Lauf braucht sie). Fehlt der eigene – etwa weil das Speichern nicht geklappt hat –,
    bleibt mit Wettkampf alles liegen: Sonst wäre der letzte Stand verloren."""
    nummer = {c["id"]: tuple(map(int, ZWISCHENSTAND.fullmatch(c["key"]).groups()))
              for c in caches if ZWISCHENSTAND.fullmatch(c["key"])}
    if modus == "aus":
        return [i for i, n in nummer.items() if n <= lauf]
    if not any(n >= lauf for n in nummer.values()):
        return []
    return [i for i, n in nummer.items() if n < lauf]


def alte_pakete(artefakte, lauf_id, veroeffentlicht, jetzt):
    """Nummern der Veröffentlichungspakete, die weg können: ältere und das eigene, sobald es veröffentlicht ist
    (sonst ließe sich ein fehlgeschlagenes Veröffentlichen nicht mit "Re-run failed jobs" wiederholen)"""
    weg = []
    for p in artefakte:
        if p["name"] != PAKET or p.get("expired"):
            continue
        alter = jetzt - datetime.fromisoformat(p["created_at"].replace("Z", "+00:00")).timestamp()
        eigenes = (p.get("workflow_run") or {}).get("id") == lauf_id
        if veroeffentlicht == "success" if eigenes else alter > PAKET_SCHONFRIST:
            weg.append(p["id"])
    return weg


def main(api=anfrage, jetzt=None):
    lauf = (int(os.environ["GITHUB_RUN_ID"]), int(os.environ.get("GITHUB_RUN_ATTEMPT") or 1))
    modus, veroeffentlicht = os.environ.get("MODUS", ""), os.environ.get("VEROEFFENTLICHT", "")
    schleife, jetzt, fehler = modus in ("live", "ruhe"), jetzt or time.time(), 0
    versuche = 1 if schleife else 3
    for was, pfad, frage, feld, auswahl in (
            ("Zwischenstände", "actions/caches", "key=zustand-", "actions_caches",
             lambda liste: alte_zwischenstaende(liste, lauf, modus)),
            ("Veröffentlichungspakete", "actions/artifacts", "name=" + PAKET, "artifacts",
             lambda liste: alte_pakete(liste, lauf[0], veroeffentlicht, jetzt))):
        try:
            liste = alle(api, "%s?%s" % (pfad, frage), feld, versuche)
        except Exception as e:  # noqa: BLE001
            print("::warning::%s: Liste nicht lesbar (%s)" % (was, e))
            fehler += 1
            continue
        weg, geloescht = auswahl(liste), 0
        for nr in weg:
            if schleife and getattr(api, "uebrig", RESERVE) < RESERVE:
                print("Anfragelimit von GitHub fast erreicht – der Rest folgt beim nächsten Durchlauf.")
                break
            try:
                api("DELETE", "%s/%d" % (pfad, nr), versuche)
                geloescht += 1
            except Exception as e:  # noqa: BLE001
                print("::warning::%s: %d nicht gelöscht (%s)" % (was, nr, e))
                fehler += 1
                if schleife:
                    break
        print("%s: %d gefunden, %d von %d alten gelöscht" % (was, len(liste), geloescht, len(weg)))
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())
