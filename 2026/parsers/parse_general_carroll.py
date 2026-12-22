#!/usr/bin/env python3
"""Parse the Carroll County (Dominion "Precinct Summary Report", scanned)
2026-11-03 general election OCR cache into an OpenElections CSV.

26 OCR pages = 13 sections of 2 pages (12 election-day precincts + Absentee).
Each contest is one markdown table: title row(s), a Total Votes row (the
'Vote For 1' line may merge into it), then candidate rows
'NAME (PARTY) | votes | pct'.  The OCR merges adjacent candidate rows into
one (names '\n'-joined, votes space-joined) and sometimes strands the
second candidate's votes in a following name-less row.

The precinct banner is an image the OCR dropped on 9 of 13 sections; names
were read visually from /tmp renders of the source PDF's even pages and are
hardcoded below, keyed by the section's (Registered Voters, Ballots) pair.

Run:  uv run 2026/parsers/parse_general_carroll.py
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_general_common import (  # noqa: E402
    county_certified, crosscheck, reverse_check, guess_retention_office,
    retention_pairs, output_path, ELECTION,
)
from parse_primary_sources import (  # noqa: E402
    is_ballot_measure, normalize_office, titlecase_name, write_csv,
)

CACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "ocr_cache", "Carroll_MO_Official_Results_by_Precinct_11_03_26")
COUNTY = "Carroll"

# section (rv, ballots) -> printed precinct name (read from page renders;
# four banners the OCR kept: p004, p008 (as 'EGYPT II/EGYPT II/PRAIRIE' --
# the 120dpi render reads EGYPT I/EGYPT II/PRAIRIE), p020, p022, p026 inline)
SECTION_NAMES = {
    ("743", "278"): "Carrollton WD I",
    ("1,161", "381"): "Carrollton WD II and III",
    ("866", "378"): "Carrollton IV",
    ("785", "366"): "Egypt I/Egypt II/Prairie",
    ("177", "80"): "DeWitt",
    ("414", "192"): "Hill/Stokes Mound",
    ("466", "196"): "Hurricane",
    ("386", "182"): "Leslie/Van Horn",
    ("363", "161"): "Moss Creek/Wakenda/Trotter",
    ("269", "100"): "Ridge/Rockford",
    ("271", "141"): "Combs/Eugene",
    ("247", "130"): "Washington/Fairfield",
    ("0", "381"): "Absentee",
}

_RV_RE = re.compile(r"Registered Voters ([\d,]+) - Total Ballots ([\d,]+)")
_BANNER_RE = re.compile(r"Election Results Nov\.\s*(?:\\n|\n)?\s*([^\n\\]*?)"
                        r"\s*(?:\\n|\n)?\s*(?:Official|\\n|$)")
_TOTV_RE = re.compile(r"Total Votes")
_NUM_RE = re.compile(r"^[\d,]+$")
_PCTSPLIT = re.compile(r"[\d.,]+%?")


def _tables(path):
    with open(path) as f:
        md = f.read()
    out = []
    for m in re.finditer(r"<table[^>]*>.*?</table>", md):
        tbl = []
        for row in re.finditer(r"<tr[^>]*>(.*?)</tr>", m.group(0)):
            cells = [c.strip() for c in
                     re.findall(r"<td[^>]*>(.*?)</td>", row.group(1))]
            tbl.append(cells)
        out.append(tbl)
    return out


def _clean(cell):
    # cell text may hold HTML-ish '\\n' escapes from the OCR markdown
    return re.sub(r"<[^>]+>", "", str(cell)).strip()


def _split_names(cell):
    raw = _clean(cell).replace("\\n", "\n")
    return [p.strip() for p in raw.split("\n") if p.strip()]


def _nums(cell):
    """Pure numeric tokens; percent tokens ('8.23%', '372' inside a pct cell)
    are dropped so percents never become votes."""
    out = []
    for t in _clean(cell).replace("\\n", " ").split():
        t = t.strip("%").replace(",", "").rstrip(".")
        if t.isdigit():
            out.append(t)
    return out


def parse():
    # group pages into sections by consecutive identical (rv, ballots)
    sections = []  # (label, [page_paths])
    for i in range(1, 27):
        path = os.path.join(CACHE, f"p{i:03d}.md")
        md = open(path).read()
        m = _RV_RE.search(md)
        key = (m.group(1), m.group(2))
        if sections and sections[-1][0] == key:
            sections[-1][1].append(path)
        else:
            sections.append((key, [path]))
    assert len(sections) == 13, [k for k, _ in sections]

    cert_rows = {}
    import csv as _csv
    from parse_general_common import CERTIFIED_PATH, county_slug
    with open(CERTIFIED_PATH, newline="") as f:
        for r in _csv.DictReader(f):
            if county_slug(r["county"]) == county_slug(COUNTY):
                cert_rows[(r["office"].lower(), r["district"], r["party"],
                           r["candidate"].lower())] = int(r["votes"])
    ret_pairs = retention_pairs(COUNTY)

    rows = []       # [precinct, office, district, party, candidate, votes]
    warns = []

    for key, paths in sections:
        precinct = SECTION_NAMES.get(key)
        if precinct is None:
            raise SystemExit(f"unknown section {key}")
        if paths[-1] == paths[0] or len(paths) < 2:
            warns.append(f"  [!] section {precinct}: {len(paths)} page(s)")
        for path in paths:
            for tbl in _tables(path):
                flat = [[_clean(c) for c in r] for r in tbl]
                joined = " ".join(" ".join(r) for r in flat)
                if "Precinct Summary Report" in joined:
                    b = _BANNER_RE.search(joined.replace("\n", " "))
                    # the Egypt I/II banner: the OCR reads the printed
                    # 'EGYPT I/EGYPT II/PRAIRIE' as '...II/EGYPT II...';
                    # verified from the 120dpi render, so that one is accepted
                    bn = (b.group(1).strip().upper().replace("EGYPT II/EGYPT II",
                                                             "EGYPT I/EGYPT II")
                          if b else "")
                    if bn and bn != precinct.upper():
                        warns.append(f"  [!] {precinct}: banner says "
                                     f"{b.group(1).strip()!r}")
                    continue
                if "Registered Voters" in joined and "Total Ballots" in joined:
                    continue
                # contest table: walk rows (a <table> may hold several
                # contests; titles after candidates start a new contest)
                def _flush():
                    _emit(precinct, title_lines, total, cands, rows, warns,
                          ret_pairs)
                title_lines, total = [], None
                cands = []       # [name, party, votes]
                pending = []     # indices of candidates awaiting votes
                for cells in flat:
                    first = cells[0]
                    if not first:
                        # empty-first-cell numeric row ('| 6 | 1.82%'):
                        # fill pending candidates instead of skipping
                        nums_row = []
                        for c in cells:
                            for tok in _clean(c).split():
                                if tok.endswith("%"):
                                    continue
                                t2 = tok.strip("%").replace(",", "").rstrip(".")
                                if t2.isdigit():
                                    nums_row.append(int(t2))
                        if nums_row and pending:
                            for v in nums_row:
                                if not pending:
                                    break
                                idx = pending.pop(0)
                                cands[idx][2] = int(v)
                        elif nums_row and cands:
                            warns.append(f"  [!] {precinct} "
                                         f"{' '.join(title_lines)!r}: orphan "
                                         f"votes {nums_row} unassigned (a)")
                        continue
                    if re.match(r"^Vote For\s*\d+$", first):
                        title_lines.append(first)  # metadata, never a candidate
                        continue
                    if "Total Votes" in first or "Total Votes" in " ".join(cells):
                        if total is not None:
                            continue  # next contest's TV already handled
                        nums = [_nums(c)[0] for c in cells if _nums(c)
                                and "Total Votes" not in c]
                        total = int(nums[0]) if nums else None
                        continue
                    if re.fullmatch(r"[\d,]+", _clean(first)):
                        # orphan numeric row ('13 | 8.23%'): fill pending
                        nums_row = []
                        for c in cells:
                            for tok in _clean(c).split():
                                if tok.endswith("%"):
                                    continue  # percent token, never a vote
                                t2 = tok.strip("%").replace(",", "").rstrip(".")
                                if t2.isdigit():
                                    nums_row.append(int(t2))
                        for v in nums_row:
                            if not pending:
                                warns.append(f"  [!] {precinct} {' '.join(title_lines)!r}: "
                                             f"orphan votes {v} unassigned")
                                break
                            idx = pending.pop(0)
                            cands[idx][2] = int(v)
                        continue
                    if len(cells) == 1 or not any(_nums(c) for c in cells[1:]):
                        # title line (titles may contain district numbers):
                        # new contest if one is already open
                        if title_lines and (cands or total is not None):
                            _flush()
                            title_lines, total = [], None
                            cands, pending = [], []
                        title_lines.extend(_split_names(first))
                        continue
                    # candidate row
                    names = _split_names(first)
                    if not names:
                        continue
                    votes = []
                    for c in cells[1:]:
                        for tok in _clean(c).replace("\\n", " ").split():
                            if tok.endswith("%"):
                                continue  # percent token, never a vote
                            t2 = tok.strip("%").replace(",", "").rstrip(".")
                            if t2.isdigit():
                                votes.append(int(t2))
                            else:
                                warns.append(f"  [.] {precinct} "
                                             f"{' '.join(title_lines)!r}: "
                                             f"unparsable cell {tok!r}")
                    base = len(cands)
                    for k, nm in enumerate(names):
                        party = ""
                        pm = re.search(r"\((REP|DEM|LIB|GRE|GRN|IND|CST|"
                                       r"PET|NON)\)$", nm)
                        if pm:
                            party = pm.group(1).upper().replace("GRN", "GRE")
                            nm = nm[:pm.start()].strip()
                        votes_v = votes[k] if k < len(votes) else None
                        cands.append([nm, party, votes_v])
                        if votes_v is None:
                            pending.append(base + k)
                    if len(votes) > len(names):
                        warns.append(f"  [!] {precinct} {' '.join(title_lines)!r}: "
                                     f"{len(votes)-len(names)} extra votes "
                                     f"({votes}) with {names}")
                _emit(precinct, title_lines, total, cands, rows, warns,
                      ret_pairs)
    return rows, warns, cert_rows


def _looks_title(cells):
    """A row continuing the contest title (no votes/percent anywhere)."""
    rest = " ".join(_clean(c) for c in cells)
    if _nums(rest):
        return False
    return True


_PARTY = {"REP": "REP", "DEM": "DEM", "LIB": "LIB", "GRE": "GRE",
          "IND": "IND", "CST": "CST", "PET": "PET", "NON": ""}


def _emit(precinct, title_lines, total, cands, rows, warns, ret_pairs):
    title = " ".join(t for t in title_lines
                     if t and not t.lower().startswith("vote for")).strip()
    # drop Total/Votes residues that leaked into title lines
    title = re.sub(r"\s*Total\s*Votes?\s*$", "", title, flags=re.I).strip()
    if not cands and total is None:
        return
    vt = sum(c[2] for c in cands if c[2] is not None)
    if total is not None and vt != total:
        warns.append(f"  [!] {precinct} {title!r}: rows sum {vt} != printed "
                     f"Total Votes {total}")
    if total is None:
        warns.append(f"  [!] {precinct} {title!r}: no Total Votes anchor")
    for c in cands:
        if c[2] is None:
            warns.append(f"  [!] {precinct} {title!r}: {c!r} never got votes")
    low = title.lower()
    rkey = guess_retention_office(low)
    if rkey and "retain" in low and rkey in ret_pairs:
        office_str, judge = ret_pairs[rkey]
        yn = {c[0].upper(): c[2] for c in cands}
        for lab in ("YES", "NO"):
            if lab in yn and yn[lab] is not None:
                rows.append([precinct, office_str, "",
                             lab.title() + " Votes", judge, yn[lab]])
            else:
                warns.append(f"  [!] {precinct} {title!r}: missing {lab}")
        return
    office, dist = normalize_office(
        re.sub(r"\s*\(Vote for \d+\)\s*$", "", title))
    measure = is_ballot_measure(office)
    for nm, party, votes in cands:
        if votes is None:
            continue
        if nm.upper() in ("WRITE IN", "WRITE-IN", "WRITE IN (UNDECLARED)"):
            rows.append([precinct, office, dist, "WI", "Write-Ins", votes])
            continue
        if nm.upper() in ("YES", "NO"):
            rows.append([precinct, office, dist, "", nm.title(), votes])
            continue
        party = _PARTY.get(party or "", party or "")
        rows.append([precinct, office, dist, party,
                     _ocr_name(titlecase_name(nm)), votes])


_OCR_NAME_FIX = {
    "Judymcneece": "Judy McNeece", "Petals Stanley": "Petal J. Stanley",
}


def _ocr_name(s):
    """Run AFTER titlecase_name (which would re-lowercase Mc surnames)."""
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"\s*,\s*", ", ", s)
    fixed = _OCR_NAME_FIX.get(s.replace(" ", "").lower())
    if fixed:
        return fixed
    return re.sub(r"\bMc([a-z])", lambda m: "Mc" + m.group(1).upper(), s)


def main():
    rows, warns, cert_rows = parse()
    full = [[COUNTY] + r for r in rows]
    out = output_path(COUNTY)
    write_csv(out, full)
    precincts = sorted(set(r[1] for r in full))
    print(f"{COUNTY}: {len(full)} rows, {len(precincts)} precincts -> {out}")
    for w in warns:
        print(w)
    cert = county_certified(COUNTY)
    bad, msgs = crosscheck(full, cert, COUNTY)
    for m in msgs:
        if m.startswith("  [=]") or m.startswith("  [X]"):
            print(m)
    nq = sum(1 for m in msgs if m.startswith("  [?]"))
    if nq:
        print(f"  [?] {nq} rows not in certified file (local contests etc.)")
    miss = reverse_check(full, cert, COUNTY)
    for k in miss:
        print(f"  [MISSING] {k}")
    return bad


if __name__ == "__main__":
    sys.exit(main())
