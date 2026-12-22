#!/usr/bin/env python3
"""Parse the St Louis County 2026-11-03 general precinct CSV (long format).

Dialect identical to the primary parser (parse_csv_sources.parse_stl_county):
'#'-prefixed header; columns #Precinct, Precinct ID, Precinct Reporting,
Registered Voters, Ballots Cast, Turnout Percentage, Contest Title, Contest
ID, Contest Party (empty), Choice Name, Choice ID, Choice Party, Total Votes.

General-election mapping decisions (per certified 20261103 file):
  * judge retention: Contest Title = the judge's name, choices YES/NO ->
    rewrite to the certified schema (office e.g. 'Circuit Judge' with
    district '21 - Division 16', party 'Yes Votes'/'No Votes', candidate =
    judge name), learned by name from the certified file.
  * 'STATE - X' contests strip to the statewide form; 'STATE - PROPOSITION A'
    -> 'Proposition A'; 'ST. LOUIS COUNTY - PROPOSITION A' ->
    'St. Louis County Proposition A'; other '<place> - PROPOSITION/AMENDMENT n'
    -> '<Place> Proposition/Amendment n'.
  * county offices ('ST. LOUIS COUNTY - COUNTY ASSESSOR' -> 'County Assessor',
    'COUNTY COUNCIL - DISTRICT 1' -> ('County Council', '1')).
  * party from the Choice Party column ('GRN'->'GRE', 'NON'->'').
  * Registered Voters + per-style Ballots Cast meta rows, as in the primary.
  * candidate labels title-cased, then re-spelled from the certified file
    where the lowercase key matches (McX-name repair, as fix_candidate_case).

Run:  uv run 2026/parsers/parse_general_stl_county.py
"""
import csv
import re
import sys
from collections import defaultdict

ROOT = "/Users/dwillis/code/openelections-data-mo"
sys.path.insert(0, f"{ROOT}/2026")
from parse_general_common import (  # noqa: E402
    SRC_DIR, county_certified, crosscheck, reverse_check, output_path,
)
from parse_primary_sources import (  # noqa: E402
    titlecase_name, write_csv,
)
from parse_csv_sources import (  # noqa: E402
    normalize_office as normalize_office_esc,
    normalize_local as normalize_local_esc,
)

normalize_office = normalize_office_esc
normalize_local = normalize_local_esc

COUNTY = "St. Louis"
SLUG = "st_louis"
SOURCE = (f"{SRC_DIR}/St Louis County MO Precinct Results Official "
          f"11.03.26.csv")

_MEAS_RE = re.compile(r"^(.+?)\s+-\s+(PROPOSITION|AMENDMENT)\s+(.+)$", re.I)
_COUNTY_OFF_RE = re.compile(r"^ST\. LOUIS COUNTY - (.+)$")
_COUNCIL_RE = re.compile(r"^COUNTY COUNCIL - DISTRICT (\d+)$", re.I)


def smart_title(s):
    """Title-case ALL-CAPS words but keep mixed/hyphen forms (R-III, McNelley)."""
    out = []
    for w in s.split():
        core = w.rstrip(".,").replace("-", "").replace("'", "")
        if core.isupper() and (len(core) > 2 or ("." in w and len(core) <= 3)):
            out.append(w.title())
        else:
            out.append(w)
    return " ".join(out)


def title_office(contest):
    """(office, district) from a Contest Title."""
    t = re.sub(r"\s+", " ", contest).strip()
    m = _COUNCIL_RE.match(t)
    if m:
        return "County Council", m.group(1)
    if t.upper() in ("CIRCUIT JUDGE", "ASSOCIATE CIRCUIT JUDGE"):
        return t.title(), ""
    m = _MEAS_RE.match(t)
    if m:
        place, kind, num = m.group(1).strip(), m.group(2).title(), m.group(3).title()
        if place.upper() == "STATE":
            return f"{kind} {num}", ""
        local = normalize_local(contest)
        if local is not None:  # 'CITY OF X - PROPOSITION Y' -> 'X Proposition Y'
            return smart_title(local), ""
        return smart_title(f"{place} {kind} {num}"), ""
    m = _COUNTY_OFF_RE.match(t)
    if m:
        return smart_title(m.group(1)), ""
    t2 = re.sub(r"^STATE - ", "", t, flags=re.I).strip()
    office, dist = normalize_office(t2)
    return office, dist


def load_judge_map(certified):
    """(unused) name-based retention lookup; superseded by build_judge_lookup."""
    raise NotImplementedError


def build_judge_lookup(certified, cert_original):
    """period-stripped candidate_lower -> (cand_lower,) for Yes-Votes rows
    (the printed Contest Title is the judge's name; some spellings carry
    periods).  Office/district resolved later via cert_original/dists."""
    out = {}
    for (office_l, _d, party, cand_l), _v in certified.items():
        if party == "Yes Votes":
            out.setdefault(re.sub(r"[\s.]+", " ", cand_l), (office_l, cand_l))
    return out


def load_cert_original(county):
    """(office_lower, cand_lower) -> (original office, original candidate),
    district, from the certified county-totals file for one county."""
    import os
    from parse_general_common import CERTIFIED_PATH, county_slug
    out = {}
    dists = {}
    with open(CERTIFIED_PATH, newline="") as f:
        for r in csv.DictReader(f):
            if county_slug(r["county"]) == county_slug(county):
                ok = (r["office"].lower(), r["candidate"].lower())
                out[ok] = (r["office"], r["candidate"])
                dists.setdefault(ok, r["district"])
    return out, dists


def parse(path=SOURCE, certified=None, orig=None, dists=None, judge=None):
    if certified is None:
        certified = county_certified(COUNTY)
    if orig is None:
        orig, dists = load_cert_original(COUNTY)
    judge = judge if judge is not None else build_judge_lookup(certified, orig)
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
        rows_in = list(csv.DictReader((ln.lstrip("#").lstrip() for ln in f), ))
    out, meta_emitted = [], set()
    for r in rows_in:
        precinct = (r.get("#Precinct") or r.get("Precinct") or "").strip()
        if not precinct:
            continue
        contest = (r["Contest Title"] or "").strip()
        cand_raw = (r["Choice Name"] or "").strip()
        votes_raw = (r.get("Total Votes") or "").strip()
        votes = int(votes_raw.replace(",", "")) if votes_raw.replace(",", "").isdigit() else 0
        # judge retention: contest title IS the judge's name
        jkey = re.sub(r"[\s.]+", " ", contest.lower())
        cand_hit = judge.get(jkey)
        if cand_hit is not None:
            office_l, cand_l = cand_hit
            p = "Yes Votes" if cand_raw.upper() == "YES" else "No Votes"
            office_o, cand_o = orig[(office_l, cand_l)]
            out.append([COUNTY, precinct, office_o, dists[(office_l, cand_l)],
                        p, cand_o, votes])
        else:
            office, district = title_office(contest)
            if re.search(r"write[\s-]*in", cand_raw, re.I):
                cand, p = "Write-Ins", "WI"
            elif cand_raw.upper() in ("YES", "NO") and re.match(
                    r"(constitutional amendment|proposition)", office, re.I):
                cand = cand_raw.title()
                p = ""
            else:
                cand = titlecase_name(cand_raw)
                p = (r.get("Choice Party") or "").strip().upper()
                p = {"GRN": "GRE", "NON": ""}.get(p, p)
                # backfill party from the certified file for partisan offices
                if not p and office.lower() not in (
                        "county council", "county assessor", "county executive",
                        "prosecuting attorney"):
                    ck = (office.lower(), district, "", cand.lower())
                    for k2, v2 in certified.items():
                        if k2[0] == ck[0] and k2[3] == cand.lower() and v2:
                            p = k2[2]
                            break
            out.append([COUNTY, precinct, office, district, p, cand, votes])
        if precinct not in meta_emitted:
            meta_emitted.add(precinct)
            rv = (r.get("Registered Voters") or "").strip()
            if rv.isdigit():
                out.append([COUNTY, precinct, "Registered Voters", "", "", "",
                            int(rv)])
            bc = (r.get("Ballots Cast") or "").strip()
            if bc.replace(",", "").isdigit():
                out.append([COUNTY, precinct, "Ballots Cast", "", "", "",
                            int(bc.replace(",", ""))])
    return out


def main():
    certified = county_certified(COUNTY)
    orig, dists = load_cert_original(COUNTY)
    judge = build_judge_lookup(certified, orig)
    rows = parse(certified=certified, orig=orig, dists=dists, judge=judge)
    nfixed = fix_cert_spelling(rows, certified, orig)
    out = output_path(COUNTY)
    write_csv(out, rows)
    precincts = len(set(r[1] for r in rows))
    print(f"{len(rows)} rows, {precincts} precincts, {nfixed} spellings "
          f"re-spelled -> {out}")
    bad, msgs = crosscheck(rows, certified, COUNTY)
    shown = [m for m in msgs if m.startswith("  [X]")]
    rest = [m for m in msgs if m.startswith("  [?]")]
    print("\n".join(shown))
    print(msgs[-1] if msgs else "crosscheck: no rows")
    print(f"  [info] {len(rest)} local-contest keys not in certified (expected)")
    miss = reverse_check(rows, certified, COUNTY)
    for k in miss:
        print(f"  [MISSING from CSV] {k}")
    return bad


def fix_cert_spelling(rows, certified, orig):
    """rewrite candidate names (and offices) to the certified file's own
    spelling where the lowercase key matches."""
    fixed = 0
    for r in rows:
        if r[2] in ("Registered Voters", "Ballots Cast"):
            continue
        hit = orig.get((r[2].lower(), r[5].lower()))
        if hit:
            office_o, cand_o = hit
            if r[5] != cand_o or r[2] != office_o:
                r[5] = cand_o
                r[2] = office_o
                fixed += 1
    return fixed


if __name__ == "__main__":
    sys.exit(main())
