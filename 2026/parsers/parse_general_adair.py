#!/usr/bin/env python3
"""Parse the Adair County (ES&S) 2026-11-03 general OCR cache into a CSV.

Same block format as the primary parse_adair: '# Official/Election Results ...
November 3, 2026 <precinct>' block starts, one contest per page inside a
block, candidate rows 'Name | PARTY | votes | pct'.  General-election
differences handled here:
  * headings have no '(REP) ... REP' party suffix -- party comes from the
    row's cell[1];
  * 'Total' per contest block includes a trailing 'Write-in (undeclared)'
    sub-table that duplicates the Write-in row -- skipped;
  * retention questions print YES/NO rows with empty party -- rewritten into
    the certified 'Yes Votes'/'No Votes' schema;
  * the KV4 block header prints 'Unofficial Election Results' -- accepted
    (crosscheck validates).
Run:  uv run 2026/parsers/parse_general_adair.py
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_general_common import (  # noqa: E402
    ELECTION, OUT_DIR, county_slug, county_certified, crosscheck,
    reverse_check, guess_retention_office, retention_pairs, normalize_office,
    normalize_party, titlecase_name,
)
from parse_primary_ocr import (  # noqa: E402
    _page_items, _ocr_cand, _join_name, _reconcile_names,
)


def _votes_of(cells):
    """Vote count from a row: first plain-numeric cell, or the leading count
    of a merged '1,158 56.76%' cell (OCR merges vote+percent).  Percent-only
    cells ('55.04%') are skipped, unlike a bare count cell."""
    for c in cells[1:]:
        t = str(c).replace(",", "").strip()
        if t.isdigit():
            return int(t)
        m = re.match(r"^(\d+)\s+\d", t)
        if m:
            return int(m.group(1))
    return 0
from parse_primary_sources import write_csv  # noqa: E402

CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ocr_cache")
CDIR = "Adair_MO_Official_Results_11_03_26"

_HEADER_RES = re.compile(
    r"(?:#+\s*)?(?:Un)?[Oo]fficial Election Results.*?"
    r"November 3, 2026\s*(\S.*)$", re.I)


def _block_label(md):
    first = [l.strip() for l in md.split("\n") if l.strip()][0]
    m = _HEADER_RES.match(first)
    if m:
        tail = m.group(1).strip()
        if tail and tail != "Summary":
            return tail
    lines = [l.strip() for l in md.split("\n") if l.strip()]
    for i, l in enumerate(lines):
        if l == "November 3, 2026":
            for tl in lines[i + 1:]:
                if "Precincts Reported" in tl:
                    break
                if tl and tl not in ("Official Election Results",
                                     "Unofficial Election Results",
                                     "General Election", "ADAIR COUNTY",
                                     "Election Results"):
                    return tl
            break
    return None


def parse_adair(county="Adair"):
    cert0 = county_certified(county)
    retention = retention_pairs(county)
    # pages whose first table lost its printed heading to the OCR; restored
    # from the block context (values verified against the county Summary
    # block and the certified totals)
    _PAGE_OVERRIDE_HEADINGS = {
        44: "Missouri Court of Appeals Judge - Western District - (Hardwick)",
        78: "Missouri Court of Appeals Judge - Western District - (Hardwick)",
    }
    cdir = os.path.join(CACHE_DIR, CDIR)
    pages = sorted(int(m.group(1)) for m in
                   (re.match(r"p(\d+)\.md$", f)
                    for f in os.listdir(cdir)) if m)
    starts, labels = [], {}
    for p in pages:
        first = open(os.path.join(cdir, f"p{p:03d}.md")).readline().strip()
        if re.search(r"[Oo]fficial Election Results", first):
            starts.append(p)
            labels[p] = _block_label(open(os.path.join(cdir, f"p{p:03d}.md")).read())
    entries = []
    skipped_labels = sorted(set(labels[p] for p in starts if not labels[p]))
    for i, p in enumerate(starts):
        label = labels[p]
        if not label or label.lower().startswith("summary"):
            continue
        end = starts[i + 1] if i + 1 < len(starts) else pages[-1] + 1
        for q in range(p, end):
            md = open(os.path.join(cdir, f"p{q:03d}.md")).read()
            items = _page_items(md)
            if q in _PAGE_OVERRIDE_HEADINGS:
                items = [("heading", f"{_PAGE_OVERRIDE_HEADINGS[q]} (Vote for 1)")] + items
            office, dist, party, measure = None, None, None, False
            block_cands = []  # (cand, votes) captured under the current heading
            hdr_party = ""  # ES&S sometimes puts the party in the header row
            for kind, payload in items:
                if kind == "heading":
                    t = payload
                    low = t.lower()
                    # boilerplate divs the OCR emits as headings
                    if ("precincts reported" in low or low in
                            ("total", "statistics", "statistic")):
                        continue
                    m = re.match(r"(.+?)\s+\(Vote for \d+\)$", t, re.I)
                    base = m.group(1).strip() if m else t
                    low = base.lower()
                    if "amendment" in low or re.match(
                            r"^(proposition|question)\b", low):
                        off, d0 = normalize_office(base)
                        office, dist, party, measure = off, d0 or "", "", True
                    else:
                        office, dist0 = normalize_office(base)
                        dist = dist0 or ""
                        party, measure = None, False
                    block_cands = []
                    hdr_party = ""
                    continue
                cells = payload
                if len(cells) < 3:
                    continue
                name = _join_name(cells[0])
                nlow = name.lower()
                for c in cells:  # header row: may carry the table's party
                    hs = str(c).strip().upper()
                    if hs in ("REP", "DEM", "LIB", "GRE", "IND", "CST"):
                        hdr_party = hs
                        break
                if nlow.startswith("write-in") \
                        and (len(cells) > 1
                             and cells[1].strip().upper() == "WRITE-IN"
                             or "und" in nlow):
                    continue  # the trailing Write-in (undeclared) dup table
                if name.lower().startswith("total votes"):
                    tv = _votes_of(cells)
                    s = sum(v for _, v in block_cands if _)
                    if tv and block_cands and s != tv:
                        print(f"  [!] table-total {label} p{q:03d} "
                              f"'{str(office)}': rows sum {s} != {tv} "
                              f"{block_cands}")
                    block_cands = []
                    continue
                if name in ("", "Candidate", "Times Cast", "Total",
                            "Candidate Party Total", "N/A") \
                        or name.startswith("Times Cast") \
                        or re.match(r"^[\d,]+\s*/\s*[\d,]+$", name) \
                        or name.lower() == "write-in (undeclared)":
                    continue
                if not office:
                    continue
                if measure:
                    cand = _ocr_cand(name, measure=True)
                    if cand not in ("Yes", "No"):
                        continue  # Write-in (undeclared) dup table etc.
                    entry_party = ""
                else:
                    rowparty = normalize_party(cells[1]) if len(cells) > 1 else ""
                    mp = re.search(r"\s+(REP|DEM|LIB|GRE|IND|CST|PRO)$",
                                   name, re.I)
                    if name.lower() in ("write-in", "write in",
                                        "write-in (undeclared)"):
                        cand, entry_party = "Write-Ins", "WI"
                    elif mp and rowparty not in ("REP", "DEM", "LIB", "GRE",
                                                 "IND", "CST"):
                        # OCR merged the party into the name ('David Goring REP')
                        cand, entry_party = _ocr_cand(name[:mp.start()]), \
                            mp.group(1).upper()
                    elif rowparty == "" and name.upper() in ("YES", "NO"):
                        cand, entry_party = name.title(), ""
                    elif rowparty.isdigit():
                        # OCR collapsed the party column: cells[1] carries
                        # the votes; party recovered from the certified file
                        cand, entry_party = _ocr_cand(name), ""
                    elif rowparty == "" and hdr_party:
                        cand, entry_party = _ocr_cand(name), hdr_party
                    else:
                        cand, entry_party = _ocr_cand(name), rowparty
                if office:
                    block_cands.append((cand, _votes_of(cells)))
                entries.append([office, dist, entry_party, label,
                                [cand, _votes_of(cells)]])
    # retention questions: YES/NO rows under a judge heading
    rows = []
    for office, dist, party, precinct, (cand, votes) in entries:
        low = str(office).lower()
        rkey = guess_retention_office(low) if cand in ("Yes", "No") else None
        if rkey and rkey in retention:
            rows.append([county, precinct, retention[rkey][0], dist,
                         f"{cand} Votes", retention[rkey][1], str(votes)])
        else:
            rows.append([county, precinct, office, dist, party,
                         titlecase_name(cand) if party != "WI"
                         and cand not in ("Write-Ins", "Yes", "No") else cand,
                         str(votes)])
    cert = county_certified(county)
    rows, _renames = _reconcile_names(rows, cert, county)
    # repair party fields the OCR printed as numbers / dropped
    cert_party = {}
    for (off, d, pty, cnd) in cert:
        if pty:
            cert_party.setdefault((off, d, cnd.lower()), pty)
    for r in rows:
        if not r[4] and r[5] not in ("Yes", "No", "Write-Ins"):
            k = (r[2].lower(), r[3], r[5].lower())
            if k in cert_party:
                r[4] = cert_party[k]
    bad, msgs = crosscheck(rows, cert, county)
    print("\n".join(m for m in msgs if not m.startswith("  [?]")))
    nq = sum(1 for m in msgs if m.startswith("  [?]"))
    if nq:
        print(f"  [?] {nq} rows not in certified file (local contests etc.)")
    miss = reverse_check(rows, cert, county)
    for k in miss:
        print(f"  [MISSING from CSV] {k}")
    path = os.path.join(OUT_DIR,
                        f"{ELECTION}__{county_slug(county)}__precinct.csv")
    write_csv(path, rows)
    n_prec = len(set(r[1] for r in rows))
    print(f"  wrote {path}  ({len(rows)} rows, {n_prec} precincts), "
          f"crosscheck mismatch(es): {bad}")
    print(f"  blocks: {[(p, labels[p]) for p in starts]}")
    return bad


if __name__ == "__main__":
    sys.exit(parse_adair())
