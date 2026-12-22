#!/usr/bin/env python3
"""Core parser for the Dominion "Precinct Summary Report" two-up layout
(2026-11-03 general: Ralls, Christian).

Layout per page: centered report header (top < 100: county banner, Date/Time,
"Election Results", "Page N/M", precinct name, "Official Results",
"Registered Voters N - Total Ballots M : pct"), then contests in two columns
(left x0 < 300, right >= 300).  Within a column each contest reads: title
line(s) (ALL CAPS, may wrap), "Vote For 1", "Total Votes N", candidate rows
"NAME (PARTY)  votes  pct%" (the (PARTY) token may wrap onto the next line),
optional Undervote/Overvote rows.  YES/NO rows carry no party (retention
questions, amendments, propositions).

A contest may spill across pages within a precinct; state is kept per
precinct across its pages and flushed at section end.
"""
import csv
import os
import re

from natural_pdf import PDF

from parse_general_common import (  # noqa: E402,F401
    county_certified, county_slug, crosscheck, reverse_check, output_path,
    guess_retention_office,
)
from parse_primary_sources import (  # noqa: E402,F401
    clean_candidate, is_ballot_measure, normalize_office, titlecase_name,
)

SRC_DIR = os.path.expanduser("~/code/openelections-sources-mo/2026/general")
CERTIFIED_CSV = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "2026", "20261103__mo__general__county.csv")

_PARTY = {"REP": "REP", "DEM": "DEM", "LIB": "LIB", "GRN": "GRE",
          "GREEN": "GRE", "CST": "CST", "IND": "IND", "WI": "WI",
          "PRO": "PRO", "NON": ""}
_CERT_OFFICE_FALLBACK = {
    "missouri supreme court": "Missouri Supreme Court",
    "court of appeals - eastern district": "Court of Appeals - Eastern District",
    "court of appeals - western district": "Court of Appeals - Western District",
    "court of appeals - southern district": "Court of Appeals - Southern District",
}


def _sheet_lines(page):
    """-> (left_lines, right_lines, header_els [(top,x0,text)])."""
    els = [(e.x0, e.top, (e.text or "").strip())
           for e in page.find_all("text") if (e.text or "").strip()]
    header = [(t, x0, s) for x0, t, s in els if t < 100]
    header.sort(key=lambda h: (h[0], h[1]))
    body = [(x0, t, s) for x0, t, s in els if t >= 100]

    cols = ([], [])
    for x0, top, s in sorted(body, key=lambda e: (round(e[1], 1), e[0])):
        c = cols[0 if x0 < 300 else 1]
        if c and abs(c[-1][0] - top) <= 1.2:
            c[-1] = (c[-1][0], c[-1][1] + " " + s)
        else:
            c.append((top, s))
    return [t for _, t in cols[0]], [t for _, t in cols[1]], header


def _precinct_label(header):
    cands = [s for t, x0, s in header if 59 <= t <= 70 and x0 < 300]
    return cands[0] if len(cands) == 1 else str(cands)


_REGVOTERS_RE = re.compile(r"^Registered Voters\s+[\d,]+\s*-\s*Total Ballots", re.I)
_UO_RE = re.compile(r"^(Undervote|Overvote)\b\s*[\d,]*\s*$", re.I)
_VF_RE = re.compile(r"^Vote For\s*\d+$", re.I)
_TOTV_RE = re.compile(r"^Total Votes?\s+([\d,]+)\s*%?$", re.I)
_YN_RE = re.compile(r"^(YES|NO)\s+([\d,]+)\s*%?$", re.I)
_ROW_RE = re.compile(r"^(.+?)(?:\s*\(([A-Za-z]{2,})\))?\s+(\d[\d,]*)(?:\s+([\d.,]+)\s*%?)?$")
_WI_ONLY_RE = re.compile(r"^\(([A-Za-z]{2,})\)$")


def parse_ps(county, filename):
    """-> (rows [[precinct, ...] ...], warns [str])."""
    pdf = PDF(os.path.join(SRC_DIR, filename))
    warns = []
    rows = []
    retention = {}
    judges = {}
    for (office, _d, party, cand) in _certified_rows(county):
        low = office.lower()
        if "supreme court" in low or "court of appeals" in low:
            retention[low] = office
            if party == "Yes Votes":
                judges.setdefault(low, []).append(cand)
    cert = county_certified(county)

    sections = []  # [label, pages]
    for page in pdf.pages:
        _l, _r, header = _sheet_lines(page)
        label = _precinct_label(header)
        if label.startswith("["):
            warns.append(f"  [!] ambiguous precinct header on page: {label}")
        if sections and sections[-1][0] == label:
            sections[-1][1].append(page)
        else:
            sections.append((label, [page]))
    log_pct = [p for p, pg in sections]
    if len(log_pct) != len(set(log_pct)):
        warns.append("  [!] duplicate precinct labels — check page grouping")

    active = None

    def flush():
        nonlocal active
        if not active:
            return
        title = " ".join(active["title"]).strip()
        vt = sum(v for _lab, _p, v in active["rows"])
        if active["total"] is not None and vt != active["total"]:
            warns.append(f"  [!] {precinct} {title!r}: rows sum {vt} != "
                         f"printed Total Votes {active['total']}")
        if not active["rows"]:
            warns.append(f"  [!] {precinct}: title with no rows: {title!r}")
        else:
            _emit(title, active["rows"], precinct, retention, judges, cert,
                  rows, warns)
        active = None

    for precinct, pages in sections:
        active = None
        for page in pages:
            left, right, _hdr = _sheet_lines(page)
            for line in left + right:
                line = line.strip()
                if not line or _REGVOTERS_RE.match(line) or line in _TOTAL_LABELS:
                    continue
                if _UO_RE.match(line):
                    continue
                if _VF_RE.match(line):
                    continue
                if _NUMONLY_RE.match(line):  # stray percent/votes residue
                    warns.append(f"  [.] {precinct}: numeric residue {line!r}")
                    continue
                m = _TOTV_RE.match(line)
                if m:
                    if active is not None and active["total"] is not None:
                        flush()
                        active = None
                    if active is None:
                        active = {"title": [], "total": None, "rows": []}
                    active["total"] = int(m.group(1).replace(",", ""))
                    continue
                m = _YN_RE.match(line)
                if m:
                    if active is None:
                        warns.append(f"  [!] {precinct}: YES/NO row without "
                                     f"title: {line!r}")
                        continue
                    active["rows"].append((m.group(1).title(), None,
                                           int(m.group(2).replace(",", ""))))
                    continue
                m = _ROW_RE.match(line)
                if m and active is not None and active["total"] is not None \
                        and ((active["rows"] and not _title_like(line))
                             or not active["rows"]):
                    label, party = m.group(1).strip(), m.group(2)
                    votes = int(m.group(3).replace(",", ""))
                    active["rows"].append((label, party, votes))
                    continue
                m = _WI_ONLY_RE.match(line)
                if m and active is not None and active["rows"]:
                    last = active["rows"][-1]
                    if last[1] is None:
                        active["rows"][-1] = (last[0], m.group(1), last[2])
                        continue
                # otherwise: title line
                if active is not None and active["rows"]:
                    flush()
                    active = None
                if active is None:
                    active = {"title": [], "total": None, "rows": []}
                active["title"].append(line)
        flush()
    return rows, warns


_TOTAL_LABELS = ("Contest", "Total")
_NUMONLY_RE = re.compile(r"^[\d.,]+%?$")

_TITLE_LIKE_RE = re.compile(
    r"(DISTRICT|JUDGE|QUESTION|PROPOSITION|AMENDMENT|CLERK|COMMISSIONER|"
    r"ATTORNEY|REVENUE|AUDITOR|TREASURER|RECORDER)\b", re.I)


def _title_like(line):
    """A digit-tailed line that is actually a contest title
    ('US REPRESENTATIVE DISTRICT 6')."""
    return bool(_TITLE_LIKE_RE.search(line))



def _certified_rows(county_name):
    out = []
    with open(CERTIFIED_CSV, newline="") as f:
        for r in csv.DictReader(f):
            if county_slug(r["county"]) == county_slug(county_name):
                out.append((r["office"], r["district"], r["party"],
                            r["candidate"]))
    return out


def _emit(title, rows, precinct, retention, judges, cert, out, warns):
    low = title.lower()
    rkey = guess_retention_office(low)
    if rkey and rkey in retention:
        office_str = retention[rkey]
        judge = None
        m = re.search(r"\bJUDGE\s+(\S.*?)\s*$", title.upper())
        if m:
            guess = m.group(1).strip()
            for n in judges.get(rkey, []):
                if n.lower() == guess.lower() \
                        or n.lower().split()[-1] == guess.lower().split()[-1]:
                    judge = n
                    break
        if judge is None:
            name = guess if m else title
            warns.append(f"  [!] {precinct}: retention judge unmatched "
                         f"{name!r} for {office_str!r}")
            judge = titlecase_name(m.group(1)) if m else name
        yesno = {}
        for lab, _p, v in rows:
            yesno[lab.upper()] = v
        for lab in ("YES", "NO"):
            if lab in yesno:
                out.append([precinct, office_str, "",
                            lab.title() + " Votes", judge, yesno[lab]])
            else:
                warns.append(f"  [!] {precinct}: retention {title!r} "
                             f"missing {lab}")
        return
    office, dist = normalize_office(
        re.sub(r"\s*\(Vote for \d+\)\s*$", "", title))
    measure = is_ballot_measure(office)
    for label, party, votes in rows:
        if label.upper() in ("YES", "NO") and party is None:
            if measure:
                out.append([precinct, office, dist, "",
                            label.title(), votes])
            else:
                out.append([precinct, office, dist, "", label.title(), votes])
            continue
        if (party or "").upper() in ("WI", "WRITEIN", "WRITE-IN"):
            out.append([precinct, office, dist, "WI",
                        titlecase_name(label), votes])
            continue
        out.append([precinct, office, dist,
                    _PARTY.get((party or "").upper(), (party or "").upper()),
                    titlecase_name(label), votes])


def run(county, filename, out_filename):
    rows, warns = parse_ps(county, filename)
    full = [[county] + r for r in rows]
    out = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                       "2026", "counties", out_filename)
    from parse_primary_sources import write_csv
    write_csv(out, full)
    precincts = sorted(set(r[1] for r in full))
    print(f"{county}: {len(full)} rows, {len(precincts)} precincts -> {out}")
    for w in warns:
        print(w)
    cert = county_certified(county)
    bad, msgs = crosscheck(full, cert, county)
    for m in msgs:
        if m.startswith("  [=]") or m.startswith("  [X]"):
            print(m)
    miss = reverse_check(full, cert, county)
    for k in miss:
        print(f"  [MISSING] {k}")
    return bad
