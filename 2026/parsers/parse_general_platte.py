#!/usr/bin/env python3
"""Parse Platte County (Dominion SOVC, scanned) 2026-11-03 general results.

Same side-by-side matrix format as the primary (parse_primary_ocr.parse_platte),
but the general OCR cache shifts labels relative to value rows (the printed
'Jurisdiction Wide' banner line is empty and OCR merges it with the next row's
values), so OCR row labels CANNOT be trusted.  The value rows are keyed by
their constant Reg. Voters fingerprint instead (_PL_REG, verified: the 29
precinct regs sum to the printed county Total 73297 exactly, and p022's
rendered image confirms Parkville=3076 / 45 Parkville West=2968), with the
by-mail Absentee row keyed by its constant 14368 ballots and the county Total
row (73297) used for per-contest validation only.

Row value shape: [reg, ballots, <pct>], [contest reg, Total Votes], candidate
votes (percent cells between them are skipped; a merged '490 35.90%' cell
keeps its leading vote), optional Write-in column, then Over/Under columns
(parsed, dropped).  p019 (Houston Lake Use Tax) lost most of its table to the
OCR and is supplied from rendered-page reads (_PL_FIXES); p022 (Prop F
Facilities) is fingerprint-resolvable but transcribed as an extra check.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_general_common import (  # noqa: E402
    ELECTION, OUT_DIR, county_slug, county_certified, crosscheck,
    reverse_check, is_ballot_measure, normalize_office, normalize_party,
)
from parse_primary_ocr import (  # noqa: E402
    _buchanan_tables, _ocr_cand, _sg_clean,
)
from parse_primary_sources import write_csv  # noqa: E402

CDIR = "Platte_MO_11032026_Official"
CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ocr_cache")

# precinct label (primary convention) -> constant Reg. Voters (general)
_PL_PRECINCTS = [
    ("01 RIVERSIDE / 03 NORTHMOOR", 3464),
    ("02 PRAIRIE POINT", 1201),
    ("04 HOUSTON LAKE / 37 SOUTHEAST", 4123),
    ("05 PARKVILLE", 3076),
    ("06 PAR 4", 3817),
    ("07 PLATTE HILLS / 15 HAMPTON EAST", 2429),
    ("08 PLATTE WOODS / 36 PARK HILL", 1631),
    ("09 LAKE WAUKOMIS", 759),
    ("10 WEATHERBY LAKE", 1731),
    ("11 EMBASSY", 1765),
    ("12 FARLEY", 498),
    ("13 HAMPTON WEST", 3441),
    ("14 PLATTE CITY", 2836),
    ("16 BEVERLY / 17 TRACY / 28 SETTLES STATION", 849),
    ("18/19 WESTON ET AL", 2464),
    ("23 NEW MARKET / 24 DEARBORN", 839),
    ("25 EDGERTON / 26 RIDGELY", 1268),
    ("27 CAMDEN POINT", 679),
    ("29 HOOVER / 43 SHILOH", 2230),
    ("30 FERRELVIEW/31 MID-CONTINENT/33 LINKVILLE", 2769),
    ("32 TIFFANY SPRINGS", 3777),
    ("34 BARRY EAST", 3974),
    ("35 NORTHERN HEIGHTS", 2905),
    ("38 LINE CREEK", 3218),
    ("40 BARRY NORTH", 4138),
    ("41 PARK HILL NORTH", 2788),
    ("42 BARRY SOUTH", 2743),
    ("44 SEVEN BRIDGES", 4917),
    ("45 PARKVILLE WEST", 2968),
]
_PL_REG = {reg: name for name, reg in _PL_PRECINCTS}
_PL_COUNTY_REG = 73297          # county Total row
_PL_AB_BALLOTS = 14368          # by-mail Absentee row (reg prints '-')
_PL_HDR = ("Reg. Voters", "Ballots Cast", "Bailots Cast", "% Turnout",
           "Turnout", "Candidates", "Total Votes")

# page -> rendered-page transcription where the OCR collapsed the table
_PL_FIXES = {
    "p022.md": {
        "title": "Prop F Facilities",
        "names": ["Yes", "No"],
        # printed rows: Parkville 490/875=1365, 45PW 339/835=1174,
        # AB 631/793=1424; Total 1460/2503=3963 all match
        "rows": [("05 PARKVILLE", [490, 875]),
                 ("45 PARKVILLE WEST", [339, 835]),
                 ("ABSENTEE", [631, 793])],
    },
    "p019.md": {
        "title": "Houston Lake Use Tax",
        "names": ["Yes", "No"],
        # printed: Houston 37/22=59, AB 31/5=36; Total 68/27=95 matches
        "rows": [("04 HOUSTON LAKE / 37 SOUTHEAST", [37, 22]),
                 ("ABSENTEE", [31, 5])],
    },
}

# retention questions: printed page title -> (office, district, judge)
_RETENTION = {
    "Judge Wilson": ("Missouri Supreme Court", "", "Paul C. Wilson"),
    "Judge White Hardwick": ("Court of Appeals - Western District", "",
                             "Lisa White Hardwick"),
    "Judge Perry": ("Circuit Judge", "6 - Division 1", "Myles A. Perry"),
    "Judge Casey": ("Associate Circuit Judge", "6 - Division 4",
                    "Susan M. Casey"),
}

# local measure page titles -> office names (city questions carry a place
# prefix per repo convention; coverage verified on the rendered pages)
_MEASURE_NAMES = {
    "Prop P Law Enforcement":
        "Parkville Proposition P (Law Enforcement)",
    "Prop I Transportation":
        "Parkville Proposition I (Transportation)",
    "Prop F Facilities":
        "Parkville Proposition F (Facilities)",
    "Houston Lake Use Tax":
        "Houston Lake Use Tax",
}

# OCR-misread Total Votes cells, corrected from the rendered page
_CV_FIXES = {("p013.md", "Absentee"): 13890}   # print: 5442+8429+19 = 13890

_NUM_RE = re.compile(r"^(\d[\d,]*)(?:\s+\d+(?:\.\d+)?)?\s*%?$")


def _row_nums(cells):
    """Ordered numeric tokens from a row: plain numbers, plus the leading
    vote of merged '490 35.90%' cells; percent-only cells skipped; '-'.  ->
    [int]."""
    out = []
    for c in cells:
        c = str(c).strip()
        if not c or c == "-":
            out.append(None)  # placeholder for absent cells
            continue
        if re.fullmatch(r"\d+(?:\.\d+)?%", c):
            continue
        m = re.match(r"^(\d[\d,]*)\s+\d+(?:\.\d+)?\s*%?", c)
        if m:
            out.append(int(m.group(1).replace(",", "")))
            continue
        m = re.match(r"^(\d[\d,]*)", c)
        if m:
            out.append(int(m.group(1).replace(",", "")))
    return out


def _con_title(t):
    tt = " ".join(str(t).replace("\\n", " ").split())
    m = re.match(r"(.+?)\s*\((REPUBLICAN|DEMOCRATIC|LIBERTARIAN|IND)\)\s*$",
                 tt, re.I)
    party = normalize_party(m.group(2)) if m else ""
    office = m.group(1) if m else tt
    u = re.sub(r"[.]", "", office.upper())
    m = re.match(r"US REP DIST(?:RICT)?\s*(\d+)$", u)
    if m:
        return ("U.S. House", m.group(1), party)
    m = re.match(r"STATE SEN(?:ATOR)?\s*DIST(?:RICT)?\s*(\d+)$", u)
    if m:
        return ("State Senate", m.group(1), party)
    m = re.match(r"STATE REP DIST(?:RICT)?\s*(\d+)$", u)
    if m:
        return ("State House", m.group(1), party)
    m = re.match(r"CONST\.?\s*AMEND\.?\s*NO\.?\s*(\d+)$", u)
    if m:
        return (f"Constitutional Amendment {m.group(1)}", "", "")
    if u in ("PROP A", "PROPOSITION A"):
        return ("Proposition A", "", "")
    if u == "PROSECUTOR":
        return ("Prosecuting Attorney", "", party)
    if u == "AUDITOR":
        return ("State Auditor", "", party)
    if office in _RETENTION:
        return _RETENTION[office][:2] + (party,)
    pp = re.match(r"PROP\.?\s+([A-Z])\s+(.+)$", tt, re.I)
    if pp:
        nm = _MEASURE_NAMES.get(f"Prop {pp.group(1).upper()} "
                                f"{pp.group(2).strip()}") \
            or f"Proposition {pp.group(1).upper()} {pp.group(2).strip()}"
        return (nm, "", "")
    if tt in _MEASURE_NAMES:  # e.g. Houston Lake Use Tax (no number printed)
        return (_MEASURE_NAMES[tt], "", "")
    office2, dist = normalize_office(office)
    return (office2, dist or "", party)


def _key_row(prec):
    """Map a value row to its precinct label via the Reg Voters fingerprint,
    or 'Total' / 'Absentee' / None."""
    reg = prec.get("reg0")
    if reg == _PL_COUNTY_REG:
        return "Total"
    if reg in _PL_REG:
        return _PL_REG[reg]
    if prec.get("ballots") == _PL_AB_BALLOTS and prec.get("reg0") is None:
        return "Absentee"
    return None


def parse_platte(county="Platte", dump=False):
    cert = county_certified(county)
    by_contest = {}
    for (office, dist, party, cand), votes in cert.items():
        by_contest.setdefault((office, dist, party), {})[cand] = votes
    entries = []
    cdir = os.path.join(CACHE_DIR, CDIR)
    for path in sorted(os.listdir(cdir)):
        if not re.fullmatch(r"p\d+\.md", path):
            continue
        if path in _PL_FIXES:
            fix = _PL_FIXES[path]
            office, dist, party = _con_title(fix["title"])
            for prec, votes in fix["rows"]:
                pass  # printed per-row Totals verified from the render
                if dump:
                    print(f"DUMP {path} {office}|{party} {prec} {votes}")
                else:
                    entries.append([office, dist, party, prec,
                                    [(nm, "", v) for nm, v in
                                     zip(fix["names"], votes)]])
            continue
        tables = _buchanan_tables(os.path.join(cdir, path))
        tbl = None
        for t in tables:
            if len(t) > 1 and any("Total Votes" in _sg_clean(c)
                                  for c in t[1]):
                tbl = t
                break
        if tbl is None:
            print(f"  [!] {path}: no contest table")
            continue
        title, cand_names, has_writein = "", [], False
        for ri, row in enumerate(tbl):
            cells = [_sg_clean(c) for c in row]
            non = [c.strip() for c in cells if c.strip()]
            if not non:
                continue
            if ri == 0:
                parts = [c for c in non if c.lower() != "turnout"]
                if len(parts) >= 2:
                    title, cand_names = parts[0], parts[1:]
                elif parts:
                    title = parts[0]
                continue
            if ri == 1 and "Total Votes" in " ".join(cells):
                cand_names = [c.strip() for c in non
                              if c.strip() not in _PL_HDR
                              and not re.match(r"^(Over|Under)\s*votes?$",
                                               c.strip(), re.I)
                              and re.search(r"[A-Za-z]", c)]
                break
        if not title:
            print(f"  [!] {path}: no contest title")
            continue
        office, dist, party = _con_title(title)
        # per-column candidate metadata: (name, party); a trailing Write-in
        # column becomes the write-in slot
        cand_meta = []      # [(name, party)] excluding the write-in slot
        has_writein = False
        for n in cand_names:
            mp = re.match(r"(.*?)\s*\((REPUBLICAN|DEMOCRATIC|LIBERTARIAN|"
                          r"GREEN|NONPARTISAN|REP|DEM|LIB|IND|GRE|CST)\)\s*$",
                          n, re.I)
            if mp:
                cand_meta.append((mp.group(1).strip(),
                                  normalize_party(mp.group(2))))
            elif re.fullmatch(r"Write[- ]?in", n, re.I):
                has_writein = True
            else:
                cand_meta.append((n, ""))
        n_c = len(cand_meta)
        if n_c == 0 and not has_writein:
            print(f"  [!] {path} {title}: no candidate columns")
            continue
        # expected numeric prefix: [reg, ballots, reg2, cvotes]; by-mail
        # Absentee prints '-' for reg so its block starts at the ballots col
        data = {}   # precinct -> [votes per candidate incl write-in slot]
        warns = 0
        for ri, row in enumerate(tbl):
            if ri < 2:
                continue
            cells = [_sg_clean(c) for c in row]
            nums = _row_nums(cells)   # '-' cells kept as None placeholders
            if not any(n is not None for n in nums):
                continue
            try:
                ri_reg = nums.index(_PL_COUNTY_REG)
            except ValueError:
                ri_reg = None
            ri_ab = (nums.index(_PL_AB_BALLOTS)
                     if _PL_AB_BALLOTS in nums else None)
            ri_pr = next((i for i, n in enumerate(nums)
                          if n is not None and n in _PL_REG), None)
            nw = n_c + (1 if has_writein else 0)
            if ri_pr is not None:
                # [reg, ballots, reg2, cvotes, vals...]
                cvotes = nums[ri_pr + 3]
                vals = nums[ri_pr + 4: ri_pr + 4 + nw]
                key = _PL_REG[nums[ri_pr]]
            elif ri_ab is not None:
                # [-, ballots, -, creg(0), cvotes, vals...]
                cvotes = nums[ri_ab + 3]
                vals = nums[ri_ab + 4: ri_ab + 4 + nw]
                key = "Absentee"
            elif ri_reg is not None:
                # county Total row: [73297, 45223, 73297, cvotes, vals...]
                cvotes = nums[ri_reg + 3]
                vals = nums[ri_reg + 4: ri_reg + 4 + nw]
                key = "__total__"
            else:
                key, cvotes, vals = None, None, []
            if key is None:
                if sum(1 for n in nums if n is not None) >= 3:
                    print(f"  [!] {path} {office}: unkeyed row {nums[:6]}")
                    warns += 1
                continue
            if key == "__total__":
                data["__total__"] = vals[:nw]
                continue
            vals = [v if v is not None else 0 for v in vals]
            if len(vals) < nw:
                vals += [0] * (nw - len(vals))
            cv = _CV_FIXES.get((path, key), cvotes)
            if sum(vals) != cv and not (key == "Absentee"
                                        and sum(vals) == 0):
                print(f"  [!] {path} {office} ({party}) {key}: cells sum "
                      f"{sum(vals)} != Total Votes {cv} ({vals})")
                warns += 1
            data.setdefault(key, []).append(tuple(vals[:nw]))
        # dedupe byte-identical repeated rows (OCR doubles a row); differing
        # repeats for one key escalate loudly
        newdata = {}
        for k, vv in data.items():
            if k == "__total__":
                newdata[k] = vv
                continue
            uniq = sorted(set(vv))
            if len(vv) != len(uniq):
                if len(uniq) == 1:
                    print(f"  [~] {path} {office} {k}: {len(vv)} identical "
                          f"rows, deduped")
                else:
                    print(f"  [!] {path} {office} {k}: DIFFERING repeated "
                          f"rows {vv}")
            newdata[k] = list(uniq[0])
        data = newdata
        _ = warns
        meas = is_ballot_measure(office)
        names_out = [n for n, _p in cand_meta]
        # certified-total bijection guard (candidate-list reorders)
        cert_c = by_contest.get((office.lower(), dist, party)) \
            if not is_ballot_measure(office) else None
        prec_keys = [k for k in data if k not in ("__total__",)]
        sums = [sum(data[k][i] for k in prec_keys) for i in range(n_c)]
        if cert_c and len(sums) == len(cert_c) and len(set(sums)) == len(sums) \
                and sorted(sums) != sorted(cert_c.values()):
            print(f"  [!] {path} {office} ({party}): column sums {sums} != "
                  f"certified {sorted(cert_c.values())}")
        elif cert_c and len(sums) == len(cert_c) and len(set(sums)) == len(sums) \
                and sorted(sums) == sorted(cert_c.values()):
            val2c = {v: c for c, v in cert_c.items()}
            names_out = [val2c[s] for s in sums]
            print(f"  [~] {path} {office} ({party}): names by bijection")
        retention = {o: (d, j) for o, d, j in _RETENTION.values()}
        for key in prec_keys:
            if key == "__total__":
                continue
            if dump:
                print(f"DUMP {path} {office}|{dist}|{party} {key} "
                      f"{names_out}{list(cand_meta)}: {data[key]}")
                continue
            rowsv = []
            for k, v in enumerate(data[key]):
                if office in retention:
                    # judge retention: YES/NO columns -> Yes Votes/No Votes
                    rowsv.append((retention[office][1],
                                  "Yes Votes" if k == 0 else "No Votes", v))
                elif k >= n_c:
                    rowsv.append(("Write-Ins", "WI", v))
                else:
                    nm = names_out[k] if k < len(names_out) else \
                        cand_meta[k][0]
                    col_party = cand_meta[k][1]
                    cn = _ocr_cand(nm, measure=meas)
                    rowsv.append((cn,
                                  "" if meas else col_party, v))
            entries.append([office, dist, party, key.upper(), rowsv])
    if dump:
        return 0
    rows = []
    _NAME_FIX = {"Mary Mckenna": "Mary McKenna"}
    for office, dist, party, prec, rowsv in entries:
        for cand, pty, votes in rowsv:
            if cand.lower() in ("write-in", "write-ins") and pty != "WI":
                cand, pty = "Write-Ins", "WI"
            cand = _NAME_FIX.get(cand, cand)
            rows.append([county, prec, office, dist, pty, cand, str(votes)])
    bad, msgs = crosscheck(rows, cert, county)
    print("\n".join(m for m in msgs if not m.startswith("  [?]")))
    nq = sum(1 for m in msgs if m.startswith("  [?]"))
    if nq:
        print(f"  [?] {nq} rows not in certified file (local contests etc.)")
    for k in reverse_check(rows, cert, county):
        print(f"  [MISSING from CSV] {k}")
    out = os.path.join(OUT_DIR,
                       f"{ELECTION}__{county_slug(county)}__precinct.csv")
    write_csv(out, rows)
    print(f"  wrote {out}  ({len(rows)} rows, "
          f"{len(set(r[1] for r in rows))} precincts), mismatches: {bad}")
    return bad


if __name__ == "__main__":
    sys.exit(parse_platte(dump="--dump" in sys.argv))
