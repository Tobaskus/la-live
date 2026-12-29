#!/usr/bin/env python3
"""Setzt das Impressum in die fertige Seite ein.

Aufruf:  python rechtliches.py <Ordner der Seite>

Die Angaben kommen aus der Umgebungsvariable IMPRESSUM (GitHub: Repository-Secret) – so steht die Anschrift zwar auf der
Seite, aber nicht im öffentlichen Repository und seiner Historie. Eine Angabe je Zeile, z. B.:

    Max Mustermann
    Musterstraße 1
    01234 Musterstadt
    E-Mail: max@example.org

Fehlt das Secret, erscheint die Seite ohne Impressum und der Workflow warnt.
"""
import html
import os
import re
import sys

MARKE = re.compile(r"[ \t]*<!-- IMPRESSUM .*?-->\n", re.S)
VERANTWORTLICH = "    <!-- VERANTWORTLICH -->\n"
LINK_ALT, LINK_NEU = ">Datenschutz</a>", ">Impressum und Datenschutz</a>"


def zeile(z):
    """eine Zeile als HTML, E-Mail-Adressen anklickbar"""
    return re.sub(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", lambda m: '<a href="mailto:%s">%s</a>' % (m.group(0), m.group(0)), html.escape(z))


def einsetzen(seite, impressum):
    zeilen = [z.strip() for z in (impressum or "").replace("\r", "").split("\n") if z.strip()]
    if not zeilen:
        return MARKE.sub("", seite).replace(VERANTWORTLICH, "    <p>Betreiber dieser Seite.</p>\n")
    block = ('  <section id="impressum">\n    <h2>Impressum</h2>\n    <p>%s</p>\n  </section>\n' % "<br>\n      ".join(map(zeile, zeilen)))
    seite = MARKE.sub(lambda m: block, seite)
    seite = seite.replace(VERANTWORTLICH, '    <p>Verantwortlich ist die im <a href="#impressum">Impressum</a> genannte Stelle.</p>\n')
    return seite.replace("<title>LA Live – Datenschutz<", "<title>LA Live – Impressum und Datenschutz<") \
                .replace('<h1 id="titel">Datenschutz<', '<h1 id="titel">Impressum und Datenschutz<')


def main(ordner, impressum):
    def aendern(name, wie):
        pfad = os.path.join(ordner, name)
        with open(pfad, encoding="utf-8") as f:
            alt = f.read()
        with open(pfad, "w", encoding="utf-8") as f:
            f.write(wie(alt))

    aendern("rechtliches.html", lambda s: einsetzen(s, impressum))
    if (impressum or "").strip():
        for name in ("index.html", "settings.html"):
            aendern(name, lambda s: s.replace(LINK_ALT, LINK_NEU))
        print("Impressum eingesetzt.")
    else:
        print("::warning::Secret IMPRESSUM fehlt – die Seite erscheint ohne Impressum (siehe README).")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1], os.environ.get("IMPRESSUM", ""))
