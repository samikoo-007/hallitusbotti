"""Kiinteistöalan kyselylaajennus: arkikielen sanat -> lain termit.

Käytetään vain hakuvektorin muodostamiseen (embedding). Kielimallille annetaan
aina käyttäjän alkuperäinen kysymys.

Tausta (26.11.2026): "Kenelle kuuluu ikkunoiden korjaus?" ei löytänyt
AOYL 4 luvun 2 §:ää (sija 27), koska laki puhuu kunnossapidosta. Lisäämällä
lain termit kysymyksen perään pykälä nousi sijalle 4–5.
"""

from __future__ import annotations

import re

# (kuvio kysymyksessä, lisättävät lain termit). Kuviot ovat sanan alkuja.
_RULES: list[tuple[re.Pattern[str], str, re.Pattern[str] | None]] = [
    (re.compile(r"\bkorja|\brikki|\bvik(a|o)|\bvaurio|\bhajo|\bvuot(o|aa)"), "kunnossapito, kunnossapitovastuu", None),
    (re.compile(r"\bikkun|\bovi\b|\bovet|\bparvek|\bputk|\bkatto|\bjulkisivu|\bkylpyhuone|\bmärkätil|\bvesieristy|\blattia|\bseinä"),
     "kunnossapitovastuu yhtiö vai osakkeenomistaja", None),
    (re.compile(r"\bremont|\bmuutosty|\bremontoi"), "muutostyö, muutostyöilmoitus", None),
    (re.compile(r"\bvastik|\bmaksamat"), "yhtiövastike", None),
    (re.compile(r"\bkutsu"), "kokouskutsu, kutsuaika", None),
    # "kokous" ilman hallitusta -> yhtiökokous; hallituksen kokoukset jätetään rauhaan
    (re.compile(r"\bkokou"), "yhtiökokous", re.compile(r"\bhallitu")),
    (re.compile(r"\bisännöi"), "isännöitsijä", None),
    (re.compile(r"\bosakas|\bosakka"), "osakkeenomistaja", None),
]


def expand_query(question: str) -> str:
    """Palauttaa kysymyksen + lain termit sulkeissa, tai kysymyksen sellaisenaan."""
    lowered = question.lower()
    terms: list[str] = []
    for pattern, addition, unless in _RULES:
        if pattern.search(lowered) and not (unless and unless.search(lowered)):
            for term in (t.strip() for t in addition.split(",")):
                if term and term not in terms and term not in lowered:
                    terms.append(term)
    if not terms:
        return question
    return f"{question} ({', '.join(terms)})"
