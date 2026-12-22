#!/usr/bin/env python3
"""Cass County -- Dominion "Statement of Votes Cast" 2026-11-03 general.

Source: "Cass MO Election Summary Official 11.03.26.pdf" (30 pages): pages
1-4 are Dominion Election Summary (county totals), pages 5-29 are 25 SOVC
pages (one contest each), page 30 is a turnout page.  All matching is by
x-position against the page's own column anchors:

  * contest title at top 100-126, x0 >= 289 (plus a wrapped second line);
  * candidate names / (PARTY) / YES-NO tokens cluster in the 125-160 band at
    x0 >= 345, one cluster per candidate, in x order;
  * data rows cluster by top; label cells x0 < 190; the Total Votes cell
    anchors near x=339; candidate vote/pct pairs anchor to the right of
    x=360 (vote columns classified by cell content, percent columns are
    ignored);
  * 'Jurisdiction Wide' and the county 'Total' row are skipped; the
    'ABSENTEE' row is kept as its own 'Absentee' precinct.

Each row is validated: sum(candidate votes) == printed Total Votes.

Run:  uv run 2026/parsers/parse_general_cass.py
"""
import csv
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_general_common import (  # noqa: E402
    SRC_DIR, county_slug, county_certified, crosscheck, reverse_check,
    output_path, guess_retention_office, retention_lookup,
)
from parse_primary_ocr import _reconcile_names  # noqa: E402
from parse_primary_sources import (  # noqa: E402
    normalize_office, titlecase_name, write_csv,
)
from natural_pdf import PDF

PDF_NAME = "Cass MO Election Summary Official 11.03.26.pdf"
COUNTY = "Cass"
OUT = output_path(COUNTY)

_PCTISH = re.compile(r"^-?\d+\.\d+%?$")
_INTISH = re.compile(r"^-?\d[\d,]*$")

_TITLE_FIX = [
    (re.compile(r"^STATE REPRESENTATIVE\s+DISTRICT\s+(\d+)$", re.I),
     lambda m: ("State House", m.group(1))),
    (re.compile(r"^STATE SENATE\s+DISTRICT\s+(\d+)$", re.I),
     lambda m: ("State Senate", m.group(1))),
    (re.compile(r"^UNITED STATES REPRESENTATIVE.*?DISTRICT\s+(\d+)$", re.I),
     lambda m: ("U.S. House", m.group(1))),
    (re.compile(r"^ASSOCIATE CIRCUIT JUDGE\s+DIVISION\s+(\d+)$", re.I),
     lambda m: ("Associate Circuit Judge Division " + m.group(1), "")),
    (re.compile(r"^CIRCUIT JUDGE\s+DIVISION\s+(\d+)$", re.I),
     lambda m: ("Circuit Judge Division " + m.group(1), "")),
]


def norm_title(title):
    t = re.sub(r"\s+", " ", title).strip()
    for rx, fn in _TITLE_FIX:
        m = rx.match(t)
        if m:
            return fn(m)
    office, dist = normalize_office(t)
    return office, dist or ""


def _rows_from_els(els):
    """Cluster (x0, x1, top, text) into rows by top (tolerance 1.5)."""
    out, cur, last = [], [], None
    for e in sorted(els, key=lambda e: (round(e[2], 1), e[0])):
        if last is None or abs(e[2] - last) <= 1.5:
            cur.append(e)
            last = e[2] if last is None else last
        else:
            out.append(cur)
            cur, last = [e], e[2]
    if cur:
        out.append(cur)
    return out


def parse_page(els, warns):
    """-> (title, [candidates], [ (label, total, [votes]) ... ])."""
    title = " ".join(e[3] for e in sorted(
        (e for e in els if 100 <= e[2] <= 126 and e[0] >= 280),
        key=lambda e: e[2]))
    if not title:
        return None, [], []
    # candidate name clusters: 125 <= top <= 160, x0 >= 345
    hels = [e for e in els if 125 <= e[2] <= 160 and e[0] >= 345]
    # cluster by x0 bands (same top row first, then merge by x)
    xs = sorted({round(e[0]) for e in hels})
    bands = []
    for x in xs:
        if not bands or x - bands[-1][-1] > 40:
            bands.append([x])
        else:
            bands[-1].append(x)
    nbands = [(b[0], b[-1]) for b in bands]
    # assign every header cell to its x band
    cols = {b: [] for b in nbands}
    for e in hels:
        cx = (e[0] + e[1]) / 2
        best = min(nbands, key=lambda b: 0 if b[0] <= cx <= b[1]
                   else min(abs(cx - b[0]), abs(cx - b[1])))
        cols[best].append(e)
    cands = []
    for b in sorted(cols):
        parts = [e[3] for e in sorted(cols[b], key=lambda e: e[2])]
        joined = " ".join(parts).strip()
        # party suffix may be its own element or glued to the last name line
        joined = re.sub(r"\s*\((?:REP|DEM|LIB|GRE|CST|IND|NON|PRO|WI)\)\s*$",
                        "", joined).strip()
        cands.append(joined)
    k = len(cands)

    # data rows
    d_els = [e for e in els if e[2] >= 163]
    rows = _rows_from_els(d_els)
    # column anchors from all numeric cells
    valcells = []
    for r in rows:
        for e in r:
            if e[0] >= 295 and e[3] not in ("Jurisdiction Wide",):
                valcells.append(e)
    # numeric cells are RIGHT-aligned: x1 is the stable column identity
    xs = sorted(e[1] for e in valcells)
    anchors = []
    for x in xs:
        if not anchors or x - anchors[-1] > 12:
            anchors.append(x)

    def col_of(x1):
        best, bd = None, 1e9
        for a in anchors:
            d = abs(a - x1)
            if d < bd:
                best, bd = a, d
        return best if bd <= 8 else None

    # classify vote vs pct columns (right edge > 360)
    colfrac = {}
    for e in valcells:
        if e[3] == "-":  # blank placeholder: classify by real values only
            continue
        a = col_of(e[1])
        if a is None or a <= 360:
            continue
        pct = bool(_PCTISH.fullmatch(e[3]))
        f = colfrac.setdefault(a, [0, 0])
        f[0] += 1
        f[1] += pct
    vote_cols = sorted(a for a, (n, p) in colfrac.items()
                       if n >= 3 and p <= n / 2 and a > 360)
    if len(vote_cols) != k:
        warns.append(f"[!] {title!r}: {len(vote_cols)} vote columns vs "
                     f"{k} candidate names")
    total_col = min((a for a in anchors if 320 <= a <= 360), default=None)

    out = []
    pending_label = None
    for r in rows:
        label = " ".join(e[3] for e in sorted(
            (e for e in r if e[0] < 190), key=lambda e: e[0])).strip()
        cells = [e for e in r if e[0] >= 190]
        if label.startswith("Jurisdiction Wide") or label.startswith("Total"):
            pending_label = None
            continue
        if not cells:
            # a wrapped label line belongs to the PREVIOUS data row when one
            # was just emitted; otherwise it prefixes the next row
            if label and out and pending_label is None and not out[-1][3]:
                out[-1][0] = (out[-1][0] + " " + label).strip()
                out[-1][3] = True
            elif label:
                pending_label = ((pending_label + " " + label).strip()
                                 if pending_label else label)
            continue
        if pending_label:
            label = (pending_label + " " + label).strip()
            pending_label = None
        if not label:
            label = ""
        if label.startswith("Jurisdiction Wide") or label.startswith("Total"):
            pending_label = None
            continue
        total = None
        if total_col is not None:
            for e in cells:
                if col_of(e[1]) == total_col:
                    t = e[3].replace(",", "")
                    if _INTISH.fullmatch(t):
                        total = int(t)
        votes = {}
        for e in cells:
            a = col_of(e[1])
            if a in vote_cols:
                t = e[3].replace(",", "")
                votes[a] = int(t) if _INTISH.fullmatch(t) else 0
        vec = [votes.get(a, 0) for a in vote_cols]
        if total is not None and sum(vec) != total:
            warns.append(f"[!] {label} {title!r}: votes {vec} sum "
                         f"{sum(vec)} != printed Total {total}")
        precinct = label
        if precinct.upper().startswith("ABSENTEE"):
            precinct = "Absentee"
        out.append([precinct, total, vec, False])
    return title, cands, out


def parse(path):
    warns, rows = [], []
    pdf = PDF(path)
    for page in pdf.pages[4:29]:
        els = [(e.x0, e.x1, e.top, (e.text or "").strip())
               for e in page.find_all("text") if (e.text or "").strip()]
        title, cands, data = parse_page(els, warns)
        if not title:
            warns.append("[.] no contest title on a page")
            continue
        if not cands:
            cands = ["YES", "NO"]
        office, dist = norm_title(title)
        rkey = guess_retention_office(title.lower())
        if rkey and rkey in RETENTION:
            office, _ = RETENTION[rkey]
        for precinct, total, vec, _w in data:
            for cname, v in zip(cands, vec):
                cn = str(cname).strip()
                if rkey and rkey in RETENTION:
                    party = "Yes Votes" if cn.upper() == "YES" else "No Votes"
                    cand = RETENTION[rkey][1]
                elif cn.upper() in ("YES", "NO"):
                    party, cand = "", cn.title()
                elif cn.lower() in ("write-in", "write in"):
                    party, cand = "WI", "Write-Ins"
                else:
                    party = PARTIES.get(re.sub(r"\s+", " ", cn).lower(), "")
                    cand = titlecase_name(re.sub(r"\s+", " ", cn))
                if v is None:
                    v = 0
                rows.append([COUNTY, precinct, office, dist, party, cand, v])
    return rows, warns


PARTIES, RETENTION = {}, {}
# RETENTION: certified-office (lower) -> (certified office raw, judge raw)


def _build_maps():
    cert_csv = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))), "2026", "20261103__mo__general__county.csv")
    with open(cert_csv, newline="") as f:
        for r in csv.DictReader(f):
            if county_slug(r["county"]) != "cass":
                continue
            if r["candidate"] and r["party"] \
                    and "votes" not in r["party"].lower():
                c = re.sub(r"\s*\((REP|DEM|LIB)\)\s*$", "",
                           r["candidate"]).strip().lower()
                PARTIES.setdefault(c, r["party"])
            if r["party"] == "Yes Votes":
                RETENTION.setdefault(r["office"].lower(),
                                     (r["office"], r["candidate"]))


def main():
    _build_maps()
    cert = county_certified(COUNTY)
    rows, warns = parse(os.path.join(SRC_DIR, PDF_NAME))
    for w in warns:
        print(w)
    rows, _ren = _reconcile_names(rows, cert, COUNTY)
    bad, msgs = crosscheck(rows, cert, COUNTY)
    print("\n".join(m for m in msgs if not m.startswith("  [?]")))
    nq = sum(1 for m in msgs if m.startswith("  [?]"))
    if nq:
        print(f"  [?] {nq} rows not in certified file (local contests etc.)")
    miss = reverse_check(rows, cert, COUNTY)
    for k in miss:
        print(f"  [MISSING] {k}")
    write_csv(OUT, rows)
    print(f"{COUNTY}: wrote {len(rows)} rows, "
          f"{len(set(r[1] for r in rows))} precincts -> {OUT}; "
          f"mismatches: {bad}")
    return bad


if __name__ == "__main__":
    sys.exit(main())
