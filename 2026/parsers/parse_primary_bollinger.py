#!/usr/bin/env python3
"""
Parse Bollinger County (Aug 4 2026 primary) from vision transcripts of the
Dominion "Precinct Summary Report" per-counting-group reports into an
OpenElections precinct CSV.

Source: "Bollinger MO 2026 Primary.pdf" (18 pp = 6 reports of 3 pages:
ABSENTEE, CENTRAL POLL, SEDGE, MARBLE HILL - LUTESVILLE, SITZE, PATTON),
rendered 200 dpi, transcribed to TSV in 2026/bollinger_transcripts/
(REPORT / RACE / CAND / UNDER / OVER lines).

Run:  uv run 2026/parsers/parse_primary_bollinger.py
"""
import csv
import os
import re
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "2026"))

from parse_primary_sources import titlecase_name  # noqa: E402
from parse_primary_pdfs_more import county_certified, crosscheck  # noqa: E402

COUNTY = "Bollinger"
TRANS_DIR = os.path.join(ROOT, "2026", "bollinger_transcripts")
OUT_PATH = os.path.join(ROOT, "2026", "counties",
                        "20260804__mo__primary__bollinger__precinct.csv")
CERTIFIED_PATH = os.path.join(ROOT, "2026", "20260804__mo__primary__county.csv")

_PARTY_RE = re.compile(r"\s*\((REPUBLICAN PARTY|DEMOCRATIC PARTY|"
                       r"LIBERTARIAN PARTY|GREEN PARTY|CONSTITUTION PARTY)\)\s*$")


def party_of(title):
    m = _PARTY_RE.search(title)
    return ({"REPUBLICAN PARTY": "REP", "DEMOCRATIC PARTY": "DEM",
             "LIBERTARIAN PARTY": "LIB", "GREEN PARTY": "GRE",
             "CONSTITUTION PARTY": "CST"}[m.group(1)] if m else "")


def strip_party(title):
    return _PARTY_RE.sub("", title).strip()


def map_office(title):
    party = party_of(title)
    core = strip_party(title)
    low = core.lower()
    m = re.search(r"(us|u\.s\.|united states)\s*representative\s*district\s*(\d+)", low)
    if m:
        return "U.S. House", m.group(2), party
    m = re.search(r"state\s*senator\s*district\s*(\d+)", low)
    if m:
        return "State Senate", m.group(1), party
    m = re.search(r"state\s*representative\s*district\s*(\d+)", low)
    if m:
        return "State House", m.group(1), party
    m = re.search(r"(constitutional\s*)?amendment\s*(?:no\.?\s*)?(\d+)", low)
    if m:
        return "Constitutional Amendment %s" % m.group(2), "", ""
    m = re.search(r"circuit\s*judge\s*circuit\s*(\d+)\s*division\s*(\d+)", low)
    if m:
        return "Circuit Judge", "%s Division %s" % (m.group(1), m.group(2)), party
    m = re.search(r"associate\s*circuit\s*judge\s*division\s*(\d+)", low)
    if m:
        return "Associate Circuit Judge Division %s" % m.group(1), "", party
    return TITLE_FIXES.get(title, titlecase_name(core.title())), "", party


TITLE_FIXES = {
    # printed title -> OpenElections office name (local / [?] contests)
}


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
    name = titlecase_name(raw)
    cands = [low]
    suf = re.compile(r"\s+\b(jr\.?|sr\.?|ii|iii|iv)\s*$", re.I)
    cands.append(suf.sub("", low))
    for cl in cands:
        for dist in (district, ""):
            for p in (party, ""):
                ck = (office.lower(), dist, p, cl)
                if ck in cert_names:
                    return cert_names[ck]
    return name


def read_transcripts():
    files = sorted(f for f in os.listdir(TRANS_DIR) if f.endswith(".txt"))
    boxes, group = [], None
    for fn in files:
        with open(os.path.join(TRANS_DIR, fn)) as f:
            for line in f:
                line = line.rstrip("\n").strip()
                if not line or line.startswith("#"):
                    continue
                cells = line.split("\t")
                tag = cells[0].strip()
                if tag == "REPORT":
                    group = {"name": cells[1].strip(), "ballots": cells[2].strip()}
                    boxes.append(("REPORT", group))
                elif tag == "RACE":
                    boxes.append(("RACE", {"title": cells[1].strip(),
                                           "total": cells[2].strip()}))
                elif tag in ("CAND", "UNDER", "OVER", "WRITEIN"):
                    if tag in ("UNDER", "OVER"):
                        val = cells[1].strip()
                        name = tag
                    else:
                        name = cells[1].strip()
                        val = cells[2].strip() if len(cells) > 2 else ""
                    boxes.append((tag, {"name": name, "votes": val}))
                else:
                    raise AssertionError("unknown line in %s: %r" % (fn, line))
    return boxes


def main():
    boxes = read_transcripts()
    cert_names = load_certified_names()
    rows, warnings = [], []
    precinct_order = []
    contest_boxes = []
    for tag, payload in boxes:
        precinct_order_ = None
        if tag == "REPORT":
            if payload["name"] not in precinct_order:
                precinct_order.append(payload["name"])
        elif tag == "RACE":
            contest_boxes.append({"precinct": None, "title": payload["title"],
                                  "total": payload["total"], "cands": [], "under": 0,
                                  "over": 0, "writein": None, "seen_under": False})
        else:
            b = contest_boxes[-1]
            v = payload["votes"]
            if v.upper().startswith("UNREADABLE"):
                payload["raw"] = v
                v = None
            if tag == "CAND":
                b["cands"].append([payload["name"], v, payload.get("raw")])
            elif tag == "UNDER":
                b["under"] = v or 0
                b["seen_under"] = True
            elif tag == "OVER":
                b["over"] = v or 0
            elif tag == "WRITEIN":
                b["writein"] = v
    # fill precincts
    cur = None
    for b in contest_boxes:
        pass
    # walk boxes again to attach precinct to each contest box in order
    idx = 0
    cur = None
    for tag, payload in boxes:
        if tag == "REPORT":
            cur = payload["name"]
        elif tag == "RACE":
            contest_boxes[idx]["precinct"] = cur
            idx += 1

    emitted = []
    bcount = 0
    for b in contest_boxes:
        precinct = b["precinct"]
        title = b["title"]
        office, district, party = map_office(title)
        if office.lower().startswith("constitutional amendment"):
            party = ""
        total_s = str(b["total"]).replace(",", "")
        total = int(total_s) if total_s.isdigit() else None
        # Undervote/Overvote rows are informational in this vendor format:
        # the printed Total Votes equals the SUM OF CANDIDATE ROWS only.
        unknown = [c for c in b["cands"] if c[1] is None or c[1] == ""]
        # recover an unknown candidate cell from the printed Total when
        # exactly one candidate cell is missing
        if len(unknown) == 1 and total is not None:
            known = sum(int(c[1]) for c in b["cands"] if c[1])
            if total - known < 0:
                raise AssertionError("%s %s: recovery negative (%r)" % (
                    precinct, title, unknown))
            ci = [i for i, c in enumerate(b["cands"])
                  if c[1] is None or c[1] == ""][0]
            b["cands"][ci][1] = str(total - known)
            warnings.append("  recovered UNREADABLE %s %s %s -> %s" % (
                precinct, title, b["cands"][ci][0], total - known))
        if unknown:
            raise AssertionError("unresolvable UNREADABLE/missing in %s %s: %r"
                                 % (precinct, title, unknown))
        # internal check: candidate rows sum to the printed Total Votes
        s = sum(int(c[1]) for c in b["cands"])
        if s != total:
            raise AssertionError(
                "%s %s: candidates = %d != printed Total Votes %s"
                % (precinct, title, s, total))
        bcount += 1
        emitted.append((precinct, title, office, district, party, b))

    # emit CSV contest-major
    for precinct, title, office, district, party, b in emitted:
        for cand, votes, raw in b["cands"]:
            if office.lower().startswith("constitutional amendment"):
                cl = cand.strip().lower()
                if cl in ("yes", "yes votes"):
                    cand = "Yes"
                elif cl in ("no", "no votes"):
                    cand = "No"
            name = canonical_candidate(office, district, party, cand,
                                       cert_names)
            p = "WI" if name == "Write-Ins" else party
            rows.append([COUNTY, precinct, office, district, p, name,
                         int(votes)])

    with open(OUT_PATH, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["county", "precinct", "office", "district", "party",
                    "candidate", "votes"])
        w.writerows(rows)
    print("boxes: %d, precincts: %s, rows: %d"
          % (bcount, precinct_order, len(rows)))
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
