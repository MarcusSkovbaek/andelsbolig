# Skema: aflæsning (afskrift) af en ventelisteside

Én aflæsning = ét JSON-objekt. Aflæsningen er en **ren afskrift**. Den indeholder
aldrig en status, en vurdering eller et gæt. Status sættes senere af
`pipeline/classify.py` (validatoren).

Filer: `data/read/reads.json` (Python-aflæsning) og `data/read/agent_<batch>.json`
(agent-aflæsning). Begge er en JSON-liste af objekter med disse felter:

| Felt | Type | Indhold |
| --- | --- | --- |
| `id` | int | Foreningens id fra `data/candidates.json` |
| `url` | str | Den URL, der blev bedt om |
| `final_url` | str | URL efter omdirigering |
| `fetched` | str | Hentedato/-tid (ISO). Fra cache: cachens hentedato |
| `ok` | bool | true hvis siden blev hentet (HTTP 200) og har tekst |
| `error` | str \| null | Fejltekst hvis ikke ok |
| `kind` | str | `waitly` (waitly.eu), `own` (foreningens domæne), `admin` (administrator: probo, byogbolig, dabea, flatr, housing.vg, aeaforeninger …) |
| `title` | str | Sidens `<title>` ordret |
| `name` | str \| null | Foreningsnavn som vist på siden (Waitly: overskriften `h1`) |
| `addresses` | [str] | Alle adresser, siden viser for foreningen, ordret (Waitly: feltet "Adresse" og "Beliggenhed") |
| `homes` | str \| null | Antal boliger/enheder ordret, fx "Ca. 18 enheder" |
| `buttons` | [{text, href}] | Alle links/knapper hvis tekst eller href handler om tilmelding/opskrivning/venteliste/signup/nyhedsbrev/login. Teksten ordret, href absolut |
| `lists` | [{name, count, raw}] | Listetyper i den viste rækkefølge. `count` = heltal eller null. `raw` = teksten ordret, fx "200 opskrivninger (192 aktive / 8 passive)" |
| `sentences` | [str] | Hver hel sætning (ordret, højst 300 tegn) der indeholder et af ordene: venteliste, opskriv, tilmeld, lukket, åben, fyldt, "ikke via Waitly", indstill, beboer, december/januar/…(månedsnavn), gebyr, ventetid. Sætninger, der er delt over flere HTML-elementer, samles |
| `fee` | str \| null | Gebyr ordret, hvis siden angiver det |
| `wait` | str \| null | Ventetid ordret, kun hvis siden angiver tal + år/måned |
| `website` | str \| null | Hjemmeside-link, som siden angiver (Waitly: feltet "Hjemmeside") |
| `desc` | str \| null | Beskrivelsesteksten ordret (Waitly: "Beskrivelse"), højst 3000 tegn |
| `sub_pages` | [str] | URL'er på samme domæne med "venteliste"/"opskriv" i link-tekst eller sti, som blev fulgt (højst 3) |
| `reader` | str | `python` eller `agent:<model>` |

Regler for aflæsere:

1. Afskriv ordret. Ret ikke stavning. Oversæt ikke.
2. Skriv aldrig `status`, `open`, `closed` eller en anden vurdering.
3. Hvis siden ikke kan hentes: `ok: false` og `error` med årsagen. Gæt ikke.
4. Hent aldrig `app.waitly.dk`. Brug ingen websøgning.
