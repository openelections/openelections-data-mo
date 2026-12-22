#!/usr/bin/env python3
"""Parse the Lafayette County (ES&S per-precinct PDF) 2026-11-03 general sources.

19 files, one per precinct/county-wide method (Absentee, Provisional, plus
Countywide Summary which is only used for crosscheck).  Each page is a flat
'Page: N of M' header, contest title '(Vote for 1)', turnout line
'Total Times Cast A / B  pct', 'Candidate Party Total', candidate rows
'Name PARTY votes pct' / 'Write-in votes pct' / 'YES|NO votes pct', and a
closing 'Total Votes N' that validates the block.

The precinct name is not printed inside the file -- it comes from the
filename ('Lafayette MO Alma Official 11.03.26.pdf' -> 'Alma').

Run:  uv run 2026/parsers/parse_general_lafayette.py [--dump <name-substring>]
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_general_common import (  # noqa: E402
    SRC_DIR, ELECTION, county_certified, crosscheck, reverse_check, output_path,
    guess_retention_office, retention_pairs, retention_lookup,
)
SRC = SRC_DIR

# certified-office key -> (cased office, cased judge name)
RETENTION = {}
RET_PAIRS = {}
from parse_primary_sources import (  # noqa: E402
    clean_candidate, is_ballot_measure, normalize_office, titlecase_name,
)

from natural_pdf import PDF  # noqa: E402

_PARTY_RE = re.compile(r"^(.+?)\s+(REP|DEM|LIB|GRE|IND|CST|NON|PRO)\s+([\d,]+)\s+[\d.]+%$")
_YN_RE = re.compile(r"^(YES|NO)\s+([\d,]+)\s+[\d.]+%$")
_WI_RE = re.compile(r"^Write-?[iI]n\s+([\d,]+)\s+[\d.]+%$")
_TOTV_RE = re.compile(r"^Total Votes\s+([\d,]+)$")
_TC_RE = re.compile(r"Times Cast\s+[\d,]+\s*/\s*[\d,]+")
_VOTE4_RE = re.compile(r"\(Vote for \d+\)\s*$")
_PAGES = sorted(os.listdir(SRC))

# filenames -> precinct label (Absentee/Provisional are their own 'precinct')
def precinct_from_filename(fn):
    m = re.match(r"^Lafayette MO (.+?) Official 11\.03\.26\.pdf$", fn)
    return m.group(1).strip()


def parse_file(path, county="Lafayette"):
    """-> (rows, warnings).  One row per candidate; office/district derived
    from the contest title."""
    rows, warns = [], []
    precinct = precinct_from_filename(os.path.basename(path))
    pdf = PDF(path)
    lines = []
    for page in pdf.pages:
        for ln in (page.extract_text() or "").split("\n"):
            ln = ln.strip()
            if ln:
                lines.append(ln)
    title = None
    cands = []  # (label, party, votes)
    total = None

    def flush():
        if title is None:
            return
        # the vendor's printed Total Votes excludes write-in rows
        vt = sum(v for lab, _, v in cands
                 if lab.lower() not in ("write-in", "write in"))
        if total is not None and vt != total:
            warns.append(f"  [!] {precinct} '{title}': candidates sum {vt} != "
                         f"printed Total Votes {total}")
        office, dist = normalize_office(re.sub(r"\s*\(Vote for \d+\)\s*$", "", title))
        low = title.lower()
        if is_ballot_measure(office):
            for label, _, v in cands:
                rows.append([county, precinct, office, dist, "",
                             clean_candidate(label, is_ballot_measure=True), v])
        else:
            for label, party, v in cands:
                if label.lower() in ("write-in", "write in"):
                    rows.append([county, precinct, office, dist, "WI",
                                 "Write-Ins", v])
                elif party == "":
                    # retention-question YES/NO rows: rewrite into the SOS
                    # certified schema (office 'Missouri Supreme Court',
                    # party 'Yes Votes'/'No Votes', candidate = judge name)
                    rkey = guess_retention_office(low)
                    pair = RET_PAIRS.get(rkey) if rkey else None
                    if pair:
                        rows.append([county, precinct, pair[0], dist,
                                     f"{label.title()} Votes", pair[1], v])
                    else:
                        rows.append([county, precinct, office, dist, "",
                                     titlecase_name(label), v])
                else:
                    rows.append([county, precinct, office, dist, party,
                                 titlecase_name(label), v])

    for ln in lines:
        if ln.startswith("Page:"):
            continue
        if ln == "Total":  # bare column header (often split from its row)
            continue
        if title is not None:
            m = _WI_RE.match(ln)
            if m:
                cands.append(("Write-In", "", int(m.group(1).replace(",", ""))))
                continue
            m = _YN_RE.match(ln)
            if m:
                cands.append((m.group(1).title(), "", int(m.group(2).replace(",", ""))))
                continue
            m = _PARTY_RE.match(ln)
            if m:
                cands.append((m.group(1).strip(), m.group(2),
                              int(m.group(3).replace(",", ""))))
                continue
            m = _TOTV_RE.match(ln)
            if m:
                total = int(m.group(1).replace(",", ""))
                flush()
                title, cands, total = None, [], None
                continue
            if _TC_RE.search(ln):
                continue
            if ln in ("Candidate Party Total", "Candidate", "Party Total"):
                continue
            if ln.startswith("Precincts Reported"):
                continue
        # not inside a candidate block
        if ln.startswith("Precincts Reported") or _TC_RE.search(ln):
            continue
        if ln == "Candidate Party Total":
            continue
        if _VOTE4_RE.search(ln):
            title = ln
            cands, total = [], None
            continue
        if title is None:
            # a bare YES/NO/etc header page: retention questions print
            # '(Vote for 1)' titles, so anything else outside a block is junk
            continue
        # continuation/stray line inside a block we cannot classify
        warns.append(f"  [.] {precinct} '{title}': stray line {ln!r}")
    return rows, warns


def main():
    dump = None
    if "--dump" in sys.argv:
        dump = sys.argv[sys.argv.index("--dump") + 1]
    cert0 = county_certified("Lafayette")
    RET_PAIRS.update(retention_pairs("Lafayette"))
    RETENTION.update(retention_lookup(cert0))
    all_rows, all_warns = [], []
    for fn in _PAGES:
        if "Lafayette MO" not in fn or not fn.endswith(".pdf"):
            continue
        if "Countywide Summary" in fn:
            continue
        path = os.path.join(SRC_DIR, fn)
        if dump and dump.lower() not in fn.lower():
            continue
        rows, warns = parse_file(path)
        all_rows.extend(rows)
        all_warns.extend(warns)
        if dump:
            for r in rows:
                print(r)
            for w in warns:
                print(w.rstrip())
            break
    print(f"{sum(len(r) for r in [all_rows])} rows, "
          f"{len(set(r[1] for r in all_rows))} precincts")
    if dump:
        return
    for w in all_warns[:60]:
        print(w.rstrip())
    if all_warns:
        print(f"  ... {len(all_warns)} warnings total")
    out = output_path("Lafayette")
    from parse_primary_sources import write_csv
    write_csv(out, all_rows)
    print(f"wrote {out}")
    cert = county_certified("Lafayette")
    bad, msgs = crosscheck(all_rows, cert, "Lafayette")
    print("\n".join(msgs[:80]))
    miss = reverse_check(all_rows, cert, "Lafayette")
    for k in miss:
        print(f"  [MISSING from CSV] {k}")
    return bad


if __name__ == "__main__":
    sys.exit(main())
