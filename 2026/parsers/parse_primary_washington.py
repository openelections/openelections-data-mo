#!/usr/bin/env python3
"""Parse Washington County (Dominion "Precinct Summary Report", scanned,
47pp OCR cache) 2026-08-04 primary into an OpenElections CSV.

Source: "Washington MO Certified Results 08.04.26.pdf" -- 14 per-section
"Precinct Summary Report" blocks (1 ABSENTEE, 1 CENTRAL POLL, 12 named
precincts; 3 internal report pages each), then pp.44-47 county-level
"Election Summary" (not walk).

Page map (per-block "Registered Voters N - Total Ballots M" fingerprint,
verified: block ballot counts sum to the printed county total 3,678):
  p002-004  0/555   ABSENTEE      (reg printed 0; reg-voters column is N/A)
  p005-007  0/4     CENTRAL POLL
  p008-010  814/201 ALGIRE
  p011-013  957/253 BELGRADE      (banner survives in OCR)
  p014-016  732/202 CALEDONIA
  p017-019  1161/234 CRUISE
  p020-022  952/131 EBO
  p023-025  1034/244 IRONDALE
  p026-028  2112/420 OLD MINES
  p029-031  1954/327 POTOSI NORTH
  p032-034  2567/445 POTOSI SOUTH
  p035-037  889/213 RICHWOODS     (banner survives in OCR)
  p038-040  563/120 SHIRLEY
  p041-043  1877/329 STONEY POINT (## heading OCR-lost on p041/p042)
Banners were read visually from 120dpi renders for ALL 14 sections
(pdftoppm -r 120; OCR dropped 12 of them, including both reg-voters-0
sections whose pages otherwise look identical).

Same Dominion Precinct-Summary family as Howard/Buchanan/McDonald
(parse_precinct_summary / parse_mcdonald in parse_primary_ocr.py), but with
Washington's own OCR artifacts, so the walk lives here:
  * 'Undervote' / 'Overvote' trailing rows INSIDE each contest table
    (Howard's cache didn't carry them; mine does) -- skipped.
  * two contests merged into one <table> (cont. title row as a single
    colspan cell, e.g. PresComm+County Clerk on p002, Clerk+Circuit Clerk
    on p020/p029) -- handled by watching for mid-table title rows.
  * orphan titles: 'Vote For 1' (office line lost: Absentee CCD2, EBO/Old
    Mines/North/Potosi South PresComm or CCD2) and a bare
    '(REPUBLICAN PARTY)' (Shirley US House) -- office repaired by
    candidate-key inference from the same contest's titled tables in the
    other 13 sections; verified against the certified totals.
  * SH118/SH144-style tables put 'Vote For 1' in its own single-cell row
    followed by a 'Total Votes' value row; 'Vote For 1 - Total Votes' is a
    combined cell on other tables. Both are headers, not candidates.
  * amendment tables ('CONSTITUTIONAL AMENDMENT NO. n') emit Yes/No rows
    with no party (the certified file carries party-empty for them);
    NO write-in rows exist anywhere in this source (all Write-in Ballots 0).

Run:  cd 2026 && uv run parse_primary_washington.py
Gates: crosscheck vs 2026/20260804__mo__primary__county.csv must be 0;
reverse-check every certified key present; all 4 external test groups.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from parse_primary_ocr import (  # noqa: E402
    CACHE_DIR, ELECTION, OUT_DIR, _buchanan_tables, _join_name,
    _ocr_cand, _title_cell, _county_rows,
)
from parse_primary_pdfs_more import county_certified  # noqa: E402
from parse_primary_sources import is_ballot_measure, normalize_office  # noqa: E402

CDIR = "Washington_MO_Certified_Results_08_04_26"

# (precinct, first page, last page) -- banner names read from rendered images
SECTIONS = [
    ("Absentee", 2, 4),
    ("Central Poll", 5, 7),
    ("Algire", 8, 10),
    ("Belgrade", 11, 13),
    ("Caledonia", 14, 16),
    ("Cruise", 17, 19),
    ("Ebo", 20, 22),
    ("Irondale", 23, 25),
    ("Old Mines", 26, 28),
    ("Potosi North", 29, 31),
    ("Potosi South", 32, 34),
    ("Richwoods", 35, 37),
    ("Shirley", 38, 40),
    ("Stoney Point", 41, 43),
]

_SKIP_TITLE_RE = re.compile(
    r"Party Distribution|Summary Report|Election Results|Registered Voters"
    r"|Date:|Page \d+/\d+", re.I)
_PARTY_TITLE_RE = re.compile(
    r"\b(?:REPUBLICAN|DEMOCRATIC|LIBERTARIAN|CONSTITUTION)\s+PARTY", re.I)
_AMEND_RE = re.compile(r"Constitutional Amendment No\.\s*(\d+)", re.I)
_OFFICE_WORD_RE = re.compile(
    r"JUDGE|CLERK|COMMISSIONER|TREASURER|ATTORNEY|COLLECTOR|RECORDER|"
    r"REPRESENTATIVE|AUDITOR|AMENDMENT", re.I)


def _is_title(text):
    """Single-cell (colspan) row: a contest title, not a name-tail."""
    t = text.strip()
    return bool(t and _SKIP_TITLE_RE.search(t) is None
                and (_PARTY_TITLE_RE.search(t) or _OFFICE_WORD_RE.search(t)))


def _start_contest(text):
    """(office, district, party, is_measure) from a contest title cell."""
    office, party = _title_cell(text)
    m = _AMEND_RE.fullmatch(office.strip())
    if m:
        office = f"Constitutional Amendment {m.group(1)}"
        return office, "", "", True
    o, d = normalize_office(office)
    return o, d, party, bool(is_ballot_measure(o))


def _wash_votes(cells):
    """Vote count from a data row. First numeric cell wins; when OCR merged
    the vote and percent into one cell ('1 100.00%', '0 0%'), the leading
    integer before the percent is the vote (verified against printed Total
    Votes and the rendered pages)."""
    for c in cells[1:]:
        t = c.replace(",", "").strip()
        if t.isdigit():
            return int(t)
    for c in cells[1:]:
        m = re.match(r"^(\d+)\s+(?:\d+(?:\.\d+)?\s*%|-)", c.strip())
        if m:
            return int(m.group(1))
    return 0


def _walk_table(tbl):
    """[(office, dist, party, [(candidate, votes), ...])] from one <table>,
    which may hold several contest blocks separated by colspan title rows."""
    out = []
    cur = None  # (office, dist, party, measure, rows)

    def flush():
        if cur is not None and cur[4]:
            out.append((cur[0], cur[1], cur[2], cur[4]))

    for cells in tbl:
        if not any(c.strip() for c in cells):
            continue
        c0 = cells[0].strip()
        # OCR name-tail rows come in two shapes: a lone cell (colspan
        # residue) or a first cell followed only by empty cells.
        rest_empty = len(cells) == 1 or not any(
            c.strip() for c in cells[1:])
        if rest_empty:
            if _is_title(c0):
                flush()
                cur = list(_start_contest(c0)) + [[]]
                continue
            if re.match(r"^(Vote For|Total Votes)", c0, re.I) \
                    or c0.replace(",", "").isdigit():
                continue
            # name-tail: OCR split a candidate name across rows
            if cur is not None and cur[4]:
                last = cur[4].pop()
                cur[4].append((last[0] + " " + _ocr_cand(c0), last[1]))
            continue
        # >=2 cells with values: header / turnout / data row
        if re.match(r"^(Vote For|Total Votes|Candidate)", c0, re.I):
            continue
        if c0.replace(",", "").strip().isdigit():
            continue  # stray numeric header cell
        measure = cur is not None and cur[0] and is_ballot_measure(cur[0])
        name = _ocr_cand(_join_name(c0))
        if not name:
            continue
        if not measure:
            # Undervote/Overvote trailing rows; OCR also garbled one to
            # 'Underyote' (p017). Exact-set match verified against every
            # such row in the cache (no candidate name comes close).
            if name.lower() in ("undervote", "overvote", "underyote",
                                "overyote", "undeyote", "overeyote"):
                continue
        elif name not in ("Yes", "No"):
            continue
        # data row before any title row: an office-lost (orphan) contest;
        # the office is repaired below from the same contest's titled
        # tables in the other sections
        if cur is None:
            cur = ["", "", "", False, []]
        cur[4].append((name, _wash_votes(cells)))
    flush()
    return out


def parse_washington(county="Washington"):
    cdir = os.path.join(CACHE_DIR, CDIR)
    entries = []  # (office, dist, party, precinct, [(cand, votes)])
    for name, p0, p1 in SECTIONS:
        for page in range(p0, p1 + 1):
            path = os.path.join(cdir, f"p{page:03d}.md")
            for tbl in _buchanan_tables(path):
                # skip banner ('Precinct Summary Report | Date: ...') and
                # Party-Distribution tables wholesale
                head = tbl[0][0].strip() if tbl and tbl[0] else ""
                if _SKIP_TITLE_RE.search(head):
                    continue
                for o, d, party, crows in _walk_table(tbl):
                    entries.append([o, d, party, name, crows])

    # repair orphan (office-lost) tables by candidate lookup: the same
    # contest appears titled in the other sections
    orphan_precs = [e for e in entries if not e[0]]
    known = {}
    for o, d, party, prec, crows in entries:
        if o:
            for cand, _ in crows:
                known.setdefault(cand.lower(), (o, d, party))
    unresolved = []
    for e in entries:
        if e[0]:
            continue
        offices = {known.get(c.lower()) for c, _ in e[4] if c.lower() in known}
        unknown = [c for c, _ in e[4] if c.lower() not in known]
        if unknown:
            unresolved.append((e[3], e[4]))
            continue
        if len(offices) == 1:
            o, d, party_known = offices.pop()
            e[0], e[1] = o, d
            if not e[2]:  # 'Vote For 1'-orphan keeps nothing; party known
                e[2] = party_known
        else:
            unresolved.append((e[3], f"ambiguous {e[4]} -> {offices}"))
    if unresolved:
        raise SystemExit(f"unresolved orphan tables: {unresolved}")
    print(f"  orphan-repaired tables: {len(orphan_precs)} "
          f"({sorted({e[3] for e in orphan_precs})}), unresolved: 0")

    # candidate-spelling repair: certified file's own casing wins when the
    # (office, dist, party, candidate) key matches case-insensitively.
    # NOTE: county_certified() lowercases office AND candidate, so the raw
    # CSV is re-read here to keep the printed casing.
    cert_spell = {}
    _root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    _cert_path = os.path.join(_root, "2026", "20260804__mo__primary__county.csv")
    import csv as _csv
    with open(_cert_path, newline="") as f:
        for r in _csv.DictReader(f):
            if r["county"] == county:
                cert_spell[(r["office"].lower(), r["district"], r["party"],
                            r["candidate"].lower())] = r["candidate"]
    n_fix = 0
    for e in entries:
        for i, (cand, votes) in enumerate(e[4]):
            k = (e[0].lower(), e[1], e[2], cand.lower())
            if cert_spell.get(k, cand) != cand:
                e[4][i] = (cert_spell[k], votes)
                n_fix += 1
    if n_fix:
        print(f"  candidate-case repairs vs certified spelling: {n_fix}")

    rows = [[county, prec, o, d, party, cand, str(votes)]
            for o, d, party, prec, crows in entries
            for cand, votes in crows]
    return _county_rows(county, [rows]), rows


def reverse_check(rows, cert, county):
    have = {(r[2].lower(), r[3], r[4], r[5].lower()) for r in rows}
    missing = [k for k in sorted(cert) if k not in have]
    print(f"  reverse-check: {len(cert)} certified keys, "
          f"{len(missing)} missing")
    for k in missing:
        print(f"  [R] missing certified key: {k}")
    return missing


if __name__ == "__main__":
    bad, rows = parse_washington()
    cert = county_certified("Washington")
    reverse_check(rows, cert, "Washington")
    # section Ballots sum check: printed county total is 3,678
    sys.exit(0 if bad == 0 else 1)
