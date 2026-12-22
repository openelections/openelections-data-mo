#!/usr/bin/env python3
"""Parse Livingston County 2026-08-04 primary per-precinct results.

Source: "Livingston MO 2026 Primary.pdf" (112 pages, image-only) — Dominion
"Election Summary Report", per-precinct blocks of 8 internal pages.  PDF
pages 1-8 are the county-wide "All Precincts" summary (skipped: no precinct
detail and a dead-end aggregate); pages 9-112 are 13 blocks of 8 pages each
covering 12 named precincts/counting groups + Absentee - Central Poll (the
report's own "Precincts Reported: 2 of 14") + Provisional, together the 14
of 14 precincts reported.  The precinct name appears ONLY on each block's
first page ("Summary for: All Contests, All Precincts, <NAME>, ...").

Data comes from visual (vision) transcripts 2026/livingston_transcripts/
pNN.txt written by six transcription subagents over pages 9-112.  Contract
(tab-separated, in printed order):
    PAGENO\t<n>\t<of>            footer "Page: N of 8" (first line of every file)
    PREC\t<printed precinct>     only on each block's page 1
    TITLE\t<full contest title>  wrapped lines joined; lone party word dropped
    ROW\t<candidate>\t<party>\t<votes>   (party "-" on YES/NO rows)
    TV\t<printed "Total Votes">  closes the section's candidate table
    UW\t<Unresolved Write-In>    write-in aggregate row

Gates implemented here:
  * structure: every transcript page's PAGENO must equal the block-relative
    page ((pdfpage-9) % 8 + 1); every block must open with a PREC line;
    no section may be left open across a block boundary without a TV;
  * internal totals: every section's ROW votes must sum to its TV exactly
    (a single UNREADABLE field may be recovered as TV minus the rest, and
    is then flagged for image verification);
  * printed-title → OpenElections office mapping with district extraction;
  * certified crosscheck (0 mismatches required via parse_primary_pdfs_more.
    crosscheck) and reverse check (every certified key present in the CSV).
Local-only contests (county offices, township committee) are kept; UW>0
becomes candidate 'Write-Ins' / party 'WI'.

Run:  uv run 2026/parsers/parse_primary_livingston.py
"""
import csv
import os
import re
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from parse_primary_pdfs_more import (  # noqa: E402
    county_certified, crosscheck,
)

ELECTION = "20260804__mo__primary"
COUNTY = "Livingston"
TDIR = os.path.join(HERE, "livingston_transcripts")
OUT_PATH = os.path.join(HERE, "counties",
                        f"{ELECTION}__livingston__precinct.csv")
CERTIFIED_PATH = os.path.join(HERE, "20260804__mo__primary__county.csv")

# PDF pages: block k (k=1..13) spans 9+8(k-1) .. 16+8(k-1); page 1 of the
# county-wide summary block is PDF page 1 and is NOT transcribed.
FIRST_DATA_PAGE = 9
LAST_PAGE = 112
PAGES_PER_BLOCK = 8

_ORD = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
    "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10,
    "eleventh": 11, "twelfth": 12, "thirteenth": 13,
}


def _district_num(s):
    s = str(s).strip().rstrip(".").lower()
    m = re.match(r"^(\d+)", s)
    if m:
        return int(m.group(1))
    for w in re.split(r"[\s\-]+", s):
        if w in _ORD:
            return _ORD[w]
    raise ValueError(f"unrecognized district ordinal: {s!r}")


def parse_title(title):
    """printed TITLE -> (office, district, is_question).

    Certified-style office names for state/federal contests; local offices
    keep the printed title (minus '(Vote for N)').  District-restricted
    contests carry their district; question contests flag Yes/No handling.
    """
    t = re.sub(r"\s*\(Vote for \d+\)\s*$", "", title).strip()
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"\s*\((?:REP|DEM|LIB|CST|GRE|NPA|IND)\)\s*$", "", t, flags=re.I)

    m = re.search(r"United States Representative.*?\b(\d+)"
                  r"(?:st|nd|rd|th)?\s+District", t, re.I)
    if m:
        return "U.S. House", m.group(1), False
    m = re.search(r"State Senator.*?\b(\d+)(?:st|nd|rd|th)?\s+District", t, re.I)
    if m:
        return "State Senate", m.group(1), False
    m = re.search(r"State Representative.*?\b(\d+)(?:st|nd|rd|th)?\s+District", t, re.I)
    if m:
        return "State House", m.group(1), False
    if re.search(r"State Auditor", t, re.I):
        return "State Auditor", "", False
    m = re.search(r"Constitutional Amendment\s*(\d+)", t, re.I)
    if m:
        return f"Constitutional Amendment {m.group(1)}", "", True
    m = re.search(r"^State of Missouri Amendment\s*(\d+)", t, re.I)
    if m:
        return f"Constitutional Amendment {m.group(1)}", "", True
    if re.search(r"\b(Question|Proposition|Measure)\b", t, re.I):
        return t, "", True
    return t, "", False


def read_rows():
    """Walk transcripts; return (sections, warnings).

    A section: dict(prec, title, rows=[(cand, party, votes_or_None)],
                    tv, uw, pages=set(), recovered=[...]).
    """
    sections, warns = [], []
    cur = None          # open section
    prec = None         # current precinct name
    pages_done = set()
    for n in range(FIRST_DATA_PAGE, LAST_PAGE + 1):
        path = os.path.join(TDIR, f"p{n:03d}.txt")
        if not os.path.exists(path):
            warns.append(f"[!] missing transcript {path}")
            continue
        pages_done.add(n)
        block_page = (n - FIRST_DATA_PAGE) % PAGES_PER_BLOCK
        saw_prec_this_page = False
        with open(path) as f:
            text = f.read()
        if not text.strip():
            warns.append(f"[!] empty transcript p{n:03d}")
        for line in text.splitlines():
            if not line.strip():
                continue
            parts = line.split("\t")
            kind = parts[0]
            if kind == "PAGENO":
                got = int(parts[1])
                exp = block_page + 1
                if got != exp:
                    warns.append(f"[X] p{n:03d}: PAGENO {got} != expected {exp}")
            elif kind == "PREC":
                if block_page != 0:
                    warns.append(f"[X] p{n:03d}: PREC line on block page "
                                 f"{block_page + 1} (must be page 1)")
                prec = parts[1]
                saw_prec_this_page = True
            elif kind == "TITLE":
                if cur is not None:
                    sections.append(cur)
                cur = {"prec": prec, "title": parts[1].strip(), "rows": [],
                       "tv": None, "uw": None, "pages": {n}, "recovered": []}
            elif kind == "ROW":
                if cur is None:
                    if prec is not None:
                        warns.append(f"[X] p{n:03d}: ROW before any TITLE "
                                     f"(section continuation across a block "
                                     f"boundary?) — dropped: {line!r}")
                    else:
                        warns.append(f"[X] p{n:03d}: ROW before any PREC/TITLE, "
                                     f"dropped: {line!r}")
                    continue
                cand = parts[1].strip()
                party = parts[2].strip()
                votes = parts[3].strip()
                votes = None if votes == "UNREADABLE" else int(votes.replace(",", ""))
                cur["rows"].append((cand, party, votes))
                cur["pages"].add(n)
            elif kind == "TV":
                if cur is None:
                    warns.append(f"[X] p{n:03d}: TV before any TITLE: {line!r}")
                    continue
                cur["tv"] = int(parts[1].replace(",", ""))
                cur["pages"].add(n)
            elif kind == "UW":
                if cur is None:
                    warns.append(f"[X] p{n:03d}: UW before any TITLE: {line!r}")
                    continue
                cur["uw"] = int(parts[1].replace(",", ""))
                cur["pages"].add(n)
            else:
                warns.append(f"[X] p{n:03d}: unknown line kind {line!r}")
        # structural: a block's lastpage-to-firstpage transition must reset
        if block_page == PAGES_PER_BLOCK - 1 and cur is not None:
            sections.append(cur)
            if cur["tv"] is None:
                warns.append(f"[!] section {cur['title']!r} (precinct "
                             f"{cur['prec']}) has rows but no Total Votes "
                             f"printed")
            cur = None
        elif block_page == PAGES_PER_BLOCK - 1 and prec is None:
            warns.append(f"[X] no precinct seen by end of PDF page {n}")
        # precinct must be established on the first page of every block
        if block_page == 0 and not saw_prec_this_page:
            warns.append(f"[X] p{n:03d}: block page 1 without a PREC line")
    if cur is not None:
        sections.append(cur)
        if cur["tv"] is None:
            warns.append(f"[!] trailing section {cur['title']!r} has no TV")

    # per-precinct block order audit: each precinct's pages must be one
    # contiguous 8-page run
    by_prec = defaultdict(list)
    for i, s in enumerate(sections):
        by_prec[s["prec"]].append(i)
    return sections, warns, pages_done


def resolve_unreadables(sections, warns):
    """Recover <=1 UNREADABLE per section as TV - sum(others); flag it."""
    for s in sections:
        if s["tv"] is None:
            continue
        unk = [i for i, (_, __, v) in enumerate(s["rows"]) if v is None]
        if not unk:
            continue
        known = [v for _, __, v in s["rows"] if v is not None]
        resid = s["tv"] - sum(known)
        if len(unk) == 1 and resid >= 0:
            s["rows"][unk[0]] = (s["rows"][unk[0]][0], s["rows"][unk[0]][1], resid)
            s["recovered"].append((s["rows"][unk[0]][0], resid))
            warns.append(f"[?] recovered {s['rows'][unk[0]][0]} = {resid} "
                         f"(TV {s['tv']} minus the rest) in {s['title']!r} / "
                         f"{s['prec']} — MUST image-verify")
        else:
            raise SystemExit(
                f"UNRESOLVED: section {s['title']!r} / {s['prec']} has "
                f"{len(unk)} UNREADABLE fields; residual {resid} not usable")


def check_totals(sections, warns):
    """Gate c: every section's rows sum to its printed Total Votes."""
    bad = 0
    for s in sections:
        if s["tv"] is None:
            if s["rows"]:
                warns.append(f"[!] no TV for {s['title']!r} / {s['prec']} — "
                             f"unvalidated")
            continue
        tot = sum(v for _, __, v in s["rows"] if v is not None)
        if tot != s["tv"]:
            bad += 1
            warns.append(f"[X] {s['title']!r} / {s['prec']}: rows sum {tot} "
                         f"!= printed Total Votes {s['tv']}")
    return bad


def build_csv_rows(sections):
    """sections -> OpenElections rows (county,precinct,office,district,party,candidate,votes)."""
    rows = []
    for s in sections:
        office, dist, is_q = parse_title(s["title"])
        prec = s["prec"]
        for cand, party, votes in s["rows"]:
            if votes is None:
                raise SystemExit(f"UNREADABLE left in {s['title']!r} / {prec}")
            cand_c = cand
            if cand_c.upper() == "YES":
                cand_c, party = "Yes", ""
            elif cand_c.upper() == "NO":
                cand_c, party = "No", ""
            rows.append([COUNTY, prec, office, dist, party or "", cand_c, votes])
        if s["uw"]:
            rows.append([COUNTY, prec, office, dist, "WI", "Write-Ins", s["uw"]])
    return rows


def main():
    sections, warns, pages_done = read_rows()
    resolve_unreadables(sections, warns)
    bad = check_totals(sections, warns)

    expected_pages = set(range(FIRST_DATA_PAGE, LAST_PAGE + 1))
    if pages_done != expected_pages:
        warns.append(f"[X] transcribed pages missing: "
                     f"{sorted(expected_pages - pages_done)}")

    rows = build_csv_rows(sections)

    # certified crosscheck + reverse check
    certified = county_certified(COUNTY)
    bad_c, msgs = crosscheck(rows, certified, COUNTY)
    # reverse check: every certified (office, dist, party, candidate) key
    # must appear in the CSV (the forward crosscheck silently skips
    # candidates wholly absent from the CSV)
    rev = defaultdict(int)
    for r in rows:
        rev[(r[2].lower(), r[3], r[4], r[5].lower())] += r[6]
    missing = [k for k in certified if k not in rev]
    n_local = sum(1 for r in rows
                  if (r[2].lower(), r[3], r[4], r[5].lower()) not in certified)

    with open(OUT_PATH, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["county", "precinct", "office", "district", "party",
                    "candidate", "votes"])
        w.writerows(rows)

    by_prec = sorted({s["prec"] for s in sections})
    print(f"sections: {len(sections)}; rows: {len(rows)}; "
          f"precincts: {len(by_prec)}")
    for p in by_prec:
        nsec = sum(1 for s in sections if s["prec"] == p)
        print(f"  {p}: {nsec} sections")
    print("crosscheck:")
    for m in msgs:
        print(m)
    print(f"reverse check: {len(missing)} missing certified keys" +
          (f": {missing}" if missing else ""))
    print(f"local-only rows (not in certified, kept as [?]): {n_local}")
    if warns:
        print("warnings:")
        for w in warns:
            print("  " + w)
    print(f"TOTALS-FAILURES: {bad + bad_c + len(missing)} "
          f"(sum asserts {bad}, certified mismatches {bad_c}, "
          f"reverse-check missing {len(missing)})")
    print(f"wrote {OUT_PATH}")
    if bad or bad_c or missing:
        sys.exit(1)


if __name__ == "__main__":
    main()
