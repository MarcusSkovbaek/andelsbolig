# INSTRUKS – Udtræk (faciliteter fra beskrivelser)

Du har ingen samtalehistorik. Du laver en **mekanisk afskrift**, ikke vurderinger.

## Input
En JSON-liste (sti i opgaven) af `{id, n, desc}`. `desc` er foreningens egen beskrivelse fra dens Waitly-side.

## Opgave
Udfyld kun et felt, når beskrivelsen **udtrykkeligt** siger det. Ellers skal feltet være `null`. Gæt ikke, og slut ikke noget ud fra kvarteret, bygningstypen eller lignende.

| Felt | Værdi | Kræver tekst som |
| --- | --- | --- |
| `yr` | heltal | "opført 1897", "bygget i 1932", "fra 1905" (opførelsesår for bygningen) |
| `alt` | 2 = alle/de fleste lejligheder har altan, 1 = nogle har altan | "altan", "altaner", "fransk altan" tæller ikke |
| `el` | 1 | "elevator" som findes i ejendommen |
| `gard` | 1 | "gård", "gårdhave", "fælles have" |
| `pets` | "ja" / "delvis" / "nej" | "husdyr er tilladt", "hunde ikke tilladt", "kun katte" (delvis) |
| `sun` | ["sv"\|"v"\|"begge", tekst] | kun hvis altanernes/lejlighedernes retning står eksplicit, fx "altaner mod sydvest" |

For hvert felt, du udfylder, skal du lægge et **ordret citat** (≤ 100 tegn) fra `desc` i `ev`, fx `ev: {"el": "Ejendommen har elevator i alle opgange"}`.

## Output
Skriv en JSON-liste til outputstien: `{id, yr, alt, el, gard, pets, sun, ev}`. Felter uden belæg er `null`. Medtag alle id'er fra input.

Brug ingen websøgning og ingen WebFetch. Rapportér kort: antal poster og antal med mindst ét felt udfyldt.
