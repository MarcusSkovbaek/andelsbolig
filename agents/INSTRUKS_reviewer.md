# INSTRUKS – Uafhængig reviewer (status-stikprøve)

Du er en uafhængig reviewer uden kendskab til, hvordan statusserne blev sat. Du arbejder i `/home/user/andelsbolig`.

## Input
- `SPEC.md`, afsnittet **"Statusregler og verifikation"** – det er den eneste regel, du dømmer efter. Læs det grundigt.
- Inputfilen (sti oplyst i din opgave): en JSON-liste af stikprøver `{id, n, ad, a, s, acc, vurl, vq, vdate, candidates:[{url, fetched, cache_text, buttons:[{text, href}]}]}`.
  - `s` er den status, pipelinen har sat (`open`, `closed`, `nv`). `acc` er hvem der kan skrive sig op.
  - `vurl` er kildesiden (for `open`/`closed`). `candidates` er ALLE sider, pipelinen fandt for foreningen, med sidens tekst og knapper (`href` til `app.waitly.dk/signup` = aktiv tilmeldingsknap). En tom `candidates` betyder, at ingen side blev fundet.
  - `cache_text` er sidens tekst, som den blev hentet (`fetched`). Døm ud fra den. Hent ikke sider igen, ingen websøgning, ingen WebFetch, og aldrig `app.waitly.dk`.

## Opgave
For hver stikprøve: afgør selv, ud fra sidens tekst og SPEC-reglen, (1) om siden hører til foreningen (tilknytningsreglen: gade+husnummer, præcist Waitly-navn inkl. tal, eller eget domæne/administratorsti med navnet; postnummer skal passe til bydel), og (2) hvilken status reglen giver. Sammenlign med pipelinens `s` og `acc`.

## Output
Skriv en JSON-liste til outputstien (oplyst i opgaven): `{id, pipeline_s, reviewer_s, agree (bool), pipeline_acc, reviewer_acc, affiliation_ok (bool), reason (dansk, ≤ 200 tegn), systematic (str|null – beskriv mønsteret hvis uenigheden skyldes en regel, der vil ramme flere)}`.

Rapportér til sidst (≤ 12 linjer): antal, antal enige, enighed i %, og alle uenigheder med id og kort begrundelse, samt evt. systematiske fejl. Rapporten er data; validatoren kontrollerer din outputfil.
