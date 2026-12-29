// LA Live – Offline-Speicher (Service Worker)
// Immer zuerst das Netz (die Daten sollen live sein); nur wenn das Netz weg ist, der zuletzt gespeicherte Stand.
// CACHE hochzählen, wenn sich die Liste der Grunddateien ändert.
const CACHE = 'la-live-v6';
const GRUND = ['./', 'index.html', 'manifest.webmanifest', 'vendor/qrcode.js',
               'icons/icon-192.png', 'icons/favicon-32.png', 'icons/apple-touch-icon.png'];
const START = new URL('./', self.location).href;

// Antworten aus dem Speicher markieren – die Seite zeigt dann "Offline – letzter Stand"
function ausSpeicher(r) {
  const kopf = new Headers(r.headers);
  kopf.set('X-Aus-Speicher', '1');
  return new Response(r.body, { status: r.status, statusText: r.statusText, headers: kopf });
}

self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(GRUND)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', e => {
  e.waitUntil(caches.keys()
    .then(namen => Promise.all(namen.filter(n => n !== CACHE).map(n => caches.delete(n))))
    .then(() => self.clients.claim()));
});

self.addEventListener('fetch', e => {
  const req = e.request;
  const url = new URL(req.url);
  if (req.method !== 'GET' || url.origin !== self.location.origin) return;
  // Einstellungen, Impressum/Datenschutz: nie speichern (sonst lägen sie offline an der Stelle der Startseite)
  if (/\/(settings|impressum|datenschutz)(\.html)?$/.test(url.pathname) || url.pathname.endsWith('/einstellungen.json')) return;
  // gespeichert wird ohne ?t=/?v= – so gibt es je Datei genau einen "letzten Stand"
  url.search = '';
  const schluessel = req.mode === 'navigate' ? START : url.href;
  const netz = fetch(req);
  // Speichern mit waitUntil: der Browser beendet den Worker erst, wenn der neue Stand gespeichert ist
  e.waitUntil(netz
    .then(antwort => {
      if (!antwort.ok) return;
      const kopie = antwort.clone();
      return caches.open(CACHE).then(c => c.put(schluessel, kopie));
    })
    .catch(() => {}));
  e.respondWith(netz.catch(() => caches.match(schluessel)
    .then(r => r || (req.mode === 'navigate' ? caches.match(START) : undefined))
    .then(r => r ? ausSpeicher(r) : Response.error())));
});
