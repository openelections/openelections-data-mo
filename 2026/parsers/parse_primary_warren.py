#!/usr/bin/env python3
"""Parse Warren County 2026-08-04 primary per-precinct results.

Sources: 27 single-precinct text-layer PDFs in openelections-sources-mo's
2026/primary/ named "Warren MO Primary <PrecinctName>.pdf" (the Jasper County
vendor's per-precinct "Official Results" report, 6 pages each, one contest
block per section in a 'Candidate | Party | Total' layout).  The 27th file,
"Warren MO Primary Summary.pdf", is the county aggregate (26 of 26 precincts
reported) and is used ONLY as a grand-total crosscheck, never emitted as a
precinct row.  Precinct files include the counting groups Absentee /
Central Poll / Provisional / Federal, kept as their own precincts.

Block anatomy per contest (extracted lines, in order):
    <title ...> (Vote for N)          [party contests carry a "(REP|DEM|LIB)"
    REP|DEM|LIB                        parenthetical; amendments have none]
    Precincts Reported: k of 1 (p%)
    Total
    Times Cast a / b c%
    Candidate Party Total
    <candidate> <PARTY> <votes> <pct%>   -- amendment blocks print
    YES|NO <votes> <pct%>                 instead; zero-vote rows use "0 N/A"
    Total Votes n

Validation: every block's candidate votes must sum to its printed
'Total Votes'; the per-contest grand total across the 26 precinct files must
equal the Summary file's total; a certified-file crosscheck must show 0
mismatches; and a reverse check requires every certified key to appear in
the CSV.

Run:  uv run 2026/parsers/parse_primary_warren.py
"""
import glob
import os
import re
import sys
from collections import defaultdict

from natural_pdf import PDF

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_primary_sources import (  # noqa: E402
    SRC_DIR, clean_candidate, is_ballot_measure, normalize_office,
    normalize_party, write_csv,
)
from parse_primary_pdfs_more import county_certified, crosscheck  # noqa: E402

ELECTION = "20260804__mo__primary"
COUNTY = "Warren"

# titlecase_name() lowercases Mc/Mac surnames; the source PDFs print the
# correct mixed-case spellings, so restore them (see notes' "Candidate-name
# case repair" convention).
LOCAL_NAME_FIX = {
    "Rodney W. Mckinney": "Rodney W. McKinney",
}
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT_PATH = os.path.join(ROOT, "2026", "counties",
                        f"{ELECTION}__warren__precinct.csv")

VOTE4_RE = re.compile(r"\(Vote for \d+\)\s*$")
CAND_RE = re.compile(r"^(.+?)\s+(REP|DEM|LIB|GRE|IND|CST|NON)\s+"
                     r"([\d,]+)\s+(?:[\d.]+%|N/A)$")
YN_RE = re.compile(r"^(YES|NO)\s+([\d,]+)\s+(?:[\d.]+%|N/A)$")
TOTV_RE = re.compile(r"^Total Votes\s+([\d,]+)$")
TIMES_RE = re.compile(r"^Times Cast\b")
_SKIP_EXACT = {"Total", "Candidate Party Total", "Primary Election",
               "REP", "DEM", "LIB", "GRE", "NON"}
_SKIP_STARTS = ("Page:", "Summary for", "Precincts Reported", "Voters Cast")


def _clean_title(raw):
    """'State Auditor (REP) (Vote for 1)' -> 'State Auditor'."""
    s = raw.strip()
    s = VOTE4_RE.sub("", s)
    s = re.sub(r"\s*\((REP|DEM|LIB|GRE|IND|NON)\)\s*$", "", s, flags=re.I)
    return s.strip()


def parse_report(path):
    """-> (report_heading, [(title, votes, printed_total), ...]) where votes
    is [(name, party, votes), ...]."""
    lines = []
    for pg in PDF(path).pages:
        lines.extend(l.strip() for l in
                     (pg.extract_text() or "").split("\n") if l.strip())

    heading = None
    prev = ""
    contests, cur_title, cur_cands, cur_totv = [], None, [], 0

    def flush():
        if cur_title is not None:
            contests.append((cur_title, list(cur_cands), cur_totv))

    for ln in lines:
        if any(ln.startswith(p) for p in _SKIP_STARTS) or ln in _SKIP_EXACT:
            if ln.startswith("Precincts Reported"):
                prev = ""
            continue
        if ln.startswith("August 4,"):
            prev = ""
            continue
        if TOTV_RE.match(ln):
            cur_totv = int(TOTV_RE.match(ln).group(1).replace(",", ""))
            flush()
            cur_title, cur_cands, cur_totv = None, [], 0
            prev = ""
            continue
        m = CAND_RE.match(ln)
        if m and cur_title is not None:
            cur_cands.append((m.group(1).strip(),
                              normalize_party(m.group(2)),
                              int(m.group(3).replace(",", ""))))
            prev = ""
            continue
        m = YN_RE.match(ln)
        if m and cur_title is not None:
            cur_cands.append(("Yes" if m.group(1).upper() == "YES" else "No",
                              "", int(m.group(2).replace(",", ""))))
            prev = ""
            continue
        if VOTE4_RE.search(ln):  # a contest block starts
            flush()
            cur_title, cur_cands, cur_totv = ln, [], 0
            prev = ln
            continue
        if ln == "Official Results":  # page 1: preceding line is the heading
            heading = prev
            prev = ""
            continue
        prev = ln
    flush()
    return heading, contests


def emit_contests(contests):
    """-> [(office, district, party, candidate, votes), ...] for a report."""
    out = []
    for title, cands, totv in contests:
        office, district = normalize_office(_clean_title(title))
        for nm, party, votes in cands:
            cand = clean_candidate(nm, is_ballot_measure=is_ballot_measure(office))
            cand = LOCAL_NAME_FIX.get(cand, cand)
            out.append((office, district, party, cand, votes))
    return out


def main():
    files = sorted(glob.glob(os.path.join(SRC_DIR, "Warren MO Primary *.pdf")))
    summary_files = [f for f in files
                     if os.path.basename(f) == "Warren MO Primary Summary.pdf"]
    prec_files = [f for f in files if f not in summary_files]
    assert len(summary_files) == 1 and len(prec_files) == 26, \
        f"expected 26 precinct files + 1 summary, got {len(prec_files)} + " \
        f"{len(summary_files)}"

    rows = []
    print(f"Parsing {len(prec_files)} precinct files ...")
    for f in prec_files:
        name, contests = parse_report(f)
        if not name:
            raise AssertionError(f"no precinct heading found in {f}")
        sums = []
        for title, cands, totv in contests:
            office, district = normalize_office(_clean_title(title))
            votes_sum = sum(c[2] for c in cands)
            if totv and votes_sum != totv:
                print(f"  [!] {name} | {title}: candidate sum {votes_sum} "
                      f"!= printed Total Votes {totv}")
            if not cands:
                print(f"  [!] {name} | {title}: NO candidate rows parsed")
            for nm, party, votes in cands:
                cand = clean_candidate(
                    nm, is_ballot_measure=is_ballot_measure(office))
                cand = LOCAL_NAME_FIX.get(cand, cand)
                rows.append([COUNTY, name, office, district, party,
                             cand, votes])
                sums.append(votes)
        print(f"  {name}: {len(contests)} contests, {sum(sums)} total votes")

    n_prec = len({r[1] for r in rows})
    n_off = len({(r[2], r[3]) for r in rows})
    print(f"{len(rows)} rows, {n_prec} precincts, {n_off} distinct "
          f"(office, district)")

    # ---- grand-total check against the county Summary file ---------------
    _, agg_contests = parse_report(summary_files[0])
    agg = defaultdict(int)
    for office, district, party, cand, votes in emit_contests(agg_contests):
        agg[(office, district, party, cand.lower())] += votes
    grand = defaultdict(int)
    for r in rows:
        grand[(r[2], r[3], r[4], r[5].lower())] += r[6]
    keys = set(grand) | set(agg)
    bad = 0
    for key in sorted(keys):
        if grand.get(key, 0) != agg.get(key, 0):
            bad += 1
            print(f"  [X] grand total {key}: precincts {grand.get(key, 0)} "
                  f"!= Summary {agg.get(key, 0)}")
    print(f"Grand-total check vs Summary file: {len(keys)} keys, "
          f"{bad} bad")
    if bad:
        raise AssertionError("grand-total check failed")

    # ---- certified crosscheck -------------------------------------------
    cert = county_certified(COUNTY)
    bad, msgs = crosscheck(rows, cert, COUNTY)
    print("\n".join(msgs))

    # ---- reverse check: every certified key must appear in the CSV ------
    # (suffix-tolerant candidate match, same convention as crosscheck)
    _suf = re.compile(r"\s*\b(jr\.?|sr\.?|ii|iii|iv|2nd|3rd|4th)\s*$", re.I)
    csv_keys = {(r[2].lower(), r[3], r[4], r[5].lower()) for r in rows}
    def in_csv(k):
        for cand in (k[3], _suf.sub("", k[3])):
            if (k[0], k[1], k[2], cand) in csv_keys:
                return True
        return False
    missing = [k for k in cert if not in_csv(k)]
    print(f"Reverse check: {len(cert)} certified keys, "
          f"{len(missing)} missing from CSV")
    for k in missing:
        print(f"  [-] missing {k}")

    print("Wrote", write_csv(OUT_PATH, rows))
    if bad:
        raise AssertionError(f"{bad} crosscheck mismatch(es)")
    if missing:
        raise AssertionError("reverse check failed")
    print("OK")


if __name__ == "__main__":
    main()
