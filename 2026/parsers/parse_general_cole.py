#!/usr/bin/env python3
"""Parse Cole County (Scytek "Turnout and Abstract") 2026-11-03 general OCR
into an OpenElections CSV.

Same vendor/format as the primary (parse_primary_ocr.py::parse_cole): one
contest per page, header row [Reg. Voters, Total Votes, <candidates with
(REP)/(DEM)/(LIB) suffixes ... possibly WRITE IN>], one precinct row
'<label> | <reg> | <tv> | (v, pct)*' per page, 'Jurisdiction Wide' banner row
skipped, trailing 'ABSENTEE' row kept as the ABSENTEE precinct and 'Total'
row skipped.  Titles come from centered <div> text outside the table, or from
banner rows inside the table (title split across two rows on p009/p017/p024).

General-election specifics:
  * page 1 is a turnout page; p017/p024 also open with a page-banner row
    ('ABSTRACT REPORT (PERCENTAGES)') to skip;
  * retention judges here are printed YES/NO: RETAIN SUPREME COURT JUDGE
    PAUL C. WILSON and RETAIN ... COURT OF APPEALS JUDGE LISA WHITE
    HARDWICK -> certified schema (office/party 'Yes Votes'; certified
    spellings);
  * BUT Cole's own circuit judges are certified as plain candidates
    ('Circuit Judge | 19 Division 2 | REP | Daniel Green') -> emitted as
    candidates with party from the header suffix, not Yes Votes;
  * a trailing WRITE IN header column often carries no per-row value cells
    -> those rows emit Write-Ins 0 (matches the certified 0 aggregate);
  * district-restricted pages (SH 59/60) print only their own precincts
    plus ABSENTEE.

Run:  uv run 2026/parsers/parse_general_cole.py
"""
import html
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_general_common import (  # noqa: E402
    ELECTION, OUT_DIR, county_slug, county_certified, crosscheck,
    reverse_check, titlecase_name, normalize_office, normalize_party,
)
from parse_primary_ocr import _henry_digits, _reconcile_names  # noqa: E402
from parse_primary_sources import _title, write_csv  # noqa: E402

CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ocr_cache")
CDIR = "Cole_MO_November_3_2026_Turnout_and_Abstract"

# OCR-lost/short titles (read visually from renders where needed)
TITLE_FIXES = {
    18: "RETAIN WESTERN DISTRICT COURT OF APPEALS JUDGE LISA WHITE HARDWICK",
}


def _tables(path):
    md = html.unescape(open(path).read())
    out = []
    for m in re.finditer(r"<table[^>]*>.*?</table>", md, re.S):
        tbl = []
        for row in re.finditer(r"<tr[^>]*>(.*?)</tr>", m.group(0), re.S):
            tbl.append([re.sub("<[^>]+>", "", c).strip()
                        for c in re.findall(r"<td[^>]*>(.*?)</td>",
                                            row.group(1), re.S)])
        out.append(tbl)
    return out, md


_TITLE_TOKEN = re.compile(
    r"JUDGE|DISTRICT|AMENDMENT|PROPOSITION|COMMISSIONER|CLERK|REVENUE|"
    r"AUDITOR|TREASURER|ATTORNEY|RECORDER|REPRESENTATIVE|SENATOR|RETAIN",
    re.I)


def _page_title(tbl, md, page):
    """(title, title_rows) from div text outside tables or banner rows."""
    tparts = []
    outside = re.sub(r"<table.*?</table>", " ", md, flags=re.S)
    for m in re.finditer(r"<div[^>]*>(.*?)</div>", outside, re.S):
        if "<img" not in m.group(1):
            tt = " ".join(re.sub(r"<[^>]+>", " ", m.group(1)).split())
            if tt and tt.lower() != "jurisdiction wide" \
                    and "ELECTION RESULTS" not in tt:
                tparts.append(tt)
    trows = 0
    if not tparts:
        # banner rows inside the table: cells[0] empty, cells[1] title text
        # (may span several rows, e.g. 'ASSOCIATE CIRCUIT JUDGE CIRCUIT 19'
        # + 'DIVISION 6'), before the 'Reg. Voters' header row
        hdr_i = next((i for i, cells in enumerate(tbl)
                      if "Reg. Voters" in cells), 0)
        for cells in tbl[:hdr_i]:
            t = " ".join(c for c in cells[1:] if c)
            if t:
                tparts.append(t)
            trows += 1
    title = " ".join(tparts)
    if int(page) in TITLE_FIXES:
        title = TITLE_FIXES[int(page)]
    return re.sub(r"\s+", " ", title).strip(), trows


def _row_votes(vals, n):
    """Vote values from a value-row's cells: reg, tv, then per-candidate
    votes (percent cells skipped; merged '<v> <pct>%' cells keep the vote).
    Returns a digit list, or None if shape is unusable."""
    out = []
    for c in vals:
        t = str(c).replace(",", "").strip()
        if t.isdigit():
            out.append(int(t))
        else:
            m = re.match(r"^(\d+)\s+[\d.]+%$", t)
            if m:
                out.append(int(m.group(1)))
    return out if len(out) >= 2 + n else (out if out else None)


def _canon_prec(lab):
    """Match the primary CSV's label convention exactly and collapse the
    per-page casing drift the OCR carries over: wards -> 'Ward N Precinct M',
    township combinations -> UPPER 'X / Y' (with 'ST. MARTINS')."""
    low = re.sub(r"\s+", " ", lab.strip().lower())
    m = re.match(r"ward (\d+) precinct (\d+)$", low)
    if m:
        return f"Ward {m.group(1)} Precinct {m.group(2)}"
    s = re.sub(r"\s*/\s*", " / ", low).strip().upper()
    s = re.sub(r"\bST MARTINS\b", "ST. MARTINS", s)
    return s


def parse_cole_general():
    cert = county_certified("Cole")
    rows = []
    skipped_pages = []
    for page in range(1, 25):
        path = os.path.join(CACHE_DIR, CDIR, f"p{page:03d}.md")
        tbls, md = _tables(path)
        tables = list(enumerate(tbls))
        for ti, tbl in tables:
            if not tbl:
                continue
            # page-banner rows ('ABSTRACT REPORT (PERCENTAGES) ...') carry
            # 'Statement of Votes Cast' in cells[0] -> divider, skip
            if any("Statement of Votes Cast" in c for c in tbl[0]):
                continue
            title, trows = _page_title(tbl, md, page)
            low = title.lower()
            if "voter turnout by precinct" in low or not title:
                if not title:
                    skipped_pages.append((page, "no title"))
                continue
            # header row: candidates after 'Reg. Voters'/'Total Votes'
            hdr_i = next((i for i, cells in enumerate(tbl)
                          if "Reg. Voters" in cells), None)
            if hdr_i is None:
                print(f"  [!] p{page:03d}: no header row: {title!r}")
                continue
            cands = []
            for c in tbl[hdr_i][1:]:
                if c in ("Reg. Voters", "Total Votes", ""):
                    continue
                cands.append(c)
            if not cands:
                print(f"  [!] p{page:03d}: no candidates: {title!r}")
                continue
            # office / party / measure
            measure = bool(re.search(r"amendment|proposition", title, re.I))
            retain = None
            m = re.search(r"RETAIN SUPREME COURT JUDGE (.+)$", title, re.I)
            if m:
                retain = ("Missouri Supreme Court", m.group(1).strip())
            m = re.search(r"COURT OF APPEALS JUDGE (.+)$", title, re.I)
            if m and retain is None:
                retain = ("Court of Appeals - Western District",
                          m.group(1).strip())
            jm = re.match(r"(ASSOCIATE )?CIRCUIT JUDGE\s+(?:CIRCUIT\s+)?(\d+)?"
                          r"\s*DIVISION\s+(\S+)$", title, re.I)
            if jm:
                office = ("Associate " if jm.group(1) else "") + "Circuit Judge"
                dist = " ".join(x for x in (jm.group(2), f"Division {jm.group(3)}")
                                if x)
                party = None  # party comes from the header suffix
            elif retain:
                office, dist, party = retain[0], "", ""
            elif measure:
                am = re.search(r"AMENDMENT NO\.\s*(\d+)", title, re.I)
                office = (f"Constitutional Amendment {am.group(1)}"
                          if am else _title(title))
                dist, party = "", ""
            else:
                office, dist = normalize_office(title)
                party = None  # per-candidate below
            # candidate list: strip 'NAME (PARTY)' suffixes
            cand_names = []
            for c in cands:
                cm = re.match(r"(.+?)\s*\((REP|DEM|LIB|GRN|GREEN|"
                              r"REP\+DEM|)[^)]*\)\s*$", c, re.I)
                nm = cm.group(1).strip() if cm else c.strip()
                nm = re.sub(r"\\n.*$", "", nm).strip()
                nm = re.sub(r"\s*\d+\s*$", "", nm)  # OCR vote fragment
                nm = re.sub(r"\s+", " ", nm)
                cand_names.append(nm.upper())
            _CAND_FIX = {"MIKE BERNSKOETT ER": "Mike Bernskoetter",
                         "MIKE BERNSKOETTER": "Mike Bernskoetter"}
            cand_names = [_CAND_FIX.get(c, c) for c in cand_names]
            # a trailing 'WRITE IN' column is the write-in candidate
            wi_col = None
            if "WRITE IN" in cand_names or "WRITE-IN" in cand_names:
                wi_col = next(i for i, c in enumerate(cand_names)
                              if c.startswith("WRITE"))
                cand_names[wi_col] = "Write-Ins"
            if measure:
                cand_names = [c.upper() for c in cand_names]
            for cells in tbl[hdr_i + 1:]:
                lab = cells[0].strip()
                vals = cells[1:]
                digits = _henry_digits(vals)
                if not lab or lab.lower() in ("total", "jurisdiction wide"):
                    continue
                prec = (("ABSENTEE" if lab.upper() == "ABSENTEE" else "")
                        or _canon_prec(lab))
                v = _row_votes(vals, 0)
                votes = v[2:] if v else []
                reg, tv = v[0], v[1]
                n_with_wi = len(cand_names)
                n_named = n_with_wi - (1 if wi_col is not None else 0)
                if len(votes) == n_with_wi:
                    pass
                elif len(votes) == n_named and wi_col is not None:
                    # OCR dropped the WRITE IN column's cells; the print
                    # carries them as Total Votes minus the named sum
                    deficit = tv - sum(votes)
                    if deficit < 0:
                        print(f"  [!] p{page:03d} {prec} {title!r}: negative "
                              f"write-in deficit {deficit}")
                        continue
                    votes = votes + [deficit]
                elif len(votes) == n_named:
                    votes = votes + [0]  # absent write-in column
                else:
                    print(f"  [!] p{page:03d} {prec} {title!r}: bad shape "
                          f"value tokens={len(votes)} expect "
                          f"{n_with_wi} digits={digits}")
                    continue
                if tv and sum(votes) > tv:
                    print(f"  [!] p{page:03d} {prec} {title!r}: votes "
                          f"{votes} > Total Votes {tv}")
                for ci, cnd in enumerate(cand_names):
                    if retain and cnd in ("YES", "NO"):
                        rows.append(["Cole", prec, retain[0], "",
                                     f"{cnd.title()} Votes",
                                     _cert_judge(cert, retain[0]), votes[ci]])
                    elif retain:
                        continue
                    elif measure:
                        if cnd in ("YES", "NO"):
                            rows.append(["Cole", prec, office, dist, "",
                                         cnd, votes[ci]])
                    elif cand_names[ci] == "Write-Ins":
                        rows.append(["Cole", prec, office, dist or "",
                                     "WI", "Write-Ins", votes[ci]])
                    else:
                        pty = _hdr_party(cands[ci]) if party is None else party
                        rows.append(["Cole", prec, office, dist or "", pty,
                                     _title(cand_names[ci]), votes[ci]])
    return rows, cert


_HDRCAND_RE = re.compile(r"(REP|DEM|LIB|GRN|GREEN|CST|IND)\s*\)\s*$")


def _hdr_party(c):
    m = _HDRCAND_RE.search(c)
    if not m:
        return ""
    return normalize_party(m.group(1))


def _cert_judge(cert, office):
    for (o, d, pty, cnd) in cert:
        if o == office.lower() and pty == "Yes Votes":
            return cnd
    return ""


def main():
    rows, cert = parse_cole_general()
    rows, _ren = _reconcile_names(rows, cert, "Cole")
    bad, msgs = crosscheck(rows, cert, "Cole")
    print("\n".join(m for m in msgs if not m.startswith("  [?]")))
    nq = sum(1 for m in msgs if m.startswith("  [?]"))
    if nq:
        print(f"  [?] {nq} rows not in certified file (local contests etc.)")
    for k in reverse_check(rows, cert, "Cole"):
        print(f"  [MISSING from CSV] {k}")
    out = os.path.join(OUT_DIR, f"{ELECTION}__{county_slug('Cole')}__precinct.csv")
    write_csv(out, rows)
    n_prec = len(set(r[1] for r in rows))
    print(f"  wrote {out} ({len(rows)} rows, {n_prec} precincts), "
          f"crosscheck mismatch(es): {bad}")
    return bad


if __name__ == "__main__":
    sys.exit(main())
