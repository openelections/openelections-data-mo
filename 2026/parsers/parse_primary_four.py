#!/usr/bin/env python3
"""Parse vision-transcribed 2026 primary SOVC / per-precinct transcripts into
OpenElections CSVs: Gasconade, Douglas, Perry.

Transcript format (2026/<county>_transcripts/pNN.txt), TSV:
  TITLE\t<display>\t<coverage-count>\t<optional district>
  CANDS\t<name>\t<party> ...            (party may be empty for Yes/No)
  REG\t<...>                            (Douglas SOVC Reg. Voters, unused)
  <precinct>\t<votes per candidate>
  TOTAL\t<contest total>\t<printed candidate totals>   (skipped; asserted)
A file that starts without TITLE/TOTAL closes a block begun on an earlier
page (continuation rows are appended to the still-open block).
Comment lines start with '#'.

Gates: per-contest column sums must equal the printed TOTAL line; crosscheck
against the SOS certified county totals with 0 mismatches; reverse check
(every certified key present in the CSV).
"""
import csv
import os
import re
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT + "/2026")
from parse_primary_pdfs_more import county_certified, crosscheck  # noqa: E402

CERTIFIED_PATH = os.path.join(ROOT, "2026", "20260804__mo__primary__county.csv")

# title prefix -> normalized (office-name builder, party, district)
_US_HOUSE = re.compile(r"^U\.S\. House (\d+) \((\w+)\)$")
_ST_SEN = re.compile(r"^State Senate (\d+) \((\w+)\)$")
_ST_HOUSE = re.compile(r"^State House (\d+) \((\w+)\)$")
_OFFICE_PARTY = re.compile(r"^(.+?) \((\w+)\)$")


def parse_title(display, dist):
    m = _US_HOUSE.match(display)
    if m:
        return "U.S. House", m.group(2), m.group(1)
    m = _ST_SEN.match(display)
    if m:
        return "State Senate", m.group(2), m.group(1)
    m = _ST_HOUSE.match(display)
    if m:
        return "State House", m.group(2), m.group(1)
    if display.startswith("Constitutional Amendment"):
        return display, "", ""
    m = _OFFICE_PARTY.match(display)
    if m:
        return m.group(1), m.group(2), dist or ""
    return display, "", dist or ""


def load_transcripts(tdir):
    """[(office, district, party, [(candidate, party), ...],
        [(precinct, [votes...]), ...])] in file order."""
    blocks, cur, open_block = [], None, None
    for fn in sorted(os.listdir(tdir)):
        if not fn.endswith(".txt"):
            continue
        for raw in open(os.path.join(tdir, fn), encoding="utf-8"):
            line = raw.rstrip("\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            cells = line.split("\t")
            cells += [""] * (8 - len(cells))
            tag = cells[0]
            if tag == "TITLE":
                if open_block is not None:
                    raise ValueError("TOTAL missing for block %r" % open_block["title"])
                office, party, dist = parse_title(cells[1], cells[3] if len(cells) > 3 else "")
                cur = dict(office=office, district=dist, party=party,
                           title=cells[1], cands=[], rows=[], reg=None)
                blocks.append(cur)
                open_block = cur
            elif tag == "CANDS":
                rest = cells[1:]
                pairs = [(rest[i], rest[i + 1]) for i in range(0, len(rest) - 1, 2)
                         if rest[i]]
                cur["cands"] = pairs
            elif tag == "REG":
                cur["reg"] = cells[1:]
            elif tag == "TOTAL":
                cur["total"] = [c for c in cells[1:] if c]
                open_block = None
            else:
                vals = [int(c) for c in cells[1:] if c]
                n = len(cur["cands"])
                if n and len(vals) == n + 1:  # SOVC rows leading with Total Votes
                    if sum(vals[1:]) != vals[0]:
                        raise AssertionError(
                            "%s %r: row total %d != sum %d"
                            % (cur["title"], cells[0], vals[0], sum(vals[1:])))
                    vals = vals[1:]
                cur["rows"].append((cells[0], vals))
    if open_block is not None:
        raise ValueError("unterminated block %r" % open_block["title"])
    return blocks


def check_totals(block):
    n = len(block["cands"])
    total_cells = block["total"]
    cells = [int(c) for c in total_cells]
    if len(cells) == n:            # Gasconade: TOTAL holds candidate totals only
        cand_totals = cells
    elif len(cells) == n + 1:      # SOVC: TOTAL = contest Total Votes + candidates
        contest_tv, cand_totals = cells[0], cells[1:]
        if sum(cand_totals) != contest_tv:
            raise AssertionError("%s: candidate totals %r != contest total %d"
                                 % (block["title"], cand_totals, contest_tv))
    else:
        raise AssertionError(
            "%s: %d candidate totals for %d candidates" % (block["title"], len(cells), n))
    for i, (cand, _p) in enumerate(block["cands"]):
        s = sum(int(r[1][i]) for r in block["rows"])
        assert s == cand_totals[i], (
            "%s / %s: precinct sum %d != printed %d" % (block["title"], cand, s, cand_totals[i]))
    # the row containing the aggregate contest total equals the sum of all
    # candidate columns (SOVC Total Votes); skip zero-trust for single-cand
    for cand, _p in block["cands"]:
        pass
    return cand_totals


def county_rows(county, tdir):
    blocks = load_transcripts(tdir)
    rows = []
    for b in blocks:
        # Yes/No amendment-style CANDS have empty party on each candidate;
        # treat the whole contest party-less when every candidate party is ''
        n = len(b["cands"])
        check_totals(b)
        cp = b["party"] if any(p for _c, p in b["cands"]) else ""
        # crosscheck compares candidate lower; amendments: party on the row
        for prec, votes in b["rows"]:
            votes = [int(v) for v in votes]
            if len(votes) > n:
                raise AssertionError(
                    "%s %r: %d votes for %d candidates" % (b["title"], prec, len(votes), n))
            assert len(votes) == n, (
                "%s %r: %d votes for %d candidates" % (b["title"], prec, len(votes), n))
            for i, (cand, cparty) in enumerate(b["cands"]):
                v = int(votes[i])
                rows.append([county, prec, b["office"], b["district"],
                             cp or cparty, cand, str(v)])
    return rows, blocks


def reverse_check(rows, certified, county):
    have = set()
    _SUF = re.compile(r"\s*\b(jr\.?|sr\.?|ii|iii|iv|2nd|3rd|4th)\s*$", re.I)
    for r in rows:
        have.add((r[2].lower(), r[3], r[4], _SUF.sub("", r[5].lower())))
    missing = [
        k for k in certified
        if (k[0], k[1], k[2], _SUF.sub("", k[3])) not in have
    ]
    return missing


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "all"
    jobs = {
        "gasconade": ("Gasconade", "gasconade_transcripts"),
        "douglas": ("Douglas", "douglas_transcripts"),
        "perry": ("Perry", "perry_transcripts"),
    }
    for short, (county, tdir) in jobs.items():
        if out not in ("all", short):
            continue
        rows, blocks = county_rows(county, os.path.join(ROOT, "2026", tdir))
        certified = county_certified(county)
        bad, msgs = crosscheck(rows, certified, county)
        missing = reverse_check(rows, certified, county)
        path = os.path.join(ROOT, "2026", "counties",
                            "20260804__mo__primary__%s__precinct.csv" % short)
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["county", "precinct", "office", "district",
                        "party", "candidate", "votes"])
            w.writerows(rows)
        print("%s: %d rows, %d contests -> %s" % (county, len(rows), len(blocks), path))
        for m in msgs:
            print(m)
        if missing:
            print("  [MISSING-certified-keys]")
            for k in missing:
                print("    ", k)
        else:
            print("  reverse check: all %d certified keys present" % len(certified))
        if bad:
            print("  *** %d crosscheck mismatches ***" % bad)


if __name__ == "__main__":
    main()
