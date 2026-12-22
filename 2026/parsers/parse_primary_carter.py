#!/usr/bin/env python3
"""
Parse Carter County (Aug 4 2026 primary) from vision transcripts of the
per-location Dominion "Election Summary Report" files into an OpenElections
precinct CSV.

Sources: six separate PDFs (one reporting location each) in /primary:
Eastwood, Ellsinore, Grandin, Van Buren + Absentee + Provisional, rendered
200 dpi and transcribed to TSV in 2026/carter_transcripts/<Report>_p<N>.txt
(RACE / CAND / WRITEIN lines; one section per contest).

Each report is the totals for ONE counting group ("Summary for: ... <loc> ...").
Locally printed contests (county offices, East Carter R-II school proposition)
are emitted as-is; contests are keyed across reports by (office, district,
party), NOT by section index (Eastwood's report omits the school section).

Run:  uv run 2026/parsers/parse_primary_carter.py
"""
import csv
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "2026"))

from parse_primary_sources import titlecase_name  # noqa: E402
from parse_primary_pdfs_more import county_certified, crosscheck  # noqa: E402

COUNTY = "Carter"
TRANS_DIR = os.path.join(ROOT, "2026", "carter_transcripts")
OUT_PATH = os.path.join(ROOT, "2026", "counties",
                        "20260804__mo__primary__carter__precinct.csv")
CERTIFIED_PATH = os.path.join(ROOT, "2026", "20260804__mo__primary__county.csv")

# transcript report-name -> (display name, position in output)
REPORTS = [
    ("Eastwood", "Eastwood"),
    ("Ellsinore", "Ellsinore"),
    ("Grandin", "Grandin"),
    ("VanBuren", "Van Buren"),
    ("Absentee", "Absentee"),
    ("provisional", "Provisional"),
]

_PARTY_RE = re.compile(r"\s*\((REPUBLICAN|REPUBLICAN PARTY|REPUB|REP|"
                       r"DEMOCRATIC|DEM|LIBERTARIAN|LIB)\)\s*$")
PARTY_MAP = {"REPUBLICAN": "REP", "REPUBLICAN PARTY": "REP", "REPUB": "REP",
             "REP": "REP", "DEMOCRATIC": "DEM", "DEM": "DEM",
             "LIBERTARIAN": "LIB", "LIB": "LIB"}


def party_of(title):
    m = _PARTY_RE.search(title)
    return PARTY_MAP[m.group(1)] if m else ""


def map_office(title):
    party = party_of(title)
    core = _PARTY_RE.sub("", title).strip()
    low = core.lower()
    m = re.search(r"(?:us|u\.s\.|united states)\s+representative"
                  r".*?(\d+)\s*(?:st|nd|rd|th)?\s*district", low)
    if m:
        return "U.S. House", m.group(1), party
    m = re.search(r"state\s+senator\s+(\d+)(?:st|nd|rd|th)?\s*district", low)
    if m:
        return "State Senate", m.group(1), party
    m = re.search(r"state\s+representative\s+(\d+)(?:st|nd|rd|th)?\s*district", low)
    if m:
        return "State House", m.group(1), party
    m = re.search(r"constitutional\s+amendment\s*(?:no\.?\s*)?(\d+)", low)
    if m:
        return "Constitutional Amendment %s" % m.group(1), "", ""
    m = re.search(r"circuit\s+judge\s+circuit\s*(\d+)", low)
    if m:
        return "Circuit Judge", m.group(1), party  # certified key: bare "36"
    return titlecase_name(core.title()), "", party


def load_certified_names():
    out = {}
    with open(CERTIFIED_PATH, newline="") as f:
        for r in csv.DictReader(f):
            if r["county"] != COUNTY:
                continue
            out[(r["office"].lower(), r["district"], r["party"],
                 r["candidate"].lower())] = r["candidate"]
    return out


def canonical_candidate(office, district, party, raw, cert_names):
    low = raw.strip().lower()
    if low.startswith("write-in"):
        return "Write-Ins"
    if low in ("yes", "yes votes"):
        return "Yes"
    if low in ("no", "no votes"):
        return "No"
    name = titlecase_name(raw)
    keys = {low}
    suf = re.compile(r"\s+\b(jr\.?|sr\.?|ii|iii|iv)\s*$", re.I)
    keys.add(suf.sub("", low))
    for cl in keys:
        for dist in (district, ""):
            for p in (party, ""):
                ck = (office.lower(), dist, p, cl)
                if ck in cert_names:
                    return cert_names[ck]
    return name


def read_report(report):
    """[(title, total, [(name, votes)], writein)] for one transcript report."""
    files = sorted(f for f in os.listdir(TRANS_DIR)
                   if f.startswith(report + "_p") and f.endswith(".txt"))
    if not files:
        raise AssertionError("report %s has no transcript files" % report)
    out = []
    for fn in files:
        with open(os.path.join(TRANS_DIR, fn)) as f:
            cur = None
            for line in f:
                line = line.rstrip("\n").strip()
                if not line or line.startswith("#"):
                    continue
                cells = line.split("\t")
                tag = cells[0].strip()
                if tag == "RACE":
                    cur = {"title": cells[1].strip(),
                           "total": cells[2].strip() if len(cells) > 2 else "",
                           "cands": [], "writein": None}
                    out.append(cur)
                elif tag == "CAND":
                    if cur is None:
                        raise AssertionError("CAND before RACE in %s" % fn)
                    cur["cands"].append([cells[1].strip(), cells[2].strip()])
                elif tag == "WRITEIN":
                    if cur is None:
                        raise AssertionError("WRITEIN before RACE in %s" % fn)
                    cur["writein"] = cells[2].strip() if len(cells) > 2 \
                        else cells[1].strip()
                else:
                    raise AssertionError("unknown line in %s: %r" % (fn, line))
    return out


def main():
    cert_names = load_certified_names()
    rows, warnings = [], []
    contests = {}
    key_titles = {}
    contest_order = []
    for dirname, display in REPORTS:
        blocks = read_report(dirname)
        contests[display] = blocks
        for b in blocks:
            office, district, party = map_office(b["title"])
            key = (office.lower(), district, party)
            b["key"] = key
            if key not in key_titles:
                key_titles[key] = office
                contest_order.append(key)
    # emit contest-major keyed by (office_l, district, party), reports in order
    for key in contest_order:
        office = key_titles[key]
        key0 = (office.lower(), key[1], key[2])
        for dirname, display in REPORTS:
            block = next((b for b in contests[display] if b["key"] == key0), None)
            if block is None:
                warnings.append("  report %s has no section for %r (omitted?)"
                                % (display, office))
                continue
            district, party = key[1], key[2]
            is_q = office.lower().startswith("constitutional amendment") or \
                "proposition" in office.lower()
            total_s = str(block["total"]).replace(",", "")
            total = int(total_s) if total_s.isdigit() else None
            # resolve UNREADABLE candidate cell as Total-minus-others
            for c in block["cands"]:
                if c[1].upper().startswith("UNREADABLE") or c[1] == "":
                    others = sum(int(x[1]) for x in block["cands"]
                                 if x is not c and x[1].isdigit())
                    others += int(block["writein"] or 0)
                    if total is None or total - others < 0:
                        raise AssertionError(
                            "%s %s: cannot recover candidate %r" % (
                                display, block["title"], c[0]))
                    c[1] = str(total - others)
                    warnings.append("  recovered UNREADABLE %s %s %s -> %s" % (
                        display, block["title"], c[0], c[1]))
            s = sum(int(c[1]) for c in block["cands"])
            wi = int(block["writein"]) if block["writein"] is not None else 0
            if s + wi != total:
                raise AssertionError(
                    "%s %s: %d + writein %d != %s" % (
                        display, block["title"], s, wi,
                        total if total is not None else "<no printed total>"))
            for cand, votes in block["cands"]:
                name = canonical_candidate(office, district, party, cand,
                                           cert_names)
                p = "WI" if name == "Write-Ins" else party
                rows.append([COUNTY, display, office, district, p, name,
                             int(votes)])
    with open(OUT_PATH, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["county", "precinct", "office", "district", "party",
                    "candidate", "votes"])
        w.writerows(rows)
    print("sections: %s, rows: %d"
          % ({disp: len(contests[disp]) for _, disp in REPORTS}, len(rows)))
    for w_ in warnings:
        print(w_)
    print("wrote", OUT_PATH)
    cert = county_certified(COUNTY)
    bad, msgs = crosscheck(rows, cert, COUNTY)
    print("\n".join(msgs))
    have = {(r[2].lower(), r[3], r[4], r[5].lower()) for r in rows}
    missing = [k for k in cert if k not in have]
    if missing:
        print("reverse-check MISSING keys:")
        for k in missing:
            print("   ", k)
    else:
        print("reverse-check: all certified keys present")
    sys.exit(1 if (bad or missing) else 0)


if __name__ == "__main__":
    main()
