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

- `waitly → validate → build`. Alle foreningssider på Waitly i København og Frederiksberg (sitemap,
  postnr. 1000–2720) hentes igen, når den gemte kopi er over 10 timer gammel (`--max-age-hours`), højst 1 kald/s.
- `collect + match + read` (Andelsbasen, kandidatsider og foreningernes egne sider – kun til at finde foreninger
  og hjemmesider, aldrig status) køres med, når de er over 7 dage gamle, eller med `--full`.
- En **midlertidig fejl** (netværk/proxy, HTTP 429 eller 5xx, robots.txt midlertidigt utilgængelig) ændrer aldrig en
  status: findes en tidligere vellykket aflæsning, bruges den med sin egen hentedato, så citat og dato passer sammen.
- Statusreglen er deterministisk, så der kræves ingen sprogmodel. Manuelle afgørelser om tilknytning i
  `data/overrides.json` bevares.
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
| `read` | Henter foreningernes egne sider (bruges kun til link til egen hjemmeside) | `data/read/reads.json` |
| `waitly` | Læser ALLE Waitly-foreningssider i Kbh./Frb. (indlejrede data: navn, adresser, enheder, ventelister med åben/lukket for tilmelding, knappen »Tilmeld dig listen«), knytter dem til foreningerne og tilføjer foreninger, der kun findes på Waitly | `data/waitly.json`, `data/waitly_match.json`, `data/foreninger_waitly.json` |
| `validate` | Status KUN fra Waitly (`pipeline/waitly.py: waitly_status`) + manuelle tilknytningsafgørelser (`data/overrides.json`) | `data/validated.json`, `data/review_queue.json` |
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
Kan en Waitly-side ikke hentes, bruges den seneste vellykkede aflæsning med sin egen dato; findes ingen, bliver foreningen *Ikke oplyst*. Der gættes aldrig.

## Statusreglen (kun Waitly)

Status må **kun** komme fra foreningens side på Waitly (`waitly.eu/da/foreninger/…`). Foreningernes egne sider,
administratorer, Ventelistevalg og Andelsbasen bruges aldrig som kilde. Waitly-siden indeholder strukturerede data
med hver venteliste og om den er åben for offentlig tilmelding; de aflæses direkte.

1. **Åben for tilmelding** (`open`): siden viser knappen »Tilmeld dig listen«, OG mindst én venteliste er åben for tilmelding.
2. **Lukket for tilmelding** (`closed`): foreningen har ventelister på Waitly, men ingen er åben, og knappen vises ikke.
3. **Ikke oplyst** (`nv`): foreningen findes ikke på Waitly, har ingen ventelister dér, eller siden er selvmodsigende
   (knap uden åben liste eller omvendt). Kortet linker da til foreningens egen hjemmeside, hvis den kendes.

**Hvem kan skrive sig op** (`acc`) læses af navnet på den åbne liste: *alle* (ekstern/offentlig venteliste),
*kun familie/relation* (relations-, børne-, familieliste), *kræver indstilling* eller *kun beboere* (intern liste).
Kortet viser alle foreningens Waitly-lister med åben/lukket og antal opskrevne.

**Tilknytning** (Waitly-side ↔ forening, `pipeline/waitly.py: score`): navnet skal passe (stavevarianter som aa/å og
A/B/Andelsboligforeningen udlignes), og intet må modsige det. Samme gade+husnummer eller samme navn i samme bydel giver
en sikker kobling. Tal i foreningens navn, der ikke passer til Waitly-adressen, eller en gade i parentes, der ikke står
på Waitly-siden, afviser koblingen. Waitly viser ofte kun én opgang eller bestyrelsens adresse – det er ikke en modsigelse.
Usikre koblinger (fx kun gade+nr. med forskelligt navn) bruges ikke, men kommer i `data/review_queue.json`.

**Sporbarhed:** hver `open`/`closed` har `vurl` (Waitly-siden), `vq` (listenavn, antal opskrivninger og knaptekst)
og `vdate` (aflæsningsdato). Manuelle afgørelser står med begrundelse i `data/overrides.json`
(`reject_url`/`accept_url` om tilknytning). Afgørelser fra før Waitly-reglen ligger i `data/review/overrides_foer_waitly_only.json`.

**Foreninger, der kun findes på Waitly,** tilføjes (id = 5000 + Waitlys id) med Waitlys adresse og koordinater.

**Nye foreninger fra Andelsbasen** tilføjes kun, hvis de ikke er dubletter (samme navn, samme gade+nr. eller næsten samme navn på samme gade), og kun hvis de er andelsboligforeninger (ikke E/F, gårdlaug, garageudlejning). Er Andelsbasens adresse en administrators kontor, bruges gaden i navnet, og det noteres.

## Mapper

```
run.py, Makefile        kør pipelinen
pipeline/               common (hentning/cache), collect, match, read, waitly, classify, validate, build, build_web, kml
agents/                 instruksfiler og skemaer til underagenter (kontrakter)
data/                   JSON pr. trin, cache, overrides.json
web/                    template.html, vendor/ (Leaflet), index.html, andelsforeninger.kml
tests/                  unit-tests (classify, udtræk) og Playwright-test (test_web.py)
reference/              prototypen
```

## Kendte begrænsninger

- **Koordinater:** DAWA kræver nu en nøgle (svarer 401), så pipelinen bruger Waitlys koordinater, når Waitly-adressen har samme gade og husnummer, ellers prototypens koordinater eller interpolation pr. gade. Browseren forsøger at forfine placeringer ved åbning (DAWA, ellers Photon) og gemmer resultatet lokalt. Nogle nye foreninger har kun administratorens adresse i Andelsbasen; det står i noten, og placeringen er usikker.
- **Kortfliser, satellit og Street View** kræver net. Liste, filtre, prikker, metrolinjer og det indlejrede grundkort virker offline. Som claude.ai-artefakt vises hverken satellit eller Street View (eksterne billeder er blokeret).
- **Første automatiske kørsel på GitHub** har ingen gemte sider. En midlertidig fejl på en side kan da give `nv` for den forening én gang. Fra anden kørsel genbruges den seneste vellykkede aflæsning.
- **Status *Ikke oplyst*** betyder ikke, at listen er lukket – kun at Waitly ikke oplyser det. Mange foreninger har ventelisten på egen hjemmeside eller hos administratoren; kortet linker dertil.
- **Waitly er selvmodsigende** for enkelte sider (knap uden åben liste eller omvendt); de vises som *Ikke oplyst*.
- **Waitly-sider uden adresse** eller med administratorens adresse kan ikke altid knyttes; de tilføjes som egne foreninger, hvis de har ventelister.
- **34 Waitly-sider vises ikke på kortet:** de har hverken ventelister eller adresse (eller kun et navn, der ikke findes i vores data), så de ville alligevel være *Ikke oplyst* og kan ikke placeres. Alle 187 Waitly-sider med ventelister står på kortet.
- **Dubletter i vores egne data** (samme forening under to navne, fx Marienborg / Mariendalsvej 29A-37B) kobles begge til samme Waitly-side, så de viser samme status.
- **Nye foreninger** fra Andelsbasen får id ≥ 1000 i alfabetisk rækkefølge; tilføjes der senere en ny forening, kan disse id'er rykke.
