# V7 – ajantasainen laki ja parempi haku (2026-11-26)

## Miksi
Tuotannossa kysymykset "Kenelle kuuluu ikkunoiden korjaus?" ym. eivät löytäneet
AOYL 4 luvun 2 §:ää (sija 4–27), ja vastauksissa oli keksittyjä viitteitä.
Lisäksi indeksin laki oli alkuperäinen 2009-teksti (V6 haki `/act/statute/…/fin@`).

## Muutokset
| Alue | V6 | V7 |
|---|---|---|
| Lakiteksti | alkuperäinen 1599/2009 (314 §) | ajantasainen `statute-consolidated/2009/1599/fin@latest` (333 §, versio tallennetaan `finlex_version`) |
| Viite | `4 §` (ei lukua) | `4 luku 2 §` |
| Finlex-linkki | `#P{n}` (väärä luku) | `#part_2__chp_4__sec_2` (eId ilman versiopäätettä; kaikki 333 tarkistettu Finlexin sivulta) |
| Palan alku | `Asunto-osakeyhtiölaki 2 §: …` | `Asunto-osakeyhtiölaki 4 luku Kunnossapito – 2 § Yhtiön kunnossapitovastuu` + valikoiduille luvuille `Hakusanat: …` |
| Kysely | sellaisenaan | `src/query_expansion.py`: arkikieli → lain termit (vain hakuvektoriin) |
| Konteksti | 3 parasta | 12 ehdokasta → 6 palaa, vähintään 3 lakipykälää jos ≤ 0,08 heikompia kuin paras (`select_context`) |
| Haku | normalisointi joka kysymyksellä | normalisointi kerran latauksessa |
| Prompti | – | viittaukset luvun kanssa, ei keksittyjä numeroita, suora vastaus ensin |
| Ingest | aina kaikki PDF:t | `ingest_all.py --law-only` päivittää vain lain (oppaiden vektorit säilyvät) |

Hakusanat vain luvuille, joissa arkikieli poikkeaa lain termeistä (kunnossapito,
muutostyöt, vastike, hallintaan otto, vahingonkorvaus). Isoille luvuille (johto, yhtiökokous)
yhteiset hakusanat tekivät pykälistä liian samankaltaisia.

## Mittaus (tests/eval/testset.json, 29 kysymystä, vain haku)
| Vaihe | Oikea pykälä/lähde kontekstissa |
|---|---|
| V6 (vanha indeksi, 3 palaa) | 52 % |
| ajantasainen laki + otsikot | 56 % |
| + kyselylaajennus | 59 % |
| + 6 palaa | 82 % |
| + lakietusija (≥ 3 lakipykälää) | **89 %** |

Kynnys 0,48 säilyy: aiheen ulkopuoliset ≤ 0,32, heikoin oikea ≥ 0,52.

## Asetukset (.env)
`QUERY_EXPANSION=1`, `SEARCH_CANDIDATES=12`, `CONTEXT_CHUNKS=6`, `LAW_MIN_CHUNKS=3`, `LAW_SCORE_MARGIN=0.08`.
Oletusarvot ovat koodissa; `TOP_K_CHUNKS` ei enää vaikuta chat-hakuun.

## Käyttöönotto
1. `git pull` tuotantoon
2. `.venv/bin/python scripts/ingest_all.py --law-only` (noin 5 min, varmuuskopio `data/archive/`)
3. `sudo systemctl restart hallitusbotti`
