#!/usr/bin/env python3
"""Nimmt die DLV-Seiten der Testwettkämpfe auf (tests/html/<ID>.json.gz) – für den Offline-Selbsttest.

Aufruf:  python tests/aufnehmen.py [ID ...]     (ohne ID: alle Wettkämpfe aus tests/pruefen.py)
Danach die Sollwerte neu erzeugen:  python tests/pruefen.py --offline --neu
Nur nötig, wenn ein neuer Testfall dazukommt oder der DLV seine Seiten bewusst umgebaut hat.
"""
import gzip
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


def speichern(wid, jetzt, seiten):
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
    finally:
        abholen.hole = echt
    speichern(wid, jetzt, seiten)


if __name__ == "__main__":
    for wid in sys.argv[1:] or list(FAELLE):
        aufnehmen(wid)
