# INSTRUKS – Programmør (pipeline: indsamling, matching, aflæsning)

Du arbejder i `/home/user/andelsbolig`. Du har ingen samtalehistorik; alt du skal bruge står her og i `SPEC.md` (afsnittene "Datamodel og datakilder", "Pipeline", "Ikke-funktionelle krav").

Python 3, kun standardbibliotek + `requests` + `bs4`. Al netværkstrafik SKAL gå gennem `pipeline/common.py:fetch()` (robots.txt, 1 req/s pr. domæne, cache med hentedato, blokerer app.waitly.dk). Rør ikke `common.py` – hvis du mangler noget, så skriv det i rapporten. Rør ikke `classify.py`, `build_web.py`, `kml.py`, `web/`.

Hver modul skal have en funktion `run(args)` (args = argparse.Namespace med mindst `limit: int|None`) og kunne køres alene: `python3 pipeline/<modul>.py [--limit N]`.

## 1. `pipeline/collect.py` (trin "collect")
- **Andelsbasen**: hent listesider `https://andelsbasen.dk/andelsboliger/<område>` og `/side/N` indtil der ikke er flere foreninger. Områder: find slugs for Frederiksberg (`frederiksberg`, `frederiksberg-c`), København K/Indre By, Østerbro, Nørrebro, Vesterbro, Amager/København S, Nordvest, Sydvest, Valby, Vanløse, Brønshøj (find de rigtige slugs ved at kigge på links på `/andelsboliger` eller områdesiderne). Udtræk pr. række: navn, adresse, postnummer, boliger, venteliste-label (fx "Opskrivningslink", "Ingen oplysninger"), detalje-URL.
- **Detaljesider**: for hver forening med en detalje-URL og postnummer 1000–2720: hent detaljesiden og udtræk alle udgående links (href + tekst), især Waitly-links, hjemmeside, administratorlinks (probo.dk, byogbolig, flatr, dabea, housing.vg, aeaforeninger m.fl.). Andelsbasen-data bruges KUN til at finde foreninger og links – aldrig til status.
- **Waitly**: hent `https://waitly.eu/__sitemap__/da.xml`, udtræk `<loc>` på formen `https://waitly.eu/da/foreninger/<postnr-by>/<slug>` med postnr 1000–2720. Skriv én URL pr. linje.
- Output: `data/foreninger_raw.json` (liste af {name, address, zip, homes, ab_label, ab_url, links:[{href,text}], area_slug}) og `data/waitly_paths.txt`.
- Detaljesider for ~1.000 foreninger tager ~20 min pga. 1 req/s. Det er OK, men DU skal kun teste med `--limit` (fx 15 detaljesider). Validatoren kører den fulde indsamling.

## 2. `pipeline/match.py` (trin "match", deterministisk, intet netværk)
- Input: `data/recs_seed.json` (895 foreninger med `id`, `n`, `ad`, `a`, `u`, `vurl`), `data/foreninger_raw.json`, `data/waitly_paths.txt`.
- Normalisér med `common.norm_name` / `common.fold` / `common.slug_name`.
- Flet Andelsbasen-foreninger med seed: match på normaliseret navn + postnummer/bydel, ellers normaliseret adresse. Foreninger i Andelsbasen med postnr 1800–2000 (Frederiksberg) som ikke findes i seed, tilføjes som nye (id fra 1000 og opefter, stabilt sorteret efter navn). Øvrige nye områder tilføjes ikke. Deduplikér på normaliseret adresse+navn (Andelsbasen har dubletter, fx "ABF Alleparken 5" to gange, den ene med adressen "Frederiksberg").
- Kandidat-URL'er pr. forening (alle med `why`):
  - Waitly-stier hvor `slug_name(slug)` == `norm_name(n)`, eller hvor slug-navnet og foreningsnavnet deler gadenavn + mindst ét husnummer, eller hvor slug-navnet og foreningsnavnet er ens bortset fra husnumre – OG postnummeret i stien passer til foreningens postnummer (eller bydel, hvis postnummer mangler). Tag hellere for mange end for få; tilknytningen afgøres senere.
  - Seedens `vurl`, og seedens `u` hvis den ikke er andelsbasen.dk, ventelistevalg.dk eller app.waitly.dk.
  - Udgående links fra Andelsbasen-detaljesiden: waitly.eu-links, hjemmeside og administratorlinks. Aldrig andelsbasen.dk, ventelistevalg.dk, app.waitly.dk, sociale medier, banker/annoncer.
  - Deduplikér URL'er (uden afsluttende `/`).
  - `kind`: `waitly` for waitly.eu, `admin` for kendte administratordomæner (probo.dk, byogbolig.com, flatr.dk, dabea.dk, housing.vg.dk, aeaforeninger.dk, ejendomsadministration …), ellers `own`.
- Output: `data/foreninger.json` (alle foreninger: seed-felter + `zip` (int|null, fra adresse) + evt. `ab_url`, `ab_label`) og `data/candidates.json`: liste af {id, n, ad, a, zip, candidates:[{url, kind, why}]}.
- Skriv en kort statistik til stdout (antal foreninger, antal med ≥1 kandidat, fordeling på kind).

## 3. `pipeline/read.py` (trin "read")
- Input `data/candidates.json`. For hver kandidat: `fetch(url)`, og udtræk en aflæsning efter skemaet i `agents/SKEMA_aflaesning.md` (læs det!). Ren afskrift – ingen status, ingen vurdering.
- Waitly-sider (server-renderet HTML, se fx `https://waitly.eu/da/foreninger/2000-frederiksberg/a-b-bentzonsvej`): navn (h1), "Adresse", "Beliggenhed", "Antal enheder", "Hjemmeside", "Beskrivelse", listetyper under "Placeringer og lister" (navn + "N opskrivninger" + evt. "(x aktive / y passive)"), alle knapper/links (tekst + href, også `app.waitly.dk/signup/<uuid>` – hrefs må gerne afskrives, de må bare ikke hentes), sætninger om lukket/åben/fyldt/"ikke via Waitly", salg pr. år, gebyr.
- Andre sider (own/admin): titel, adresser (regex for "<Gadenavn> <nr>[bogstav], <postnr> <by>" og "<Gadenavn> <nr>-<nr>"), knapper/links, sætninger efter skemaet. Byg sætninger ud fra tekst, hvor inline-elementer samles (brug fx `get_text(" ")` pr. blok-element), så "muligt at skrive sig på venteliste i <b>december</b>" bliver én sætning. Følg højst 3 links på samme værtsnavn hvis link-tekst eller sti indeholder "venteliste" eller "opskriv", og læg deres sætninger/knapper ind (`sub_pages`).
- Output `data/read/reads.json` (liste). Gem løbende (fx for hver 25. forening) så en afbrudt kørsel kan genoptages – cachen gør resten.
- Test kun med `--limit` (fx 20 foreninger). Validatoren kører det fulde trin.

## 4. `tests/test_extract.py`
unittest-tests af udtræk mod gemte HTML-fixtures i `tests/fixtures/` (gem 2–3 rigtige sider via `fetch()` som .html: en Waitly-side med signup-knap, `https://waitly.eu/da/foreninger/2100-koebenhavn-oe/a-b-victor-bendix`, og `https://skottetinget.probo.dk/venteliste/`). Test at knap-href, adresse, listetyper og sætningen "VENTELISTEN ER FYLDT …" afskrives.

## Aflevering
Kør `python3 -m unittest discover -s tests -p 'test_extract.py'` grønt. Kort rapport (≤ 15 linjer): filer, hvad der er testet, statistik fra `--limit`-kørsler, kendte mangler. Rapporten er data – validatoren tjekker selv filerne.
