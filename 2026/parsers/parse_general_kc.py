#!/usr/bin/env python3
"""Parse the Kansas City (Jackson County) 2026-11-03 general "Ward Precinct
Canvass" (ES&S Summary Results Report) into an OpenElections CSV.

Adapted from the primary parse_kc (2026/parse_primary_pdfs_more.py).  General
differences:
  * contest titles are ALL-CAPS with no party prefix (primaries put the party
    on the title); candidate rows still carry a 'REP ' style party prefix;
  * four method columns (Election Day / Absentee In Person / Absentee by
    Mail / Early Voting) after TOTAL -- the first number is the vote total;
  * retention judges print as 'MO SUPREME COURT JUDGE - WILSON' etc. with
    plain 'Yes'/'No' rows -- rewritten into the certified schema
    (offices 'Missouri Supreme Court' / 'Court of Appeals - Western
    District' / 'Circuit Judge' / 'Associate Circuit Judge', district
    '16 - Division N', party 'Yes Votes'/'No Votes', certified judge name);
  * every contest block is validated: candidate rows must sum to the block's
    printed 'Total Votes Cast'.

NOTE (source limitations):
  * the PDF's text layer truncates candidate names to one line (e.g. 'LIB
    RANDALL (RANDY)' with the surname absent anywhere in the document);
    certified-contest names are repaired by _reconcile_names against the
    certified candidate set; local-contest names may stay truncated;
  * the PDF renders blank/black in rasterizers (font issue), so verification
    is via printed-total validation + certified crosscheck instead of page
    images.

Extraction uses pypdf (extract lines are identical to natural-pdf on sampled
pages; pypdf is ~10x faster over the 680 pages).

Run:  uv run 2026/parsers/parse_general_kc.py
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_general_common import (  # noqa: E402
    SRC_DIR, county_certified, crosscheck, reverse_check, output_path, _int,
    key_norm,
)
from parse_primary_ocr import _reconcile_names  # noqa: E402
from parse_primary_sources import write_csv, titlecase_name  # noqa: E402

KC_PDF = os.path.join(SRC_DIR, "KC Ward Precinct Canvass 11.03.26.pdf")
COUNTY = "Kansas City"

PARTY_RE = re.compile(r"^(REP|DEM|LIB|GRE|CST|IND|NON|WI)\s+(.+)$")
PRECINCT_RE = re.compile(r"^W\d+-P[\d,]+$")
SKIPS = ("Summary Results Report", "OFFICIAL RESULTS", "General Election",
         "November 3, 2026", "Statistics", "Registered Voters",
         "Ballots Cast", "Voter Turnout", "Vote For", "Precinct Summary",
         "Election Day", "Absentee", "Early Voting", "Contest Totals",)

_HEADER_RESIDUES = (
    "TOTAL Election Absentee Absentee Early",
    "Day In Person by Mail Voting",
    "TOTAL Election Absentee Absentee Early Voting",
)

_TITLE_RULES = [
    (re.compile(r"^U\.?S\.?\s+REPRESENTATIVE DISTRICT (\d+)$", re.I),
     ("U.S. House", "{n}")),
    (re.compile(r"^STATE REPRESENTATIVE DISTRICT (\d+)$", re.I),
     ("State House", "{n}")),
    (re.compile(r"^STATE SENATOR DISTRICT (\d+)$", re.I),
     ("State Senate", "{n}")),
    (re.compile(r"^STATE SENATE DISTRICT (\d+)$", re.I),
     ("State Senate", "{n}")),
    (re.compile(r"^STATE AUDITOR(?:\s+OF\s+MISSOURI|)$", re.I),
     ("State Auditor", "")),
]

_RETENTION_RES = [
    (re.compile(r"^MO SUPREME COURT JUDGE\s+-", re.I),
     "Missouri Supreme Court", ""),
    (re.compile(r"^MO CRT OF APPEALS JUDGE,?\s*W\.?\s*DIST\s*-", re.I),
     "Court of Appeals - Western District", ""),
    (re.compile(r"^CIRCUIT JUDGE,\s*16TH,\s*DIVISION\s*(\d+)\s*-", re.I),
     "Circuit Judge", "16 - Division {n}"),
    (re.compile(r"^ASCT CIRCUIT JUDGE,\s*16TH,\s*DIV\s*(\d+)\s*-", re.I),
     "Associate Circuit Judge", "16 - Division {n}"),
]


_CANON_OFFICE = {
    "missouri supreme court": "Missouri Supreme Court",
    "court of appeals - western district": "Court of Appeals - Western District",
}


def build_judges(cert):
    """{(certified_office_lower, certified_district): (canonical_office,
    canonical_judge_name)} for the retention races on this ballot (party
    'Yes Votes' rows).  county_certified lower-cases offices and candidates,
    so both are mapped back to canonical form here."""
    from parse_primary_sources import titlecase_name
    out = {}
    for (office, dist, party, cand) in cert:
        if party == "Yes Votes" and office != "court of appeals":
            out[(office, dist)] = (_CANON_OFFICE.get(office,
                                                     office.title()),
                                   titlecase_name(cand))
    return out


def _kc_contest(line, judges):
    """-> (office, district, tag) for a contest title line, else None.

    tag: False = partisan rows; "" = plain Yes/No measure rows;
         ("retention", cert_office, cert_dist) = Yes/No rows rewritten into
         the certified schema with the certified judge name.
    """
    u = re.sub(r"\s+", " ", line).strip()
    for rx, (off, dist) in _TITLE_RULES:
        m = rx.match(u)
        if m:
            return (off, dist.format(n=m.group(1)) if "{n}" in dist else dist,
                    False)
    m = re.match(r"^CONSTITUTIONAL AMENDMENT NO\.?\s*(\d+)$", u, re.I)
    if m:
        return (f"Constitutional Amendment {m.group(1)}", "", "")
    m = re.match(r"^PROPOSITION\s+(.+)$", u, re.I)
    if m:
        return (f"Proposition {m.group(1).title()}", "", "")
    m = re.match(r"^QUESTION\s*#?\s*(\d+)\s*(.*)$", u, re.I)
    if m:
        rest = m.group(2).strip().title()
        return (f"Question {m.group(1)}{' ' + rest if rest else ''}", "", "")
    m = re.match(r"^COUNTY EXECUTIVE\s+(JACKSON COUNTY|)$", u, re.I)
    if m:
        return ("County Executive", "", False)
    m = re.match(r"^AT-LARGE COUNTY LEGISLATOR DISTRICT (\d+)", u, re.I)
    if m:
        return ("County Legislator", f"At-Large {m.group(1)}", False)
    m = re.match(r"^COUNTY LEGISLATOR DISTRICT (\d+)", u, re.I)
    if m:
        return ("County Legislator", m.group(1), False)
    for rx, office, dist_tpl in _RETENTION_RES:
        m = rx.match(u)
        if m:
            n = m.group(1) if m.groups() else ""
            dist = dist_tpl.format(n=n) if n else dist_tpl
            key = (office.lower(), dist)
            if key in judges:
                _canon, judge = judges[key]
                return (office, dist, ("retention", office, dist, judge))
            return (office, dist, ("retention-missing",))
    return None


def parse(path, county=COUNTY):
    cert = county_certified(county)
    judges = build_judges(cert)
    out = []
    warns = []
    st = {"precinct": None, "office": None, "district": None, "tag": None,
          "cands": []}

    def close_block():
        if st["office"] is not None and st["cands"]:
            warns.append(f"  [!] {st['precinct']} '{st['office']} "
                         f"{st['district']}': contest block ended without "
                         f"'Total Votes Cast' ({st['cands']})")

    def emit(cand, party, votes):
        office, dist, tag = st["office"], st["district"], st["tag"]
        if isinstance(tag, tuple) and tag[0] == "retention":
            out.append([county, st["precinct"], tag[1], tag[2],
                        "Yes Votes" if cand == "Yes" else "No Votes",
                        tag[3], votes])
        elif isinstance(tag, tuple):  # retention-missing: keep as printed
            out.append([county, st["precinct"], office, dist, party,
                        titlecase_name(cand), votes])
        else:
            out.append([county, st["precinct"], office, dist, party,
                        cand, votes])

    for pg in PdfReader_pages(path):
        for ln in (pg or "").splitlines():
            t = " ".join(ln.split())
            if not t:
                continue
            if PRECINCT_RE.match(t):
                if t != st["precinct"]:
                    close_block()
                    st = {"precinct": t, "office": None, "district": None,
                          "tag": None, "cands": []}
                continue
            if t.startswith(SKIPS) or t in _HEADER_RESIDUES:
                continue
            contest = _kc_contest(t, judges)
            if contest is not None:
                close_block()
                st["office"], st["district"], st["tag"] = contest
                st["cands"] = []
                continue
            m = re.match(r"^Total Votes Cast\s+([\d,]+)((?:\s+[\d,]+)+)$", t)
            if m:
                total, s = _int(m.group(1)), sum(v for _, v in st["cands"])
                if st["office"] is not None and s != total:
                    warns.append(f"  [!] {st['precinct']} '{st['office']} "
                                 f"{st['district']}': candidates sum {s} != "
                                 f"printed Total Votes Cast {total} "
                                 f"({st['cands']})")
                st["office"], st["cands"] = None, []
                continue
            if st["office"] is None:
                continue
            m = re.match(r"^(.+?\S)\s+([\d,]+)((?:\s+[\d,]+)+)$", t)
            if m and len(re.findall(r"[\d,]+", m.group(3))) >= 3:
                name_raw, votes = m.group(1).strip(), _int(m.group(2))
                if re.search(r"^Write-?In(\s+Totals)?$", name_raw, re.I):
                    cand, party = "Write-Ins", "WI"
                elif re.search(r"^No Candidate Filed$", name_raw, re.I):
                    st["cands"].append((None, votes))
                    cand, party = None, ""
                elif st["tag"] is not False:
                    u = name_raw.lower()
                    cand = "Yes" if u == "yes" else "No" if u == "no" else None
                    party = ""
                else:
                    pm = PARTY_RE.match(t)
                    party = pm.group(1) if pm else ""
                    cand = (name_raw[len(party):].strip() if pm
                            else name_raw)
                    cand = titlecase_name(cand)
                if cand:
                    st["cands"].append((cand, votes))
                    emit(cand, party, votes)
    return out, warns


def PdfReader_pages(path):
    from pypdf import PdfReader
    for pg in PdfReader(path).pages:
        yield pg.extract_text()


def main():
    rows, warns = parse(KC_PDF)
    cert = county_certified(COUNTY)
    rows, _ren = _reconcile_names(rows, cert, COUNTY)
    # one section (W14-P16,17) is printed twice with complementary vote
    # halves (its contest blocks each validate against their own printed
    # Total); merge duplicate keys by summing, as the primary runner did
    merged, order = {}, []
    for r in rows:
        k = tuple(r[:6])
        if k in merged:
            merged[k][6] = str(int(merged[k][6]) + int(r[6]))
        else:
            merged[k] = list(r)
            order.append(k)
    rows = [merged[k] for k in order]
    bad, msgs = crosscheck(rows, cert, COUNTY)
    print("\n".join(m for m in msgs if not m.startswith("  [?]")))
    nq = sum(1 for m in msgs if m.startswith("  [?]"))
    if nq:
        print(f"  [?] {nq} candidate keys not in certified file "
              f"(local contests etc.)")
    miss = reverse_check(rows, cert, COUNTY)
    for k in miss:
        print(f"  [MISSING from CSV] {k}")
    path = output_path(COUNTY)
    write_csv(path, rows)
    n_prec = len(set(r[1] for r in rows if r[2] not in
                     ("Registered Voters", "Ballots Cast")))
    print(f"  wrote {path}  ({len(rows)} rows, {n_prec} precincts), "
          f"crosscheck mismatch(es): {bad}")
    for w in warns[:40]:
        print(w)
    if len(warns) > 40:
        print(f"  ... {len(warns)} warnings total")
    return bad


if __name__ == "__main__":
    sys.exit(main())
