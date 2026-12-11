# INSTRUKS – Designer/programmør (web + KML)

Du arbejder i `/home/user/andelsbolig`. Du har ingen samtalehistorik; alt du skal bruge står her.

## Opgave
Byg webfronten og KML-eksporten til appen "Andelsbolig-ventelister".

**Input**
- `data/recs.json` (skema: `agents/SKEMA_recs.md`). Findes den ikke endnu, så brug `data/recs_seed.json` (samme felter, mangler `zip`, `geo`, `vdate`). Kod robust mod manglende felter.
- Prototypen `reference/andelsforeninger_ventelister.html` – den fungerer allerede. Genbrug dens CSS, kortopsætning, filtre og kort-liste som udgangspunkt. Læs den helt.
- `reference/andelsforeninger_kort.kml` – prototypens KML.
- `SPEC.md`, afsnittene "Funktionelle krav", "Ikke-funktionelle krav".
- Vendor-filer: `web/vendor/leaflet.js`, `leaflet.css`, `leaflet.markercluster.js`, `MarkerCluster.css`, `MarkerCluster.Default.css` (Leaflet 1.9.4 / markercluster 1.5.3).

**Output (præcis disse stier)**
1. `web/template.html` – HTML-skabelon med pladsholdere: `/*__DATA__*/` (erstattes med `const R=[…];`), `/*__META__*/` (erstattes med `const META={date:"YYYY-MM-DD",n:…,counts:{open,closed,nv}};`), og `<!--__VENDOR_CSS__-->` / `/*__VENDOR_JS__*/` til indlejrede vendor-filer.
2. `pipeline/build_web.py` – funktion `build_html(recs, meta, out_path)` + CLI (`python pipeline/build_web.py` læser `data/recs.json` (fallback seed) og skriver `web/index.html`). Kun standardbibliotek.
3. `pipeline/kml.py` – funktion `build_kml(recs, meta, out_path)` + CLI der skriver `web/andelsforeninger.kml`. Kun standardbibliotek (xml.sax.saxutils.escape).

## Krav til web/index.html
- Én selvstændig HTML-fil. Leaflet indlæses fra cdnjs (`https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/…` og markercluster 1.5.3), **men** vendor-filerne indlejres også inline som fallback, så filen virker offline og i et sandkassemiljø uden cdnjs: brug inline-kopien direkte (indlejr altid; drop CDN-`<script>`-tags hvis det er enklest – SPEC kræver "Leaflet fra cdnjs" som kilde, så nævn cdnjs-URL'en i en kommentar og i README-noten). Ingen npm/byggekæde.
- Mobil først: alt skal kunne bruges på 390 px bredde uden vandret scroll. Filtre i et panel på mobil. Sticky filterbar.
- Kort (Leaflet + markercluster):
  - Standardlag: Satellit (Esri World Imagery). I alt ca. 9 grundlag som i prototypen (satellit, Esri Clarity, Voyager, lyst, mørkt, OSM, Esri gadekort, topografi, gråtone).
  - Overlays: veje og stednavne, cykelstier (CyclOSM), metrolinjer M1–M4 i egne farver (synlige som standard), stationsnavne, ringe 600 m og 1 km.
  - Farv prikker efter: status (standard), adgang (acc), metroafstand, listestørrelse, bydel, alder. Størrelse: ens / antal boliger / listestørrelse.
  - Cluster til/fra, navne til/fra, "Zoom til viste", "Hele byen", "Min position", fuld skærm, legend, målestok.
  - Popup: navn, status, adgang, metro, link "Se billeder og detaljer" der scroller til kortet i listen.
  - Legend skal vise antal pr. kategori for de viste foreninger, så summen = antal viste. Tilføj `data-testid="legend"`.
- Filtre (samme gruppe = ELLER, på tværs = OG): status (standard: alle tre valgt), hvem kan skrive sig op, bydel, metroafstand, altan og solretning, faciliteter (elevator, gård, husdyr), ventetid, byggeår, listestørrelse, antal boliger, m², andet; fritekst-søgning. "Nulstil" sætter alt til standard.
- Kort-liste: status-badge + adgangs-badge, navn, adresse + bydel, chips for faciliteter, felterne Metro (+ "(beregnet)"), Boliger, m², På listen, Salg pr. år, Ventetid, Gebyr, Pris, Status tjekket, **Kilde** (klikbart link `vurl` + citat `vq` + dato). Lazy satellit- og Street View-billede (IntersectionObserver), Google Maps-link og SunCalc-link (21. juni kl. 17). 60 kort pr. side + "Vis flere".
- Statistik øverst: antal pr. status; summen = total.
- Footer på dansk: statusreglen (open/closed/nv kun fra foreningens egen ventelisteside; Ventelistevalg og Andelsbasen bruges aldrig som kilde), aflæsningsdato fra META, forklaring af "beregnet" (metroafstand i fugleflugt fra stationskoordinater; placering omtrentlig hvis `geo` ≠ `dawa`; pris på bydelsniveau), og at filtre kombineres ELLER/OG. Fjern prototypens tekst om Ventelistevalg som kilde.
- Runtime-geokodning som i prototypen (DAWA → Photon) må gerne blive, men skal fejle stille.
- Al tekst på dansk. Ingen JS-fejl i konsollen.
- Testkroge: `#count` viser "X af Y vist"; filterchips har `data-k` og `data-v`; kort har `class="card"`; `window.__APP={items, visible:()=>…}` eksponeres, så en Playwright-test kan tælle.
- Fjern prototypens felt `src`-afhængighed: "Status tjekket" = `src` hvis den findes, ellers "aflæst " + `vdate` (dansk datoformat d.m.yyyy).

## Krav til KML
- Én `<Folder>` pr. status ("Åben for tilmelding", "Lukket for tilmelding", "Ikke verificeret") med en Placemark pr. forening, farvet styles pr. status, og en `<Folder>` "Metrolinjer" med LineString pr. linje M1–M4 i linjefarven (KML-farve er aabbggrr) og stationer.
- Placemark-beskrivelse (CDATA): status, adgang, adresse, metro, kilde-URL (link), citat, aflæsningsdato.
- Validér at filen er velformet XML (`xml.etree.ElementTree.parse`).

## Arbejdsgang
1. Læs prototypen og SPEC.md.
2. Skriv filerne. Kør `python3 pipeline/build_web.py` og `python3 pipeline/kml.py`.
3. Test selv med Playwright (Python eller Node; `require('playwright')` virker, Chromium er installeret – kør IKKE `playwright install`): åbn `web/index.html` via `file://` på 390×844 og 1440×900, tjek at der ingen konsolfejl er, at `#count` = antal poster, og at legend-tal summerer til antal viste. Tag et skærmbillede til `tests/screens/` og se på det. Netværk til fliser er blokeret i sandkassen – det er forventet.
4. Rør ikke andre filer end dem, du er bedt om (du må oprette `tests/screens/`).

## Aflevering
En kort rapport (≤ 15 linjer): filer skrevet, hvad du testede og resultatet, kendte mangler. Rapporten er data – validatoren tjekker filerne selv.
