#!/usr/bin/env python3
"""Setzt Name und Anschrift in Impressum und Datenschutzhinweise der fertigen Seite ein.

Aufruf:  python rechtliches.py <Ordner der Seite>

Die Angaben kommen aus der Umgebungsvariable IMPRESSUM (GitHub: Repository-Secret) – so steht die Anschrift zwar auf der
Seite, aber nicht im öffentlichen Repository und seiner Historie. Eine Angabe je Zeile, z. B.:

    Max Mustermann
    Musterstraße 1
    01234 Musterstadt
    E-Mail: max@example.org

Fehlt das Secret, steht dort ein Platzhalter und der Workflow warnt.
"""
import html
import os
import re
import sys

MARKE = "<!-- IMPRESSUM -->"
OHNE = {"impressum.html": "Das Impressum ist noch nicht hinterlegt.", "datenschutz.html": "Betreiber dieser Seite."}   # ohne Secret


def zeile(z):
    """eine Zeile als HTML, E-Mail-Adressen anklickbar"""
    return re.sub(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", lambda m: '<a href="mailto:%s">%s</a>' % (m.group(0), m.group(0)), html.escape(z))


def einsetzen(seite, impressum, ohne):
    zeilen = [z.strip() for z in (impressum or "").replace("\r", "").split("\n") if z.strip()]
    return seite.replace(MARKE, "<br>\n      ".join(map(zeile, zeilen)) or ohne)


def main(ordner, impressum):
    for name, ohne in OHNE.items():
        pfad = os.path.join(ordner, name)
        with open(pfad, encoding="utf-8") as f:
            seite = f.read()
        with open(pfad, "w", encoding="utf-8") as f:
            f.write(einsetzen(seite, impressum, ohne))
    if (impressum or "").strip():
        print("Impressum eingesetzt.")
    else:
        print("::warning::Secret IMPRESSUM fehlt – die Seite erscheint ohne Impressum (siehe README).")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1], os.environ.get("IMPRESSUM", ""))
