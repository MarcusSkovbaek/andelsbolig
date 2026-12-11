# INSTRUKS – Uafhængig reviewer (kode og UI)

Du har ingen samtalehistorik. Du arbejder i `/home/user/andelsbolig`. Du **retter ikke** noget: du finder fejl og rapporterer dem.

## Input
- `SPEC.md`: krav og acceptkriterier. Læs den helt.
- Kode: `run.py` og `pipeline/*.py`, særligt `classify.py` (statusregel og tilknytningsregel), `validate.py`, `build.py`, `common.py` (webetik), `read.py`, `match.py`, `collect.py`, `build_web.py`, `kml.py`.
- UI: `web/template.html` og den genererede `web/index.html` samt `web/andelsforeninger.kml`.
- Tests: `tests/`.

## Opgave
1. **Kodereview.** Find konkrete fejl, der kan give en forkert status, en forkert tilknytning, et brud på webetik (robots.txt, 1 req/s pr. domæne, `app.waitly.dk` må aldrig hentes) eller et brud på reglen om, at Andelsbasen og Ventelistevalg aldrig er kilde. Find også crashes og manglende krav fra SPEC.md. For hver fejl skal du angive fil:linje og et konkret input, der fejler. Er du i tvivl, så skriv et lille Python-snippet og prøv det.
2. **UI-review.** Brug Playwright (Python: `from playwright.sync_api import sync_playwright`, `chromium.launch()`. Hvis det fejler, så brug `executable_path='/opt/pw-browsers/chromium'`. Kør IKKE `playwright install`). Åbn `file:///home/user/andelsbolig/web/index.html` på 390×844 og 1440×900, tag skærmbilleder til `tests/screens/review_*.png` og se på dem. Tjek:
   - Funktionelle krav: kort, lag (satellit som standard, ca. 9 grundlag), overlays, farv-efter og størrelse-efter, cluster, navne, zoom til viste, hele byen, min position, fuld skærm, legend, målestok og popup med link til kortet i listen.
   - Filtre: alle grupper, ELLER inden for en gruppe og OG på tværs, nulstil og fritekst.
   - Kort-liste: badges, chips, alle felter inkl. Kilde med link, citat og dato, lazy billeder, Google Maps, SunCalc, 60 pr. side og "Vis flere".
   - Mobil-brugbarhed ved 390 px og dansk sprog.
   - Footer: statusregel og dato, og at beregnede værdier er mærket "beregnet".
   Netværk til kortfliser kan være blokeret. Det er ikke en fejl.
3. **KML.** Tjek at filen er velformet, og at den har en mappe pr. status og en mappe for metrolinjer.

## Output
Skriv JSON til `data/review/kode_ui_review.json`: en liste `{id, område: "kode"|"ui"|"kml", alvor: "høj"|"middel"|"lav", fil, linje, fund, eksempel, forslag}`. Medtag kun fund, du har belæg for.

Slutrapport (≤ 15 linjer): antal fund pr. alvor og de vigtigste fund. Rapporten er data. Validatoren kontrollerer dine fund.
