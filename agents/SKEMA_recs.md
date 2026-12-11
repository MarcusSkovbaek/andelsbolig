# Skema: data/recs.json (endeligt datasæt, input til web og KML)

JSON-liste. Én post pr. forening. Feltnavne som i prototypen (`reference/andelsforeninger_ventelister.html`, `const R=[…]`), plus nogle nye felter (markeret **ny**).

| Felt | Type | Indhold |
| --- | --- | --- |
| `id` | int | Stabilt id (seed-indeks 0–894; nye foreninger fra 1000) |
| `n` | str | Navn |
| `a` | str | Bydel: Frederiksberg, Frederiksberg C, Indre By, Nørrebro, Østerbro, Vesterbro, Amager, Nordvest, Sydvest, Valby, Vanløse, Brønshøj |
| `ad` | str | Adresse (kan mangle postnummer; så bruges bydelens by) |
| `zip` | int\|null | **ny** Postnummer |
| `c` | [lat, lng] | Koordinater |
| `geo` | str | **ny** Koordinatkilde: `seed` (fra prototypen, omtrentlig), `dawa`, `interp` (interpoleret) |
| `h` | int\|null | Antal boliger |
| `s` | str | `open` / `closed` / `nv` – KUN fra validering |
| `acc` | str | `alle` / `indstilling` / `beboere` |
| `vurl` | str\|null | Kilde-URL for status (påkrævet for open/closed) |
| `vq` | str\|null | Citat ≤ 110 tegn (påkrævet for open/closed) |
| `vdate` | str\|null | **ny** Aflæsningsdato ISO `YYYY-MM-DD` (påkrævet for open/closed) |
| `src` | str | Kort dansk tekst til feltet "Status tjekket", fx "Waitly · aflæst 10.12.2026" |
| `u` | str\|null | Primært link til tilmelding/venteliste (fx app.waitly.dk/signup/…). Må aldrig pege på Andelsbasen eller Ventelistevalg |
| `L` | int\|null | Antal på ekstern liste |
| `sold` | int\|null | Salg pr. år (Waitly) |
| `wait` | str\|null | Ventetid ordret |
| `wy` | [min, max]\|null | Ventetid i år (til filter) |
| `fee` | str | Gebyr ordret ("" hvis ukendt) |
| `price` | str\|null | Pris/andelskrone oplyst af forening/Waitly |
| `m2` | int\|null | Gns. boligstørrelse |
| `ms` | str\|null | Nærmeste metrostation (beregnet) |
| `md` | int\|null | Afstand i meter, fugleflugt (beregnet) |
| `yr` | int\|null | Byggeår |
| `alt` | 0/1/2 | Altan: 0 ukendt, 1 nogle, 2 alle |
| `el`, `gard` | 0/1 | Elevator, gård |
| `pets` | "ja"/"delvis"/"nej"/null | Husdyr |
| `sun` | [kode, tekst]\|null | Solretning, kode ∈ sv, v, begge, ukendt |
| `desc` | str | Beskrivelse |
| `note` | str | Fri dansk note, fx "Waitly viser kontaktadressen X." |
