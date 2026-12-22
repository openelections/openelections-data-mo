#!/usr/bin/env python3
"""Parse Holt County (Dominion "Precinct Summary Report", scanned) 2026-11-03
general OCR cache into an OpenElections CSV.

Cache layout (verified against renders): p001-003 county Election Summary
(skipped), then 2-page/3-page sections per precinct/county method:
  p004-006 CRAIG (386 reg / 150 ballots), p007-009 MAITLAND (308/120),
  p010-012 MOUND CITY (1,211/555), p013-015 OREGON (1,345/563),
  p016-018 ABSENTEE (0/135).  Reg sums 386+308+1211+1345 = 3,250 county;
  ballots 150+120+555+563+135 = 1,523 county -- no section missing.
OCR-flattened markdown: '| Title | Title2 | Vote For 1\\nTotal Votes | N |
NAME (PARTY) | votes | pct | ... |' with Undervote/Overvote rows closing each
contest.  The precinct banners were OCR-lost; names read from 120dpi renders
(pdftoppm crops).
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_general_common import (  # noqa: E402
    county_certified, crosscheck, reverse_check, guess_retention_office,
    retention_pairs, normalize_office, normalize_party, titlecase_name,
    is_ballot_measure,
)
from parse_primary_sources import write_csv  # noqa: E402

CACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "ocr_cache", "Holt_MO_Official_Results_11_03_26")

NOISE = {"Vote For 1", "Total Votes", "Number of Precincts",
         "Precincts Reporting", "Undervote", "Overvote"}
_PAGE_PRECINCTS = {
    1: None, 2: None, 3: None,           # county summary
    4: "Craig", 5: "Craig", 6: "Craig",
    7: "Maitland", 8: "Maitland", 9: "Maitland",
    10: "Mound City", 11: "Mound City", 12: "Mound City",
    13: "Oregon", 14: "Oregon", 15: "Oregon",
    16: "Absentee", 17: "Absentee", 18: "Absentee",
}


def _page_tokens(path):
    md = open(path).read()
    toks = []
    for cell in re.findall(r"<td[^>]*>(.*?)</td>", md, re.S):
        t = re.sub(r"<[^>]+>", "", cell).strip()
        toks.append(t)
    return toks


def _num(t):
    t = str(t).replace(",", "").strip()
    return int(t) if t.isdigit() else None


def parse_file():
    county = "Holt"
    cert0 = county_certified(county)
    retention = retention_pairs(county)
    rows = []
    warns = []
    titles = []
    for p in sorted(_PAGE_PRECINCTS):
        precinct = _PAGE_PRECINCTS[p]
        if precinct is None:
            continue  # county summary pages
        toks = _page_tokens(os.path.join(CACHE, f"p{p:03d}.md"))
        i = 0
        n = len(toks)
        while i < n:
            if toks[i].lower().startswith("vote for") or toks[i] in NOISE \
                    or _num(toks[i]) is not None or not toks[i]:
                i += 1
                continue
            # candidate row 'NAME (PARTY) | v | pct' (also 'YES | v | pct',
            # 'Kimberly Niffen (WI)'), or a contest title cell
            t = toks[i]
            if re.fullmatch(r"(YES|NO)", t, re.I) or re.search(
                    r"\((REP|DEM|LIB|GRE|IND|CST|WI)\)$", t, re.I):
                votes = toks[i + 1] if i + 1 < n else ""
                pct = toks[i + 2] if i + 2 < n else ""
                rows.append([t, _num(votes), pct, precinct, p])
                i += 3
                continue
            # else: title cell(s) until 'Vote For'
            titles = [t]
            i += 1
            while i < n and toks[i] not in NOISE and _num(toks[i]) is None \
                    and not toks[i].lower().startswith("vote for") \
                    and not (re.fullmatch(r"(YES|NO)", toks[i], re.I)
                             or re.search(r"\((REP|DEM|LIB|GRE|IND|CST|WI)\)$",
                                          toks[i], re.I)):
                titles.append(toks[i])
                i += 1
            # at 'Vote For [1][\nTotal Votes]' possibly merged with total
            total = None
            if i < n and toks[i].lower().startswith("vote for"):
                merged = "\n" in toks[i]
                i += 1
                if not merged and i < n and toks[i].lower().startswith(
                        "total votes"):
                    merged = "\n" in toks[i]
                    i += 1
                if i < n and toks[i].lower().startswith("total votes"):
                    i += 1
                if i < n:
                    total = _num(toks[i])
                    if total is not None:
                        i += 1
            if not merged:
                while i < n and toks[i].lower().startswith("total votes"):
                    i += 1
                    if i < n:
                        total = _num(toks[i]);
                        if total is not None:
                            i += 1
            title = " ".join(titles).strip()
            # OCR sometimes keeps the whole page banner in one cell
            # ('...\\nPage 3/3 Proposition A') -- keep the trailing contest
            title = title.replace("\\n", " \n ")
            if "precinct summary report" in title.lower():
                title = re.sub(r"^.*?Page\s*\d+\s*/\s*\d+\s*", "", title,
                               flags=re.I | re.S)
            title = re.sub(r"\s+", " ", title).strip()
            # gather candidate rows until Undervote/Overvote/page end
            cands = []
            while i < n and toks[i] not in ("Undervote", "Overvote"):
                t = toks[i]
                if re.fullmatch(r"(YES|NO)", t, re.I) or re.search(
                        r"\((REP|DEM|LIB|GRE|IND|CST|WI)\)$", t, re.I):
                    votes = _num(toks[i + 1]) if i + 1 < n else None
                    cands.append([t, votes])
                elif t.lower().startswith("write-in") or \
                        t.lower().startswith("write in"):
                    votes = _num(toks[i + 1]) if i + 1 < n else None
                    cands.append(["Write-In", votes])
                i += 1
            # skip Undervote N Overvote N
            rows.append(("BLOCK", title, total, cands, precinct, p))
    # ---- emit rows from blocks
    out = []
    for kind, title, total, cands, precinct, p in rows:
        if kind != "BLOCK" or not title:
            continue
        tt = title.lower()
        low = tt
        # retention
        rkey = guess_retention_office(low)
        if rkey and rkey in retention and cands and all(
                c[0].upper() in ("YES", "NO") for c in cands):
            office = retention[rkey][0]
            judge = retention[rkey][1]
            for cand, v in cands:
                out.append([county, precinct, office, "",
                            f"{cand.title()} Votes", judge, str(v)])
            continue
        if "amendment" in tt:
            m = re.search(r"(\d+)", tt)
            office = f"Constitutional Amendment {m.group(1)}"
            for cand, v in cands:
                out.append([county, precinct, office, "", "",
                            cand.title(), str(v)])
            continue
        office, dist = normalize_office(title)
        if is_ballot_measure(office):
            for cand, v in cands:
                out.append([county, precinct, office, dist, "",
                            cand.title(), str(v)])
            continue
        for cand, v in cands:
            if cand == "Write-In":
                out.append([county, precinct, office, dist, "WI",
                            "Write-Ins", str(v)])
                continue
            m = re.search(r"\(([^)]+)\)$", cand)
            party = normalize_party(m.group(1)) if m else ""
            name = re.sub(r"\s*\([^)]*\)$", "", cand).strip()
            if party == "WI":
                out.append([county, precinct, office, dist, "WI",
                            titlecase_name(name), str(v)])
            else:
                out.append([county, precinct, office, dist, party,
                            titlecase_name(name), str(v)])
        # per-block total validation (printed Total Votes vs candidate sum)
        if total is not None:
            s = sum(v or 0 for _, v in cands)
            if s != total:
                out.append(f"  [!] {precinct} '{title}': rows sum {s} != {total} {cands}")
    warns = [r for r in out if isinstance(r, str)]
    return [r for r in out if not isinstance(r, str)], warns


def main():
    rows, warns = parse_file()
    for w in warns:
        print(w)
    print(f"  parsed {len(rows)} rows, "
          f"{len(set(r[1] for r in rows))} precinct sections")
    cert = county_certified("Holt")
    bad, msgs = crosscheck(rows, cert, "Holt")
    print("\n".join(m for m in msgs if not m.startswith("  [?]")))
    nq = sum(1 for m in msgs if m.startswith("  [?]"))
    if nq:
        print(f"  [?] {nq} rows not in certified (local contests etc.)")
    for k in reverse_check(rows, cert, "Holt"):
        print(f"  [MISSING from CSV] {k}")
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "counties", "20261103__mo__general__holt__precinct.csv")
    write_csv(path, rows)
    print(f"  wrote {path}")
    return bad


if __name__ == "__main__":
    sys.exit(main())
