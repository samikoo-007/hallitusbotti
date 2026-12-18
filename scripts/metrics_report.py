"""Käyttöanalytiikka anonyymeistä mittareista (data/metrics/*.jsonl). Ei kysymysten tekstiä.

Käyttö: PYTHONPATH=. .venv/bin/python scripts/metrics_report.py [--days 7] [--dir data/metrics]

Näyttää: kysymysmäärä, tulokset (answer/unknown/error), "melkein kynnys" -tapaukset,
vastaukset ilman lakilähdettä, eniten osuneet lähteet, vastausajat.
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--dir", default="data/metrics")
    args = ap.parse_args()

    since = (datetime.now(timezone.utc) - timedelta(days=args.days)).strftime("%Y-%m-%dT%H")
    rows = []
    for f in sorted(Path(args.dir).glob("*.jsonl")):
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("hour", "") >= since:
                rows.append(r)

    print(f"Jakso: viimeiset {args.days} vrk (UTC) — kysymyksiä {len(rows)}")
    if not rows:
        return
    out = Counter(r["outcome"] for r in rows)
    print("Tulokset:", ", ".join(f"{k} {v} ({100*v/len(rows):.0f} %)" for k, v in out.most_common()))

    near = [r for r in rows if r["outcome"] == "unknown" and r.get("best_score") is not None
            and r["best_score"] >= r.get("threshold", 0.48) - 0.05]
    print(f"'En löytänyt' alle 0,05 kynnyksestä (todennäköisesti sanasto-/kynnysongelma): {len(near)}")

    answers = [r for r in rows if r["outcome"] == "answer"]
    no_law = [r for r in answers if not any("|" in s for s in r.get("sources", []))]
    print(f"Vastauksia ilman yhtään lakipykälää kontekstissa: {len(no_law)}/{len(answers)}")

    scores = [r["best_score"] for r in rows if r.get("best_score") is not None]
    if scores:
        print(f"Parhaat hakupisteet: mediaani {statistics.median(scores):.3f}, min {min(scores):.3f}, max {max(scores):.3f}")
    times = [r["total_s"] for r in answers]
    if times:
        print(f"Vastausaika: mediaani {statistics.median(times):.0f} s, max {max(times):.0f} s")

    src = Counter(s for r in rows for s in r.get("sources", []))
    print("Eniten osuneet lähteet:")
    for s, n in src.most_common(10):
        print(f"  {n:3d}  {s.replace('finlex_aoyl_ajantasa|', 'AOYL ')[:80]}")


if __name__ == "__main__":
    main()
