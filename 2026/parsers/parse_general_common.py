#!/usr/bin/env python3
"""Shared constants/helpers for parsing the 2026-11-03 general sources.

Same contract as the primary (parse_primary_*): output rows use the
OpenElections precinct schema and every candidate's per-contest sum is
crosschecked against the certified county-totals file
(2026/20261103__mo__general__county.csv, scraped from enr.sos.mo.gov).
"""
import csv
import os
import re
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC_DIR = os.path.expanduser("~/code/openelections-sources-mo/2026/general")
OUT_DIR = os.path.join(ROOT, "2026", "counties")
ELECTION = "20261103__mo__general"
HEADER = ["county", "precinct", "office", "district", "party", "candidate", "votes"]
CERTIFIED_PATH = os.path.join(ROOT, "2026", "20261103__mo__general__county.csv")

from parse_primary_sources import (  # noqa: E402,F401
    _title, clean_candidate, is_ballot_measure, normalize_office,
    normalize_party, titlecase_name, write_csv,
)


def county_slug(name):
    return re.sub(r"[\s.]+", "_", name.strip()).strip("_").lower()


def _int(s):
    s = str(s or "").strip().replace(",", "")
    return int(s) if s.isdigit() else 0


def county_certified(county_name):
    """(office_lower, district, party, candidate_lower) -> certified votes."""
    totals = defaultdict(int)
    with open(CERTIFIED_PATH, newline="") as f:
        for r in csv.DictReader(f):
            if county_slug(r["county"]) == county_slug(county_name):
                totals[(r["office"].lower(), r["district"], r["party"],
                        r["candidate"].lower())] += _int(r["votes"])
    return totals


def county_certified_raw(county_name):
    """[(office, district, party, candidate)] with the certified file's own
    (verbatim-case) spellings, for name/party reconciliation."""
    out = []
    with open(CERTIFIED_PATH, newline="") as f:
        for r in csv.DictReader(f):
            if county_slug(r["county"]) == county_slug(county_name):
                out.append((r["office"], r["district"], r["party"],
                            r["candidate"]))
    return out


# suffix tolerance for candidate keys ("Gray III" vs "Gray 3rd")
_SUF = re.compile(r"\s*\b(jr\.?|sr\.?|ii|iii|iv|2nd|3rd|4th)\s*$", re.I)


def key_norm(k):
    return k[:3] + (_SUF.sub("", k[3]),)


def crosscheck(rows, certified, county):
    """Forward crosscheck of extracted rows against certified county totals."""
    summed = defaultdict(int)
    for r in rows:
        if r[2] in ("Registered Voters", "Ballots Cast"):
            continue
        summed[(r[2].lower(), r[3], r[4], r[5].lower())] += int(r[6])
    msgs, bad, matched = [], 0, 0
    cert_norm = {key_norm(k): v for k, v in certified.items()}
    for key, total in sorted(summed.items()):
        nk = key_norm(key)
        if nk in cert_norm:
            matched += 1
            if cert_norm[nk] != total:
                bad += 1
                msgs.append(f"  [X] {county} {key}: precincts sum {total} != "
                            f"certified {cert_norm[nk]}")
        else:
            msgs.append(f"  [?] {county} not in certified: {key}")
    msgs.append(f"  [=] {county}: {matched} certified candidates checked, "
                f"{bad} mismatch(es)")
    return bad, msgs


def reverse_check(rows, certified, county):
    """Certified keys missing entirely from the extracted rows."""
    summed = defaultdict(int)
    for r in rows:
        if r[2] in ("Registered Voters", "Ballots Cast"):
            continue
        summed[key_norm((r[2].lower(), r[3], r[4], r[5].lower()))] += 1
    missing = []
    for k in certified:
        nk = key_norm(k)
        if nk not in summed:
            missing.append(k)
    return missing


def output_path(county):
    return os.path.join(OUT_DIR, f"{ELECTION}__{county_slug(county)}__precinct.csv")


def retention_lookup(certified):
    """Retention-question mapping for the YES/NO blocks.

    SOS certified schema for judicial retention: office e.g.
    'Missouri Supreme Court' / 'Court of Appeals - Western District',
    party 'Yes Votes' / 'No Votes', candidate = the judge's name.
    Returns {certified_office_lower: judge_name} for offices present in
    `certified` (party 'Yes Votes' rows)."""
    out = {}
    for (office, _d, party, cand) in certified:
        if party == "Yes Votes" and office not in out:
            out[office] = cand
        elif party == "Yes Votes" and out.get(office) != cand:
            # multiple judges in one office (Court of Appeals - Eastern
            # prints several) -- caller must disambiguate by title
            out[office] = out[office]  # keep first; not expected for this election
    return out


def retention_office_case(county_name):
    """{office_lower: office_cased} for retention offices in the certified
    county file (county_name given because county_certified() lowercases
    the office strings it returns)."""
    out = {}
    with open(CERTIFIED_PATH, newline="") as f:
        for r in csv.DictReader(f):
            if county_slug(r["county"]) != county_slug(county_name):
                continue
            if r["party"] == "Yes Votes" and r["office"].lower() not in out:
                out[r["office"].lower()] = r["office"]
    return out


def retention_pairs(county_name):
    """{office_lower: (office_cased, judge_cased)} for counties with exactly
    one retention judge per appellate/supreme office (Lafayette/Adair).
    Judges keyed lowercase in county_certified() -> read the certified file
    directly for the printed casing."""
    out = {}
    with open(CERTIFIED_PATH, newline="") as f:
        for r in csv.DictReader(f):
            if county_slug(r["county"]) != county_slug(county_name):
                continue
            if r["party"] == "Yes Votes":
                key = r["office"].lower()
                if key not in out:
                    out[key] = (r["office"], r["candidate"])
    return out


def guess_retention_office(title_lower):
    """Certified office key for a retention question title, or None."""
    if "supreme court" in title_lower:
        return "missouri supreme court"
    if re.search(r"court of appeals", title_lower):
        m = re.search(r"\b(eastern|western|southern)\b", title_lower)
        if m:
            return f"court of appeals - {m.group(1)} district"
    return None
