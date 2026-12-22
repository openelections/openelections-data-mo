#!/usr/bin/env python3
"""
Parse Butler County's 2026-08-04 primary precinct CSV from VISION
transcripts of the scanned Scytek "Cumulative" report
("Butler MO Primary.pdf", 66 pages, rotated landscape strips).

Transcripts: 2026/butler_transcripts/butler_pNN.txt
  p01 = county-wide turnout table (TURNOUT block; its p02 spillover is
        appended as a 'County - Total' row + a TOTAL line - no p02 file).
  main contest pages: TITLE (bare first line or "TITLE\\t..."), CANDS
        (candidates with (REP)/(DEM)/(LIB) suffixes + 'Total Votes'),
        precinct rows [precinct, Times Cast, Reg Voters, v1, pct1, ...,
        Total Votes] (zero-vote rows print blank % slots), TOTAL line.
  continuation pages (KIND\\tcontinuation): extra candidate columns
        (Unresolved/Write-in) repeating the precinct list.
  summary-only pages (KIND\\tsummary-only): page tails, skipped (TOTALs only).

Row-value parsing is %-aware, not positional: vote/pct/total cells are
separated by which tokens contain '%' (blank % slots on zero-vote rows
otherwise deshift fixed positions).  'CANDS' entries may include
Unresolved/Write-in columns (real per-precinct columns); the bare words
'Total Votes' is never a candidate.

Internal gates: per-row candidate sums equal the row Total Votes; certified
crosscheck + reverse check (shared gates, cwd = repo root).  Documented print
quirk: trailing Cumulative summary pages carry +1 Times Cast (8/6 print);
county totals come from the main tables; the certified file is the authority
for state contests (differences are reported, kept or explained individually).

Run:  uv run 2026/parsers/parse_primary_butler.py
"""
import glob
import os
import re
import sys

from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_primary_sources import clean_candidate, write_csv
from parse_primary_gates import gates
from parse_primary_pdfs_more import county_certified, CERTIFIED_PATH  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TDIR = os.path.join(ROOT, "2026", "butler_transcripts")
OUT = os.path.join(ROOT, "2026", "counties",
                   "20260804__mo__primary__butler__precinct.csv")
COUNTY = "Butler"

_PARTY_TAIL = re.compile(r"[\s(]\s*(REP|DEM|LIB|GRE|CST|W-I)\s*\)?$", re.I)
_IS_WRITEIN = re.compile(r"unresolved|write[\s-]?in", re.I)
_IS_AGG = re.compile(r"county - total|butler county|cumulative", re.I)

# Printed "Cumulative" adjustment rows: each Scytek contest's tail page
# prints a 1-ballot "Cumulative" / "Cumulative - Total" adjustment above the
# County - Total.  For US House 8 (R) and State House 152 (R) the cumulative
# total (4,765 Smith / 2,699 Shawan, verified on the p15/p24 page images and
# equal to the SOS certified totals) subsumes that 1 vote, so it is emitted
# as its own CUMULATIVE aggregate precinct row.  On the other contests the
# certified totals (where they exist - the four amendments) match the MAIN
# tables exactly and the tail +1 is NOT certified (Constitutional Amendment
# 5: main NO 5,954 vs tail 5,955), so no cumulative rows are emitted for
# them.  Local contests have no certified check; their +1s are likewise
# kept out (documented in the source transcripts' NOTE lines).
_CUMULATIVE_FIXES = {
    ("United States Representative in Congress 8th District", "REP"):
        {"Jason T Smith": 1},
    ("State Representative 152nd District", "REP"): {"Jeff Shawan": 1},
}


def norm_cand(c):
    """strip a trailing party suffix; give single-letter initials a period
    (the certified file spells 'Frank A. Barnitz')."""
    c = re.sub(r"\s*\(\s*(REP|DEM|LIB|GRE|CST)\s*\)\s*$", "", c.strip(),
               flags=re.I)
    c = re.sub(r"\b([A-Z])\b(?![.])", r"\1.", c)
    return c


def split_title(raw):
    t = re.sub(r"\(\s*Vote for\s*\d+\s*\)", " ", raw, flags=re.I)
    t = re.sub(r"\s+", " ", t).strip()
    party = ""
    m = _PARTY_TAIL.search(t)
    if m:
        party = m.group(1).upper()
        t = t[:m.start()].strip(" -(")
    return t, party


def map_title(t):
    U = t.upper()
    m = re.search(r"(UNITED STATES REPRESENTATIVE|US REPRESENTATIVE)"
                  r"[^\d]*(\d+)", U)
    if m:
        return ("U.S. House", m.group(2))
    m = re.search(r"STATE REPRESENTATIVE\D*(\d+)", U)
    if m:
        return ("State House", m.group(1))
    m = re.search(r"STATE SENATOR\D*(\d+)", U)
    if m:
        return ("State Senate", m.group(1))
    m = re.search(r"CONSTITUTIONAL AMENDMENT\s*(\d+)", U)
    if m:
        return (f"Constitutional Amendment {m.group(1)}", "")
    if re.match(r"(STATE )?AUDITOR", U):
        return ("State Auditor", "")
    m = re.search(r"ASSOCIATE CIRCUIT JUDGE", U)
    if m:
        return (clean_candidate(t), "")
    m = re.search(r"CIRCUIT JUDGE\D*(\d+)", U)
    if m:
        return ("Circuit Judge", m.group(1))
    m = re.search(r"^(?:COUNTY )?TREASURER", U)
    if m:
        return ("County Treasurer", "")
    return (clean_candidate(t), "")


class Block:
    pass


def blocks_of(lines, problems, n):
    """Yield dicts {title, kind, cands, rows, total}."""
    title = None
    cur = None
    out = []
    pending_kind = None
    for l in lines:
        if not l.strip():
            continue
        p = l.split("\t")
        tag = p[0].strip()
        tu = tag.upper()
        if tu == "TITLE":
            title = p[1] if len(p) > 1 else ""
            cur = None
            continue
        if title is None and not out and l == lines[0]:
            # bare first line = the title; the printed party word may ride on
            # an extra tab-separated field ("... (Vote for 1)\tREP")
            if len(p) == 1:
                title = p[0].strip()
            else:
                parts = [t for t in p if t.strip() and
                         t.strip().upper() not in ("REP", "DEM", "LIB")]
                title = " ".join(x.strip() for x in parts).strip()
            cur = None
            continue
        if tu == "KIND":
            if cur is not None:
                cur["kind"] = p[1].lower()
            else:
                pending_kind = p[1].lower()
            continue
        if tu in ("NOTE", "BLANK"):
            continue
        if tu == "CANDS":
            cur = {"title": title, "kind": pending_kind or "main",
                   "cands": [c.strip() for c in p[1:]], "rows": []}
            pending_kind = None
            if cur["cands"] and cur["cands"][-1].strip().lower() == "total votes":
                cur["cands"] = cur["cands"][:-1]
            out.append(cur)
            continue
        if cur is None:
            continue
        if tu == "TOTAL":
            cur["total"] = p[1:]
        else:
            cur["rows"].append(p)
    return out


def parse_votes(r, n_cands, kind, problems, tag):
    """(precinct, [votes per cand], total or None); %-aware column parse."""
    prec = r[0].strip()
    rest = r[1:]
    if kind == "main":
        rest = rest[2:]          # drop Times Cast / Registered Voters
    toks = [t.strip() for t in rest]
    nums = [t for t in toks if re.fullmatch(r"[\d,]+", t)]
    n_num = len(nums)
    if n_num < n_cands and len(toks) - n_num >= n_cands - n_num:
        # zero-vote row with blank cells: count blank cells as zero slots
        votes = [0] * n_cands
        total = int(nums[n_cands].replace(",", "")) if n_num > n_cands else \
            (int(nums[-1].replace(",", "")) if n_num == n_cands + 1 else None)
    elif n_num >= n_cands + 1:
        votes = [int(t.replace(",", "")) for t in nums[:n_cands]]
        total = int(nums[n_cands].replace(",", ""))
        s = sum(votes)
        if s != total:
            problems.append(f"{tag} '{prec}': candidate sum {s} != printed "
                            f"Total Votes {total}")
    elif n_num == n_cands:
        votes = [int(t.replace(",", "")) for t in nums]
        total = None
    else:
        problems.append(f"{tag} '{prec}': only {n_num} numeric cells for "
                        f"{n_cands} candidates ({toks})")
        votes = [None] * n_cands
        total = None
    return prec, votes, total


def main():
    files = sorted(glob.glob(os.path.join(TDIR, "butler_p*.txt")))
    by_num = {int(re.search(r"butler_p(\d+)\.txt", f).group(1)): f for f in files}
    missing = [n for n in range(1, 67) if n not in by_num]
    if missing != [2]:
        print(f"  [WARN] butler: transcript pages differ from 1..66-less-p02: "
              f"missing {missing}")

    turnout = {}
    problems = []
    contests = {}   # (title, party) -> {candidate: {precinct: (votes, page)}}
    n_blocks = 0

    for n in sorted(by_num):
        lines = [l.rstrip("\n") for l in open(by_num[n], encoding="utf-8")]
        lines = [l for l in lines if l.strip()]
        if not lines:
            continue
        if lines[0].strip().upper() == "TURNOUT":
            for l in lines[1:]:
                p = l.split("\t")
                if len(p) < 3 or _IS_AGG.search(p[0]) or \
                        p[0].strip().upper() == "TOTAL":
                    continue
                turnout[p[0].strip()] = (int(p[1]), int(p[2]))
            continue
        for b in blocks_of(lines, problems, n):
            n_blocks += 1
            if b.get("kind") == "summary-only" and not b.get("rows"):
                continue
            if not b.get("cands"):
                if b.get("rows"):
                    problems.append(f"p{n:02d}: rows without CANDS "
                                    f"({b['title']})")
                continue
            title, party = split_title(b["title"])
            key = (title, party)
            for r in b["rows"]:
                if _IS_AGG.search(r[0]):
                    continue
                prec, votes, total = parse_votes(
                    r, len(b["cands"]), b.get("kind", "main"), problems,
                    f"p{n:02d} [{title}]")
                for c, v in zip(b["cands"], votes):
                    dest = contests.setdefault(key, {}).setdefault(c, {})
                    if prec in dest and dest[prec][0] != v:
                        problems.append(
                            f"p{n:02d} [{title}] {prec} ({c}): conflicting "
                            f"values {dest[prec][0]} vs {v} "
                            f"(p{dest[prec][1]} / p{n}) - kept first")
                    else:
                        dest[prec] = (v, n)

    # respell candidates from the certified file where they match (Wistrand
    # 'Jr.' dot, initials)
    certified = county_certified(COUNTY)
    import csv as _csv
    cert_cased = {}
    with open(CERTIFIED_PATH, newline="") as _f:
        for _r in _csv.DictReader(_f):
            if _r["county"] in (COUNTY, "De Kalb" if COUNTY == "De Kalb"
                                else COUNTY):
                cert_cased[(_r["office"].lower(), _r["district"], _r["party"],
                            _r["candidate"].lower())] = _r["candidate"]

    rows_out = []
    merged = {}
    for (title, party), candmap in sorted(contests.items()):
        office, dist = map_title(title)
        # cumulative adjustment rows (see _CUMULATIVE_FIXES)
        for cand, n in _CUMULATIVE_FIXES.get((title, party), {}).items():
            match = next((c for c in candmap
                          if c.split(" (")[0].strip() == cand), None)
            if match is None:
                problems.append(f"cumulative fix unmatched for {title}")
                continue
            candmap.setdefault(match, {})["CUMULATIVE"] = (n, 0)
    # canonicalize precinct spellings across pages; print-verified spelling
    # wins over any agent drift (the print reads 'Broseley' - verified on the
    # p24/p39 page images)
    _PREC_FIX = {"BROSELY": "Broseley"}
    spell = defaultdict(list)
    for candmap in contests.values():
        for pvs in candmap.values():
            for prec in pvs:
                prec = _PREC_FIX.get(prec.upper(), prec)
                spell[prec.upper()].append(prec)
    canon = {u: sorted(v, key=lambda s: -spell[u].count(s))[0]
             for u, v in spell.items()}

    rows_out = []
    for (title, party), candmap in sorted(contests.items()):
        office, dist = map_title(title)
        for cand, pvs in sorted(candmap.items()):
            if _IS_WRITEIN.search(cand):
                out_cand, out_party = "Write-Ins", "WI"
            else:
                out_cand, out_party = clean_candidate(norm_cand(cand)), party
            _SUF = re.compile(r"\s*\b(jr\.?|sr\.?|iii?|iv)\s*$", re.I)
            ours = (office.lower(), dist, out_party)
            for k in certified:
                if k[:3] == ours and \
                        _SUF.sub("", out_cand.lower()) == _SUF.sub("", k[3]):
                    out_cand = cert_cased.get(k, k[3])
                    break
            for prec in sorted(pvs):
                cu = _PREC_FIX.get(prec.upper(), prec.upper())
                key = (office, dist, out_party, out_cand, canon[cu.upper()])
                v = pvs[prec][0]
                if key in merged and merged[key] != v:
                    problems.append(f"{key}: conflicting values "
                                    f"{merged[key]} vs {v}")
                merged[key] = v

    # merged key = (office, dist, party, candidate, precinct)
    rows_out = [[COUNTY, k[4], k[0], k[1], k[2], k[3], v]
                for k, v in sorted(merged.items())]
    # minor-word title-casing fix for offices ('Recorder Of Deeds' ->
    # 'Recorder of Deeds') and the R-II school district token
    _MINOR = ("of", "the", "and", "in", "for")
    seen_offices = {}
    for r in rows_out:
        off = r[2]
        if off not in seen_offices:
            w = off.split(" ")
            fixed = " ".join(t if t.lower() not in _MINOR else t.lower()
                             for t in w)
            fixed = fixed.replace("R-Ii", "R-II")
            seen_offices[off] = fixed
        r[2] = seen_offices[off]
    path = write_csv(OUT, rows_out)
    n_prec = len({r[1] for r in rows_out})
    print(f"wrote {path}: {len(rows_out)} rows, {n_prec} precincts, "
          f"{len(contests)} contest blocks, turnout rows {len(turnout)}")
    if problems:
        print("INTERNAL VALIDATION FAILURES:")
        for p in problems:
            print("  [X]", p)
        raise SystemExit(1)
    gates(rows_out, COUNTY)


if __name__ == "__main__":
    main()
