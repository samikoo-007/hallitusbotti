# Omat aineistot

Voit lisätä omaa sisältöä ja itse tekemiäsi aineistoja kansioon **`data/sources/`**.
Aineisto indeksoidaan ja vektorisoidaan automaattisesti, ja botti alkaa käyttää sitä vastauksissaan.

```bash
cp taloyhtion_ohje.pdf /opt/hallitusbotti/data/sources/
```

Polku `/opt/hallitusbotti` on esimerkki. Käytä omaa asennuskansiotasi.

## Mitä tapahtuu

1. Palvelin huomaa muutoksen kansiossa (`hallitusbotti-ingest.path`).
2. Se odottaa minuutin, jotta kaikki kopioitavat tiedostot ehtivät valmiiksi.
3. Kansion PDF:t pilkotaan paloiksi ja vektorisoidaan Ollaman embedding-mallilla.
   Asunto-osakeyhtiölaki säilyy indeksissä ennallaan, eikä sitä haeta Finlexistä uudelleen.
4. Jos indeksointi onnistuu, botti käynnistyy uudelleen uuden indeksin kanssa.
   Jos indeksointi epäonnistuu, vanha indeksi jää käyttöön eikä bottia käynnistetä uudelleen.

Sama tapahtuu, kun muutat tai poistat tiedoston: poistettu aineisto katoaa indeksistä.

Indeksoinnin etenemistä voi seurata lokista:

```bash
journalctl -u hallitusbotti-ingest.service -f
```

Kansion valvonta asennetaan kerran samalla skriptillä kuin itse botti:

```bash
sudo bash /opt/hallitusbotti/scripts/install_hallitusbotti_service.sh
```

## Tietosuoja: omat aineistot ovat oletuksena sisäisiä

Kun lisäät PDF:n kansioon merkitsemättä sitä lähdeluetteloon, botti käsittelee sitä **sisäisenä**:

- Aineisto on käytössä vastauksissa, mutta siihen ei näytetä linkkiä.
- Jos käytössä on pilvimalli (`LLM_PROVIDER=workers_ai`), vastaus muodostetaan aina paikallisella
  Ollamalla, kun haussa on mukana sisäistä aineistoa. Sisäistä aineistoa ei lähetetä pilveen.

## Julkinen lähde linkillä

Jos aineisto on julkinen ja haluat, että vastauksessa näytetään linkki siihen, lisää se
lähdeluetteloon `data/sources_registry.json`. Mallin saat tiedostosta
`data/sources_registry.example.json`.

```json
{
  "taloyhtion_ohje.pdf": {
    "title": "Taloyhtiön ohje",
    "url": "https://julkaisija.fi/ohje.pdf"
  }
}
```

- Avaimen pitää olla täsmälleen sama kuin tiedoston nimi kansiossa `data/sources/`.
- Vastauksessa näytetään yksi linkki asiakirjaa kohden, ei sivunumeroita.
- `"linkable": false` merkitsee luettelossa olevan lähteen sisäiseksi, esimerkiksi kun haluat
  pitää URL:n muistissa mutta et näyttää sitä.
- Lähdeluettelon muutos tulee voimaan, kun botti käynnistyy uudelleen
  (`sudo systemctl restart hallitusbotti`). Luettelon muuttaminen ei käynnistä indeksointia.

## Huomioitavaa

- **Vain PDF.** Muut tiedostomuodot kansiossa ohitetaan.
- **PDF:ssä pitää olla tekstiä.** Skannattu kuva ilman tekstikerrosta ei tuota hakukelpoista
  sisältöä. Tee siitä ensin tekstihakuinen (OCR).
- **Oikeudet aineistoon.** Lisää vain aineistoja, joiden käyttöön sinulla on oikeus.
  Kansio `data/sources/` ei kuulu git-repoon (`.gitignore`), joten aineistot eivät päädy
  julkiseen koodiin.
- **Tiedostot, joita ei haluta indeksoida,** voi siirtää esimerkiksi kansioon
  `data/sources_excluded/`. Vain `data/sources/`-kansion PDF:t indeksoidaan.
- **Isot aineistot:** vektorisointi tehdään paikallisesti. Jokainen muutos indeksoi kaikki
  kansion PDF:t uudelleen, mikä voi kestää suurella aineistolla pitkään.
- **Varmuuskopiot:** ennen jokaista automaattista indeksointia vanha indeksi kopioidaan
  kansioon `data/archive/vector_store_auto_<aika>/`. Viisi uusinta säilytetään.
  Palautus: kopioi varmuuskopion sisältö kansioon `data/vector_store/` ja käynnistä botti uudelleen.

## Indeksointi käsin

Ilman kansion valvontaa, esimerkiksi omalla koneella kehitettäessä, sama tehdään komennolla:

```bash
cd /opt/hallitusbotti
.venv/bin/python scripts/ingest_all.py --auto
sudo systemctl restart hallitusbotti
```

Täysi uudelleenindeksointi, joka hakee myös lain Finlexistä uudelleen, tehdään komennolla
`.venv/bin/python scripts/ingest_all.py` (katso `docs/v6/FINLEX_RUNBOOK.md`).
