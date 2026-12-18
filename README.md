# Hallitusbotti

Tekoälyavustaja taloyhtiön hallitustyöhön. Botti vastaa kysymyksiin asunto-osakeyhtiölain ja
valitsemiesi oppaiden pohjalta ja näyttää lähteet. Jos vastausta ei löydy aineistosta, se sanoo sen
suoraan eikä arvaa.

- **Laki valmiina:** asunto-osakeyhtiölaki (1599/2009) haetaan ajantasaisena Finlexin avoimesta
  datasta, ja vastauksissa linkitetään pykälään.
- **Omat aineistot:** lisää PDF:t kansioon `data/sources/`, niin ne indeksoidaan automaattisesti
  ([ohje](docs/OMAT_AINEISTOT.md)).
- **Paikallinen:** haku ja kielimalli toimivat omalla palvelimella [Ollamalla](https://ollama.com).
  Pilvimalli (Cloudflare Workers AI) on valinnainen, ja sisäistä aineistoa ei lähetetä pilveen.
- **Muistiton:** kysymyksiä ja vastauksia ei tallenneta. Katso [Tietosuoja](#tietosuoja).

Tekniikka: Python, FastAPI, Ollama (embedding + kielimalli), NumPy-vektorihaku, kevyt HTML/JS-käyttöliittymä.

## Vaatimukset

- Linux tai macOS. Tuotantokäyttöön Linux ja systemd.
- Python 3.11 tai uudempi.
- [Ollama](https://ollama.com) ja kaksi mallia:
  - upotusmalli `embeddinggemma`
  - kielimalli, joka osaa suomea, esimerkiksi `gemma4:e4b` (katso [Kielimalli](#kielimalli))

## Pika-aloitus

```bash
git clone https://github.com/samikoo-007/hallitusbotti.git
cd hallitusbotti
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

ollama pull embeddinggemma
ollama pull gemma4:e4b

cp .env.example .env
```

Avaa `.env` ja **muuta** rivi `OLLAMA_MODEL=` muotoon `OLLAMA_MODEL=gemma4:e4b` (tai käyttämäsi
kielimallin nimeksi). Älä lisää uutta riviä tiedoston loppuun: jos sama asetus on tiedostossa
kahdesti, ensimmäinen rivi on voimassa.

Hae laki ja rakenna hakuindeksi. Tämä toimii ilman yhtään PDF:ää ja kestää koneesta riippuen
muutamasta kymmenestä sekunnista muutamaan minuuttiin:

```bash
.venv/bin/python scripts/ingest_all.py --auto
```

Käynnistä botti ja avaa <http://127.0.0.1:8808>:

```bash
.venv/bin/uvicorn src.main:app --host 127.0.0.1 --port 8808
```

## Kielimalli

Kielimalli valitaan `.env`-tiedoston asetuksella `OLLAMA_MODEL`. Sen pitää ymmärtää ja kirjoittaa
suomea. Isompi malli vastaa yleensä paremmin mutta hitaammin.

Suositus aloitukseen on `gemma4:e4b` Ollaman mallikirjastosta: koko pika-aloitus on testattu sillä.
Se on pieni malli, joten vastausten tarkkuus vaihtelee. Tarkista vastaus aina lähteestä.

Botti kytkee mallin päättelyn (thinking) oletuksena pois (`OLLAMA_THINK=0`), koska päättelevä malli
voi muuten käyttää koko vastauskiintiön päättelyyn.

Jos Ollama kaatuu tai on hidas näytönohjaimella (lokissa esim. `ErrorDeviceLost`), aseta
`OLLAMA_NUM_GPU=0`: botin pyynnöt lasketaan silloin prosessorilla. Asetus ei vaikuta muihin samaa
Ollamaa käyttäviin palveluihin.

Vaihtoehtoisesti vastaukset voi muodostaa Cloudflare Workers AI:lla (`LLM_PROVIDER=workers_ai`,
katso `.env.example`). Haku toimii silloinkin paikallisesti. Pilveen lähetetään vain kysymys ja
julkisten lähteiden palat. Jos pilvimalli ei vastaa tai päiväkiintiö on täynnä, vastaus
muodostetaan paikallisella mallilla.

## Omat aineistot

Lisää PDF:t kansioon `data/sources/`. Palvelimella ne indeksoidaan automaattisesti, ja kehityskoneella
komennolla `ingest_all.py --auto`. Omat aineistot ovat oletuksena sisäisiä: niitä käytetään
vastauksissa, mutta niihin ei näytetä linkkiä eikä niitä lähetetä pilvimallille. Julkiset oppaat
merkitään lähdeluetteloon linkkeineen.

Koko ohje: [docs/OMAT_AINEISTOT.md](docs/OMAT_AINEISTOT.md)

## Tuotantoasennus (Linux, systemd)

1. Luo palvelulle oma käyttäjä ja asenna botti esimerkiksi kansioon `/opt/hallitusbotti`
   (pika-aloituksen vaiheet tämän käyttäjän nimissä).
2. Asenna palvelu ja kansion valvonta:

   ```bash
   sudo bash /opt/hallitusbotti/scripts/install_hallitusbotti_service.sh
   ```

   Skripti täyttää polun ja käyttäjän (oletus `hallitusbotti`, vaihda `SERVICE_USER=`-muuttujalla)
   systemd-pohjiin kansiossa `docs/v5/` ja asentaa:
   - `hallitusbotti.service`: botti osoitteessa `127.0.0.1:8808`
   - `hallitusbotti-ingest.path` ja `.service`: `data/sources/`-kansion valvonta ja automaattinen indeksointi
3. Julkaise botti internetiin käänteisen välityspalvelimen tai tunnelin kautta. Esimerkki
   Cloudflare Tunnelille: `docs/v5/cloudflared-config.yml.example` ja `docs/v5/cloudflared.service`.

**Suojaus on julkaisijan vastuulla.** Botissa ei ole kirjautumista eikä pyyntöjen määrän rajoitusta.
Rajaa pääsy esimerkiksi Cloudflare Accessilla, maarajauksella tai välityspalvelimen
pyyntörajoituksella. Botti lähettää tietoturvaotsakkeet ja kieltää hakukoneindeksoinnin
(`robots.txt`).

Ollaman suositellut palveluasetukset: `docs/ollama-systemd-override-recommended.conf`.

## Lain päivitys

Laki päivitetään hakemalla se uudelleen Finlexistä. Tarkistus ja päivitys:
[docs/v6/FINLEX_RUNBOOK.md](docs/v6/FINLEX_RUNBOOK.md). Hakulogiikan taustat:
[docs/v7/V7_RETRIEVAL.md](docs/v7/V7_RETRIEVAL.md).

## Tietosuoja

- Kysymyksiä ja vastauksia ei tallenneta.
- Anonyymit käyttömittarit (esim. vastattiinko ja kuinka nopeasti, käytetyt lähteet) tallennetaan
  ilman kysymyksen tekstiä, ja ne säilytetään 12 kuukautta. Pois: `METRICS_ENABLED=0`.
- Palaute tallennetaan vain, jos käyttäjä itse lähettää sen. Palaute tallennetaan ilman
  tunnistetietoja ja poistetaan 30 päivän jälkeen. Pois: `FEEDBACK_ENABLED=0`.

## Kehitys

```bash
.venv/bin/pip install pytest
.venv/bin/python -m pytest
```

Testit eivät tarvitse Ollamaa eikä lähdeaineistoa: puuttuvan datan tilalle luodaan pieni
testiaineisto. Finlex-testit ohitetaan, kunnes laki on haettu kerran.

Ennen kuin julkaiset muutoksia, aja julkaisutarkistus. Se estää lähdeaineiston, indeksin,
salaisuuksien ja henkilötietojen päätymisen repoon koko git-historiasta:

```bash
bash scripts/check_public_release.sh
```

## Lisenssi

MIT, katso [LICENSE](LICENSE). Koodia saa käyttää, muokata ja jakaa vapaasti, kunhan
tekijänoikeusilmoitus säilyy.

Botti antaa yleistä tietoa lähteiden pohjalta eikä korvaa juridista neuvontaa.

Fontit (Archivo, Source Serif 4) on lisensoitu SIL Open Font License 1.1 -lisenssillä, katso
`src/static/perustyyli/fontit/`.
