#!/usr/bin/env python3
"""Nimmt die DLV-Seiten der Testwettkämpfe auf (tests/html/<ID>.json.gz) – für den Offline-Selbsttest.

Aufruf:  python tests/aufnehmen.py [ID ...]     (ohne ID: alle Wettkämpfe aus tests/pruefen.py)
Danach die Sollwerte neu erzeugen:  python tests/pruefen.py --offline --neu
Namen und Jahrgänge der Teilnehmer werden dabei durch erfundene ersetzt – echte gehören nicht ins Repository.
Nur nötig, wenn ein neuer Testfall dazukommt oder der DLV seine Seiten bewusst umgebaut hat.
"""
import gzip
import html
import json
import os
import re
import sys
import tempfile
import time

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HIER))
import abholen  # noqa: E402
from pruefen import FAELLE  # noqa: E402

# Teile, die die Parser nicht lesen (Menü, Skripte, Kopf, Fuß) – spart drei Viertel des Platzes.
# Geprüft: die aufbereiteten Daten sind mit und ohne diese Teile identisch.
WEG = re.compile(r"<script\b.*?</script>|<style\b.*?</style>|<head\b.*?</head>|<footer\b.*?</footer>|<nav\b.*?</nav>", re.S | re.I)


NACHNAMEN = ("Ahorn Birke Buche Eiche Erle Esche Fichte Ginster Hasel Holunder Kiefer Kornblume Lärche Lavendel Linde Lupine "
             "Mohn Nelke Pappel Primel Quitte Rotdorn Salbei Schlüsselblume Süßkirsche Tanne Ulme Veilchen Wacholder Weißdorn").split()
VORNAMEN = ("Alex Bente Chris Deniz Elia Finn Gerrit Helge Ida Jona Kim Luca Mika Nika Ole Pia Quinn Robin Sascha Toni "
            "Ulli Vera Wanja Xenia Yuna Zoe").split()
JAHRGANG = "2000"
SPALTE_NAME = re.compile(r'(<div class="col-2">\s*<div class="firstline">)(.*?)(</div>\s*<div class="secondline">)(.*?)(</div>)', re.S)
SPALTE_JG = re.compile(r'(<div class="col-3">\s*<div class="firstline">[^<]*</div>\s*<div class="secondline">\s*)\d{4}(\s*</div>)')
MITGLIED = re.compile(r"([^;,()]+),\s*([^;,()]+?)\s*\(\d{4}\)")


def anonymisieren(seiten, personen):
    """Namen und Jahrgänge durch erfundene ersetzen – dieselbe Person heißt auf allen Seiten gleich, sonst prüften die
    Tests nicht mehr, ob Meldung, Startliste und Ergebnis zusammenpassen. personen: Namen der Einzelstarter ("Nachname
    Vorname", ohne Zusatz). Vereine und Leistungen bleiben. Bricht ab, falls danach noch ein echter Name vorkommt."""
    neu = {}

    def ersatz(name):
        name = " ".join(name.split())
        if name not in neu:
            n = len(neu)
            nach = NACHNAMEN[n % len(NACHNAMEN)]
            reihe = n // len(NACHNAMEN)
            if reihe >= len(VORNAMEN):   # viele Teilnehmer: Doppelnamen
                nach += "-" + NACHNAMEN[(n + reihe // len(VORNAMEN)) % len(NACHNAMEN)]
            neu[name] = "%s %s" % (nach, VORNAMEN[reihe % len(VORNAMEN)])
        return neu[name]

    def mitglied(m):
        nach, vor = ersatz(m.group(1).strip() + " " + m.group(2).strip()).split(" ")
        return "%s, %s (%s)" % (nach, vor, JAHRGANG)

    def mitglieder(liste):
        """'Muster, Max (2010); Mia M;' -> jeder Eintrag erfunden (manche stehen ohne Komma und Jahrgang da)"""
        if ";" not in liste:
            return MITGLIED.sub(mitglied, liste)
        teile = [t.strip() for t in liste.split(";")]
        return "; ".join((MITGLIED.sub(mitglied, t) if MITGLIED.fullmatch(t) else ersatz(t)) if t else "" for t in teile).rstrip(" ")

    def spalte(m):
        erste, zweite = abholen.text(m.group(2)), abholen.text(m.group(4))
        zusatz = abholen.ZUSATZ.match(erste)
        name = zusatz.group(1) if zusatz else erste
        if name in personen:
            erste = ersatz(name) + (" [%s]" % zusatz.group(2) if zusatz else "")
        return m.group(1) + html.escape(erste) + m.group(3) + html.escape(mitglieder(zweite)) + m.group(5)

    fertig = {}
    for url, h in sorted(seiten.items()):   # feste Reihenfolge: gleiche Seiten ergeben gleiche Namen
        if "/Resultoverview/" in url:   # gelesen wird nur das Klassenmenü
            menue = re.search(r'id="EventMenuHeader".*?</ul>', h, re.S)
            fertig[url] = "<ul %s" % menue.group(0) if menue else ""
            continue
        h = re.sub(r'\sdata-id="[^"]*"', "", h)   # Kennungen einzelner Teilnehmer
        fertig[url] = SPALTE_JG.sub(r"\g<1>%s\g<2>" % JAHRGANG, SPALTE_NAME.sub(spalte, h))
    for url, h in fertig.items():
        t = abholen.text(h)
        rest = [n for n in neu if n not in neu.values() and re.search(r"(?<!\w)%s(?!\w)" % re.escape(n), t.replace(",", ""))]
        if rest or re.search(r"\((?:19|20)(?!00\))\d\d\)", t):
            sys.exit("Noch echte Personendaten in %s (%d Namen) – nicht gespeichert." % (url, len(rest)))
    return fertig


def personen_aus(daten):
    """Namen aller Einzelstarter aus ergebnisse.json"""
    return {e["name"] for w in daten["wettbewerbe"]
            for liste in (*w["klassen"].values(), w.get("gesamt") or [], w["meldungen"], w.get("startliste") or [])
            for e in liste if not e["team"]}


def speichern(wid, jetzt, seiten, personen):
    seiten = anonymisieren(seiten, personen)
    pfad = os.path.join(HIER, "html", "%s.json.gz" % wid)
    with gzip.open(pfad, "wt", encoding="utf-8", compresslevel=9) as f:
        json.dump({"aufgenommen": jetzt, "seiten": {u: WEG.sub("", h) for u, h in seiten.items()}},
                  f, ensure_ascii=False, sort_keys=True)
    print("%s: %d Seiten, %d kB -> %s" % (wid, len(seiten), os.path.getsize(pfad) // 1024, pfad))


def aufnehmen(wid):
    seiten = {}
    echt = abholen.hole

    def hole(url, versuche=3):
        seiten[url] = echt(url, versuche)
        return seiten[url]

    abholen.hole = hole
    try:
        jetzt = int(time.time())
        with tempfile.TemporaryDirectory() as tmp:
            abholen.main(wid, tmp, None, os.path.join(tmp, "modus.json"))
            with open(os.path.join(tmp, "ergebnisse.json"), encoding="utf-8") as f:
                personen = personen_aus(json.load(f))
    finally:
        abholen.hole = echt
    speichern(wid, jetzt, seiten, personen)


if __name__ == "__main__":
    for wid in sys.argv[1:] or list(FAELLE):
        aufnehmen(wid)
