# INSTRUKS – Uafhængig reviewer (Waitly-status, stikprøve)

Du er en uafhængig reviewer uden kendskab til, hvordan statusserne blev sat. Du arbejder i `/home/user/andelsbolig`.
Hent ingen sider, ingen websøgning, ingen WebFetch, og aldrig `app.waitly.dk`. Døm kun ud fra inputfilerne.

## Regel (den eneste, du dømmer efter)
Status må KUN komme fra foreningens side på Waitly (`waitly.eu/da/foreninger/...`).
- **open** («Åben»): siden viser knappen »Tilmeld dig listen«, OG mindst én liste er åben for tilmelding (`public: 1`).
- **closed** («Lukket»): siden har ventelister, men ingen er åben for tilmelding, og knappen vises ikke.
- **nv** («Ikke oplyst»): foreningen findes ikke på Waitly, siden har ingen ventelister, eller siden er selvmodsigende (knap uden åben liste eller omvendt). Ved tvivl: nv.
- **acc** (hvem kan skrive sig op) – ud fra navnet på den/de åbne liste(r): `alle` (ekstern/offentlig/almindelig venteliste), `relation` (kun familie/relation til en andelshaver, børn, samlever …), `indstilling` (kræver indstilling/anbefaling), `beboere` (intern liste for beboere/andelshavere). Findes en åben `alle`-liste, er acc `alle`.
- **Tilknytning**: Waitly-siden hører kun til foreningen, hvis navnet passer (stavevarianter som aa/å, "A/B" vs. "Andelsboligforeningen" er ok) OG intet modsiger det. Gade+husnummer eller antal enheder, der passer, styrker. Et andet postnummer/bydel, en anden gade med samme navn, eller tal i navnet, der ikke passer, betyder: ikke samme forening. Waitly viser ofte kun én opgang eller bestyrelsens adresse – det alene er ikke en modsigelse.

## Input
- `data/agents_in/waitly_review.json`: liste af stikprøver `{id, n, ad, a, h, s, acc, vq, src, waitly_pages:[{url, fetched, name, addresses, units, button_tilmeld_vist, lists_data:[{name,total,public}], visible_text}]}`.
  - `n, ad, a, h` er foreningen i vores data (navn, adresse, bydel, antal boliger). `s`, `acc`, `vq`, `src` er det, pipelinen viser.
  - `waitly_pages` er de Waitly-sider, pipelinen har knyttet til foreningen (tom = ingen fundet). `lists_data` og `button_tilmeld_vist` er sidens indlejrede data; `visible_text` er den synlige tekst. Kontrollér, at de stemmer overens (listenavne, antal opskrivninger, knappen »Tilmeld dig listen« i teksten).
- `data/agents_in/waitly_index.json`: ALLE Waitly-sider i København og Frederiksberg `{url, name, addresses, n_lists}`. Brug den til stikprøver med tom `waitly_pages`: søg selv (fx med Grep/Python) efter foreningens navn og gade. Finder du en side, der efter tilknytningsreglen hører til foreningen, er det en fejl (manglende kobling).

## Opgave
For hver stikprøve: afgør selv (1) om hver tilknyttet side hører til foreningen, (2) om en manglende kobling findes i indekset, (3) hvilken status og acc reglen giver. Sammenlign med pipelinens `s` og `acc`.

## Output
Skriv en JSON-liste til `data/review/waitly_review_out.json`: `{id, pipeline_s, reviewer_s, pipeline_acc, reviewer_acc, agree (bool: både s og acc ens, acc kun ved open), affiliation_ok (bool), missed_url (str|null), reason (dansk, ≤ 200 tegn), systematic (str|null – beskriv mønsteret, hvis uenigheden skyldes en regel, der vil ramme flere)}`.

Rapportér til sidst (≤ 12 linjer): antal, antal enige, enighed i %, alle uenigheder med id og kort begrundelse, og evt. systematiske fejl. Rapporten er data; validatoren kontrollerer din outputfil.
