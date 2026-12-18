"""Pieni keksitty testiaineisto, jotta testit toimivat myös ilman yksityistä lähdeaineistoa.

Jos oikea vektori-indeksi (data/vector_store/) tai lähde-PDF:t (data/sources/) ovat olemassa,
testit käyttävät niitä. Muuten tämä moduuli luo vastaavat väliaikaiskansioon.
"""

from __future__ import annotations

import dataclasses
import json
import tempfile
from pathlib import Path

import numpy as np

EMBEDDING_DIM = 768

_TESTIPALAT = [
    {
        "chunk_id": "testiopas_0001",
        "source_file": "testiopas.pdf",
        "source_type": "guide",
        "chapter": "Hallituksen tehtävät",
        "page_number": 1,
        "text_content": "Hallitus huolehtii yhtiön hallinnosta ja toiminnan asianmukaisesta järjestämisestä.",
    },
    {
        "chunk_id": "testiopas_0002",
        "source_file": "testiopas.pdf",
        "source_type": "guide",
        "chapter": "Yhtiökokous",
        "page_number": 2,
        "text_content": "Yhtiökokous päättää merkittävistä asioista, kuten laajoista korjaushankkeista.",
    },
]


def lataa_vektorivarasto(store) -> None:
    """Lataa oikean vektori-indeksin, tai jos sitä ei ole, pienen keksityn testi-indeksin."""
    store_dir = store.settings.vector_store_dir
    if (store_dir / "embeddings.npy").is_file() and (store_dir / "chunks.json").is_file():
        store.load()
        return

    tmp = Path(tempfile.mkdtemp(prefix="hallitusbotti-testi-"))
    (tmp / "chunks.json").write_text(json.dumps(_TESTIPALAT, ensure_ascii=False), encoding="utf-8")
    rng = np.random.default_rng(0)
    np.save(tmp / "embeddings.npy", rng.standard_normal((len(_TESTIPALAT), EMBEDDING_DIM)).astype(np.float32))
    store.settings = dataclasses.replace(store.settings, vector_store_dir=tmp)
    store.load()


def luo_testi_pdf(kansio: Path) -> Path:
    """Luo monisivuisen PDF:n, jossa on otsikoita ja kappaleita (ingest-testiä varten)."""
    import fitz

    kappale = (
        "Taloyhtiön hallitus vastaa yhtiön hallinnosta ja toiminnan asianmukaisesta järjestämisestä. "
        "Hallituksen on huolehdittava, että kirjanpito ja varainhoito on luotettavasti järjestetty. "
        "Hallitus valmistelee yhtiökokouksessa käsiteltävät asiat ja panee täytäntöön sen päätökset. "
    )
    polku = kansio / "testiopas.pdf"
    with fitz.open() as doc:
        for sivu_nro in range(1, 7):
            sivu = doc.new_page()
            y = 72
            sivu.insert_text((72, y), f"Luku {sivu_nro}. Hallituksen tehtävät", fontsize=16)
            y += 36
            for _ in range(3):
                laatikko = fitz.Rect(72, y, 523, y + 150)
                sivu.insert_textbox(laatikko, kappale * 2, fontsize=11)
                y += 170
        doc.save(polku)
    return polku
