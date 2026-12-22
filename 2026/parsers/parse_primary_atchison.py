#!/usr/bin/env python3
"""
Atchison County, MO -- 2026-08-04 primary precinct results (vision pipeline).

Source: "Atchison MO Primary.pdf" (openelections-sources-mo/2026/primary) --
single-page county matrix: each row is a candidate, columns are the precincts
TARKIO / ROCK PORT / FAIRFAX / WESTBORO / ABSENTEE (+ printed TOTAL).  Every
cell was transcribed visually from 200/300/400-dpi page renders into
2026/atchison_transcripts/p1.txt; candidate-row sums equal the page's printed
Total Votes Cast and, for certified contests, the SOS county totals
(crosscheck gates below).

Printed-vs-certified name repairs (source prints "WISTRAND FR." and
"MCEECE"; certified spells "Wistrand Jr." / "McNeece"):
  GERALD (JERRY) WISTRAND FR. -> Gerald (Jerry) Wistrand Jr.
  JUDY MCEECE                 -> Judy McNeece

Run:  uv run 2026/parsers/parse_primary_atchison.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_primary_sources import write_csv  # noqa: E402
from parse_primary_gates import gates  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT_DIR = os.path.join(ROOT, "2026", "counties")
ELECTION = "20260804__mo__primary"
COUNTY = "Atchison"

TRANSCRIPT = os.path.join(ROOT, "2026", "atchison_transcripts", "p1.txt")

# printed spelling -> OpenElections/certified spelling (candidate keys only;
# everything else is exactly the certified or OE-standard spelling)
RENAME = {
    "gerald (jerry) wistrand fr.": "Gerald (Jerry) Wistrand Jr.",
    "judy mceece": "Judy McNeece",
}

PRECINCTS = ["Tarkio", "Rock Port", "Fairfax", "Westboro", "Absentee"]


def parse_transcript(path):
    """Yield (office, district, party, candidate, [5 precinct votes])."""
    office = district = party = None
    cands = []
    rows = []
    tvc = None
    out = []
    with open(path) as f:
        for line in f:
            line = line.rstrip("\n")
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if parts[0] == "PRECINCTS":
                continue
            if parts[0] == "TITLE":
                if cands and office is not None:
                    out.append((office, district, party, cands, rows, tvc))
                office, district, party = parts[1], parts[2] if len(parts) > 2 else "", parts[3] if len(parts) > 3 else ""
                cands, rows, tvc = [], [], None
            elif parts[0] == "CANDS":
                cands = parts[1:]
            elif parts[0] == "TVC":
                tvc = int(parts[1])
            else:
                name = parts[0].strip()
                vals = [int(x) for x in parts[1].split(",")]
                assert len(vals) == len(PRECINCTS), (name, vals)
                rows.append((name, vals))
        if cands and office is not None:
            out.append((office, district, party, cands, rows, tvc))
    return out


def main():
    blocks = parse_transcript(TRANSCRIPT)
    rows = []
    for office, district, party, cands, cand_rows, tvc in blocks:
        assert [r[0] for r in cand_rows] == cands, (office, cands, cand_rows)
        total = sum(sum(v) for _, v in cand_rows)
        if tvc is not None:
            assert total == tvc, (office, party, total, tvc)
        measure = office.lower().startswith("constitutional amendment")
        for name, vals in cand_rows:
            low = name.lower()
            if low in RENAME:
                cand = RENAME[low]
            elif measure:
                cand = name.capitalize()  # YES/NO
            else:
                cand = name.title().replace("McE", "McE")  # naive; renamed below
                cand = cand
            # titlecase the printed upper-case labels, but keep certified /
            # multi-word proper spellings via RENAME (applied above)
            if not measure and low not in RENAME:
                cand = _title(name)
            for prec, v in zip(PRECINCTS, vals):
                rows.append([COUNTY, prec, office, str(district), party, cand, v])
    path = os.path.join(OUT_DIR, f"{ELECTION}__{COUNTY.lower()}__precinct.csv")
    write_csv(path, rows)
    print(f"wrote {path}: {len(rows)} rows")
    gates(rows, COUNTY)
    return rows


def _title(s):
    # naive titlecase except parenthetical/roman tokens stay as printed caps;
    # good enough for these names (Beckman/Beasing/Taylor/Zach/Livengood/Hurst)
    small = {"m.", "jr.", "fr."}
    out = []
    for tok in s.split():
        if tok.lower() in small:
            out.append(tok.lower())
        else:
            out.append(tok.title())
    return " ".join(out)


if __name__ == "__main__":
    main()
