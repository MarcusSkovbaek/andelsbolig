# Andelsbolig-ventelister

App, der viser andelsboligforeninger i København og på Frederiksberg på et kort med
ventelistestatus, metroafstand, faciliteter, filtre, kort-liste og KML-eksport.

- **Appen:** `web/index.html` – én statisk HTML-fil. Dobbeltklik for at åbne den i Safari, Chrome eller Edge.
  Leaflet 1.9.4 og markercluster 1.5.3 (fra cdnjs.cloudflare.com) er indlejret i filen, så liste,
  filtre og prikker virker offline. Satellitbilleder, Street View og adresseopslag kræver net.
- **Google Earth:** `web/andelsforeninger.kml` har én mappe pr. status og en mappe med metrolinjerne.
- **Data:** `data/recs.json` er det færdige datasæt (skema: `agents/SKEMA_recs.md`).

## Online og automatisk opdatering (2× dagligt)

Siden er én statisk HTML-fil og kan derfor ligge på enhver webserver uden backend.

- **GitHub Pages (anbefalet, https://marcusskovbaek.github.io/andelsbolig/):** `.github/workflows/opdater.yml` kører kl. ca. 05.17 og 16.17 (UTC 04.17/15.17) med en reservekørsel 2 timer senere, som kun opdaterer, hvis den planlagte kørsel er udeblevet,
  hver dag. Den kører unit-tests → `python run.py --update` → browsertest (Playwright) → gemmer de
  opdaterede data i repoet → udgiver `index.html` og KML-filen på GitHub Pages. Den kan også startes
  manuelt under *Actions → Opdater og udgiv → Run workflow* (vælg *full* for også at hente Andelsbasen).
  Engangsopsætning: læg projektet i et offentligt GitHub-repo og vælg *Settings → Pages → Source: GitHub Actions*.
  Der skal ingen hemmeligheder eller API-nøgler til.
- **claude.ai-artefakt:** samme fil kan udgives som artefakt. Dér blokerer indholdspolitikken eksterne billeder
  og opslag, så siden automatisk skifter til det indlejrede grundkort (se nedenfor), og adresseopslag springes over.

`python run.py --update` er den planlagte opdatering:

- `read → validate → build`. Venteliste-sider hentes igen, når den gemte kopi er over 10 timer gammel
  (`--max-age-hours`). Domænerne læses parallelt (12 tråde), men stadig højst 1 kald/s pr. domæne.
- `collect + match` (Andelsbasen og Waitly-sitemap) køres med, når de er over 7 dage gamle, eller med `--full`.
- En **midlertidig fejl** (netværk/proxy, HTTP 429 eller 5xx, robots.txt midlertidigt utilgængelig) ændrer aldrig en
  status: findes en tidligere vellykket aflæsning, bruges den med sin egen hentedato, så citat og dato passer sammen.
- Statusreglerne er deterministiske, så der kræves ingen sprogmodel. Manuelle afgørelser i `data/overrides.json`
  bevares. Ændrer en bekræftet status sig, kommer foreningen i `data/review_queue.json` ("ændret siden manuel bekræftelse").
- `data/update_state.json` gemmer tidspunkt og optælling før/efter. Siden viser "Sidst opdateret".

**Indlejret grundkort:** `web/vendor/basemap.json` (hav, søer, parker, veje og jernbaner fra OpenStreetMap,
© OpenStreetMap-bidragydere, ODbL) bygges ind i siden. Det vælges automatisk, når kortfliser ikke kan hentes.
Det laves igen med `scripts/make_basemap.py` (se filens docstring).

## Installation

Kræver kun Python 3.10+ og to pakker. Der er ingen npm eller byggekæde, og det virker på både macOS og Windows.

```bash
python3 -m pip install requests beautifulsoup4
```

På Windows skriver du `py` i stedet for `python3`.

## Genkørsel (opdatér data)

```bash
python3 run.py --all
```

`make update` gør det samme. Kør ét trin ad gangen:

```bash
python3 run.py --step collect
```

| Trin | Hvad | Skriver |
| --- | --- | --- |
| `collect` | Andelsbasen-lister og -detaljesider (kun til at finde foreninger og links) + Waitly-sitemap (postnr. 1000–2720) | `data/foreninger_raw.json`, `data/waitly_paths.txt` |
| `match` | Deterministisk navne-/adresse-matching og kandidat-URL'er | `data/foreninger.json`, `data/candidates.json` |
| `read` | Henter hver kandidatside og afskriver knapper, adresser, listetyper og sætninger. Afskriften indeholder ingen vurdering | `data/read/reads.json` |
| `validate` | Statusregel + tilknytningsregel (`pipeline/classify.py`) + manuelle afgørelser (`data/overrides.json`) | `data/validated.json`, `data/review_queue.json` |
| `build` | Fletter, beregner metroafstand og genererer HTML og KML | `data/recs.json`, `web/index.html`, `web/andelsforeninger.kml` |

Andre muligheder:

- `--limit N`: kør kun N foreninger (til test).
- `--from validate`: kør fra et bestemt trin og frem.
- `--refresh`: ignorér cachen.
- `--test`: kør unit-testene (inkl. browsertesten, hvis Playwright er installeret).
- `--update [--full]`: planlagt opdatering (se ovenfor).

Hentede sider caches i `data/cache/` med hentedato. De genbruges i 30 dage.

**Webetik:** robots.txt respekteres, og der sendes højst 1 forespørgsel pr. sekund pr. domæne. `app.waitly.dk` hentes aldrig, da den kun har signup-links. Der bruges ingen API-nøgler.

**Netværk:** Pipelinen skal kunne nå waitly.eu, andelsbasen.dk og foreningernes egne domæner.
Hvis et domæne er blokeret, bliver foreningen *Ikke verificeret*. Siden registreres som "kunne ikke hentes", og der gættes aldrig.

## Statusreglen

Status må **kun** komme fra teksten på den ventelisteside, appen linker til: Waitly eller foreningens eller administratorens side.
Ventelistevalg og Andelsbasen bruges aldrig som kilde.

1. **Lukket for tilmelding** (`closed`): siden skriver udtrykkeligt, at listen er lukket, fyldt eller ikke mulig at skrive sig op på.
2. **Åben for tilmelding** (`open`): siden skriver, at listen er åben, eller har en aktiv tilmeldingsknap.
   Det kan være Waitlys "Tilmeld dig listen" med et `app.waitly.dk/signup`-link, "Start opskrivning" eller "Tilmeld dig nu".
   Det gælder også lister kun for beboere eller indstillede. Det vises i feltet *Hvem kan skrive sig op* (`acc`).
3. **Ikke verificeret** (`nv`): alt andet. Det dækker "opskrivning sker ikke via Waitly", sider der ikke kan hentes, sider uden statustekst og sider, der ikke sikkert hører til foreningen.

Disse vendinger tæller ikke som status:

- Generelle vendinger ("spørg, om listen er åben", "nogle foreninger har lukket", "åben hus", "gården er åben ud til …").
- Knapper til nyhedsbrev, vejledning og login.

En tidsbegrænset opskrivning ("kun i december") er kun åben i perioden. Den tjekkes mod aflæsningsdatoen.

**Tilknytning:** siden skal høre til foreningen. Mindst én af disse skal være opfyldt:

- (A) Gadenavnet findes i foreningens navn eller adresse, og husnummeret ligger inden for foreningens interval.
- (B) Waitly-navnet svarer præcist til foreningens navn inkl. tal. Waitly viser ofte bestyrelsens kontaktadresse, og det noteres.
- (C) Det er foreningens eget domæne, eller en administratorside, hvor et led i værtsnavnet eller stien svarer *præcist* til navnet (uden A/B-præfiks). En delstreng tæller ikke: "A/B Strand" knyttes ikke til abstrandbo.dk. Tal i domænet skal passe til foreningens husnumre.

Siden afvises, hvis postnummeret ikke passer til bydelen, eller hvis den viser samme gade med et andet husnummer.

**Sporbarhed:** hver `open`/`closed` har `vurl` (kilde-URL), `vq` (citat ≤ 110 tegn) og `vdate` (aflæsningsdato).
Manuelle afgørelser står med begrundelse i `data/overrides.json`: `set` (status sat manuelt ud fra kildesiden, fx når Waitly-knappen og foreningens egen side er uenige), `reject_url`/`accept_url` (tilknytning), `acc` (adgang) og `confirm` (status gennemgået og bekræftet; ændrer den sig ved en senere kørsel, kommer foreningen i `data/review_queue.json` igen).

**Uenige kilder:** Er Waitly-knappen aktiv, mens foreningens egen side udtrykkeligt skriver, at listen er lukket, bliver status *Ikke verificeret* (konflikt), indtil validatoren har afgjort sagen i `overrides.json`.

**Nye foreninger fra Andelsbasen** tilføjes kun, hvis de ikke er dubletter (samme navn, samme gade+nr. eller næsten samme navn på samme gade), og kun hvis de er andelsboligforeninger (ikke E/F, gårdlaug, garageudlejning). Er Andelsbasens adresse en administrators kontor, bruges gaden i navnet, og det noteres.

## Mapper

```
run.py, Makefile        kør pipelinen
pipeline/               common (hentning/cache), collect, match, read, classify, validate, build, build_web, kml
agents/                 instruksfiler og skemaer til underagenter (kontrakter)
data/                   JSON pr. trin, cache, overrides.json
web/                    template.html, vendor/ (Leaflet), index.html, andelsforeninger.kml
tests/                  unit-tests (classify, udtræk) og Playwright-test (test_web.py)
reference/              prototypen
```

## Kendte begrænsninger

- **Koordinater:** DAWA kræver nu en nøgle (svarer 401), så pipelinen bruger prototypens koordinater og interpolation pr. gade for nye foreninger. Browseren forsøger at forfine placeringer ved åbning (DAWA, ellers Photon) og gemmer resultatet lokalt. Nogle nye foreninger har kun administratorens adresse i Andelsbasen; det står i noten, og placeringen er usikker.
- **Kortfliser, satellit og Street View** kræver net. Liste, filtre, prikker, metrolinjer og det indlejrede grundkort virker offline. Som claude.ai-artefakt vises hverken satellit eller Street View (eksterne billeder er blokeret).
- **Første automatiske kørsel på GitHub** har ingen gemte sider. En midlertidig fejl på en side kan da give `nv` for den forening én gang. Fra anden kørsel genbruges den seneste vellykkede aflæsning.
- **Status `nv`** er det forsigtige udfald: siden findes ikke, kan ikke hentes (robots.txt), siger intet om status, kan ikke knyttes sikkert til foreningen, eller kilderne er uenige.
- **Waitly-knap mod foreningens egen side:** når de er uenige, afgør validatoren sagen manuelt i `data/overrides.json` (fx Borups Plads, Jæger, Lyøvej/Sprogøvej).
- **Nye foreninger** fra Andelsbasen får id ≥ 1000 i alfabetisk rækkefølge; tilføjes der senere en ny forening, kan disse id'er rykke.
