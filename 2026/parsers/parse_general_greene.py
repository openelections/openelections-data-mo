#!/usr/bin/env python3
"""Parse the Greene County (ES&S Electionware) 2026-11-03 general
"Summary Precinct Results Report" PDF into an OpenElections CSV.

522 pages, text layer.  82 sections (79 election-day precincts + Federal +
Absentee + Central Polling Location).  Each section: page header whose 4th
line (after 'November 3, 2026 Greene County, Missouri') is the precinct
name, an optional Statistics block, then contest blocks:

    <title>          e.g. 'For State Auditor', 'Amendment No. 3',
                     'Supreme Court - Wilson', 'Associate Circuit-21-Fuhrman'
    Vote For 1
    TOTAL VOTE %
    REP <name> <votes> <pct>%          (party optional; Yes/No for measures)
    Write-In Totals <votes> <pct>%
    Total Votes Cast <n> 100.00%       == candidate sum incl. write-ins
    Overvotes <n> / Undervotes <n> / Contest Totals <n>

Only the TOTAL column exists in this report (no per-method vote columns).

Run:  uv run 2026/parsers/parse_general_greene.py [--dump <precinct-substr>]
"""
import os
import re
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_general_common import (  # noqa: E402
    SRC_DIR, OUT_DIR, county_certified, crosscheck, reverse_check, output_path,
    retention_lookup, guess_retention_office,
)
from parse_primary_sources import (  # noqa: E402
    clean_candidate, is_ballot_measure, normalize_office, titlecase_name,
    write_csv,
)
from natural_pdf import PDF  # noqa: E402

COUNTY = "Greene"
SRC_PDF = os.path.join(SRC_DIR, "Greene MO Precinct Summary Official 11.03.26.pdf")

_TITLE_PATTERNS = (
    ("measure", re.compile(r"^(Amendment No\. (\d+)|Proposition (\w+))$", re.I)),
    ("retention", re.compile(r"^(Supreme Court - (\w+)|Appeals, Southern - (\w+)|"
                             r"31st Circuit- Div (\d+) - (\w+)|"
                             r"Associate Circuit-(\d+)-(\w+))$")),
    ("local_q", re.compile(r"^(City of Springfield Question \d+)$", re.I)),
    ("partisan", re.compile(r"^For (.+)$")),
)

_CAND_RE = re.compile(r"^(REP|DEM|LIB|GRE|CST|IND|NON|PRO)\s+(.+?)\s+([\d,]+)\s+[\d.]+%$")
_YN_RE = re.compile(r"^(Yes|No)\s+([\d,]+)\s+[\d.]+%$", re.I)
_WI_RE = re.compile(r"^Write-?In Totals?\s+([\d,]+)\s+[\d.]+%$", re.I)
_TVC_RE = re.compile(r"^Total Votes Cast\s+([\d,]+)(?:\s+100\.00%)?$")
_PARTIES = {"REP": "REP", "DEM": "DEM", "LIB": "LIB", "GRE": "GRE",
            "CST": "CST", "IND": "IND", "NON": "", "PRO": "PRO"}

RET = {}  # certified-office key -> judge name (from retention_lookup)

_RET_OFFICE_TITLE = {
    "missouri supreme court": "Missouri Supreme Court",
    "court of appeals - southern district": "Court of Appeals - Southern District",
    "circuit judge": "Circuit Judge",
    "associate circuit judge": "Associate Circuit Judge",
}

_JUDGES = []  # (office_lower, district, party='Yes Votes', candidate_lower)


def judge_for(office, dist, surname):
    """Certified candidate name for a retention block, matched by office,
    district and the surname carried in the report title."""
    want = surname.lower()
    for o, d, c in _JUDGES:
        if o == office and (not dist or d == dist) and \
                c.rsplit(" ", 1)[-1].strip(".").lower() == want:
            return _RET_OFFICE_TITLE.get(o, o.title()), c
    return None


def classify_title(title):
    """-> (kind, office, district, detail) or None."""
    for kind, rx in _TITLE_PATTERNS:
        m = rx.match(title)
        if not m:
            continue
        low = title.lower()
        if kind == "partisan":
            t = m.group(1)
            md = re.match(r"^(.*?)(?:\s*-)?\s*District\s+(\d+)$", t, re.I)
            base, dist = (md.group(1).strip(), md.group(2)) if md else (t, "")
            low = base.lower()
            if re.match(r"^u\.?\s*s\.?\s*rep", low):
                office, dist = "U.S. House", (dist or "")
            elif re.match(r"^state (rep|representative)", low):
                office, dist = "State House", dist
            elif re.match(r"^state sen", low):
                office, dist = "State Senate", dist
            else:
                office, dist = normalize_office(t) or (t, "")
                if isinstance(office, tuple):
                    office, dist = office
            if dist and re.match(r"^0\d+$", dist):
                dist = dist.lstrip("0")
            return kind, office, dist, None
        if kind == "measure":
            if m.group(2):
                return kind, f"Constitutional Amendment {m.group(2)}", "", None
            return kind, f"Proposition {m.group(3)}", "", None
        if kind == "retention":
            # candidate surname is the title's trailing token
            surname = m.group(2) or m.group(3) or m.group(5) or m.group(7)
            if "supreme court" in low:
                return kind, "missouri supreme court", "", surname
            if low.startswith("appeals"):
                return kind, "court of appeals - southern district", "", surname
            if low.startswith("31st"):
                return kind, "circuit judge", f"31 - Division {m.group(4)}", surname
            return kind, "associate circuit judge", f"31 - Division {m.group(6)}", surname
        if kind == "local_q":
            return kind, title, "", None
    return None


def parse_lines(lines, out, warns, precinct):
    """One section (a stream of lines, possibly across pages)."""
    i = 0
    title = office = dist = detail = None
    cands = []  # (candidate, party, votes)
    total = None

    def emit():
        if office is None:
            return
        vt = sum(v for _, _, v in cands)
        if total is not None and vt != total:
            warns.append(f"  [!] {precinct} '{title}': candidate sum {vt} != "
                         f"printed Total Votes Cast {total}")
        kind = classify_title(title)
        for cand, party, v in cands:
            if kind and kind[0] == "measure":
                out.append([COUNTY, precinct, office, dist, "",
                            cand.title(), v])
            elif kind and kind[0] == "retention":
                hit = judge_for(kind[1], kind[2], kind[3])
                if hit is None:
                    warns.append(f"  [!] {precinct} '{title}': no certified "
                                 f"retention match")
                    hit = (kind[1], "?")
                out.append([COUNTY, precinct, hit[0], dist,
                            "Yes Votes" if cand == "Yes" else "No Votes",
                            hit[1].title(), v])
            else:
                out.append([COUNTY, precinct, office, dist, party, cand, v])

    while i < len(lines):
        ln = lines[i]
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if ln.startswith("November 3, 2026") and nxt:
            i += 2
            continue
        if ln in ("Statistics TOTAL", "TOTAL VOTE %", "TOTAL", "Vote For 1",
                  "Candidate Party Total"):
            i += 1
            continue
        if ln.startswith(("Registered Voters", "Ballots Cast", "Voter Turnout")):
            i += 1
            continue
        if ln.startswith("Precinct Summary -") or "Electionware" in ln:
            i += 1
            continue
        if ln.startswith("Overvotes") or ln.startswith("Undervotes") or \
                ln.startswith("Contest Totals"):
            i += 1
            continue
        cls = classify_title(ln) if nxt == "Vote For 1" else None
        if cls is not None:
            emit()
            title, office, dist, detail = ln, cls[1], cls[2], cls[3]
            cands, total = [], None
            i += 2  # skip 'Vote For 1'
            continue
        if title is None:
            i += 1
            continue
        # data rows
        m = _CAND_RE.match(ln)
        if m:
            cands.append((titlecase_name(m.group(2)), _PARTIES[m.group(1)],
                          int(m.group(3).replace(",", ""))))
            i += 1
            continue
        m = _YN_RE.match(ln)
        if m:
            cands.append((m.group(1).title(), "", int(m.group(2).replace(",", ""))))
            i += 1
            continue
        m = _WI_RE.match(ln)
        if m:
            cands.append(("Write-Ins", "WI", int(m.group(1).replace(",", ""))))
            i += 1
            continue
        m = _TVC_RE.match(ln)
        if m:
            total = int(m.group(1).replace(",", ""))
            emit()
            title, office, dist, detail = None, None, None, None
            cands, total = [], None
            i += 1
            continue
        i += 1
    emit()
    return


def main():
    dump = None
    if "--dump" in sys.argv:
        dump = sys.argv[sys.argv.index("--dump") + 1]
    cert0 = county_certified(COUNTY)
    RET.update(retention_lookup(cert0))
    _JUDGES.extend((o, d, c) for (o, d, p, c) in cert0 if p == "Yes Votes")
    pdf = PDF(SRC_PDF)
    out, warns = [], []
    prec = None

    # group lines by section: a section starts when the header's 4th line
    # (the line after 'November 3, 2026 ...') repeats/changes; we simply feed
    # all lines through one state machine since the precinct name is only
    # needed at row time -- but precinct changes mid-stream, so re-tokenize:
    cur_lines = []
    sections = []  # (precinct_name, lines)
    for pg in pdf.pages:
        lines = [ln.strip() for ln in (pg.extract_text() or "").split("\n")
                 if ln.strip()]
        p2 = None
        for i, ln in enumerate(lines):
            if ln.startswith("November 3, 2026"):
                p2 = lines[i + 1] if i + 1 < len(lines) else None
                break
        if p2:
            if prec is not None:
                sections.append((prec, cur_lines))
            prec = p2
            cur_lines = lines
        else:
            cur_lines.extend(lines)
    if prec is not None:
        sections.append((prec, cur_lines))

    print(f"{len(sections)} sections: "
          f"{', '.join(sorted(set(s for s, _ in sections))[:6])} ...")
    for precinct, lines in sections:
        if dump and dump.lower() not in precinct.lower():
            continue
        parse_lines(lines, out, warns, precinct)

    if dump:
        for r in out:
            print(r)
        for w in warns:
            print(w.rstrip())
        return 0

    out_path = output_path(COUNTY)
    write_csv(out_path, out)
    print(f"wrote {out_path}: {len(out)} rows, "
          f"{len(set(r[1] for r in out))} precincts, "
          f"{len(set((r[2], r[3]) for r in out))} contest groups")

    cert = county_certified(COUNTY)
    bad, msgs = crosscheck(out, cert, COUNTY)
    print("\n".join(m for m in msgs if m.startswith(("  [X]", "  [=]"))))
    quest = [m for m in msgs if m.startswith("  [?]")]
    print(f"  [?] {len(quest)} row groups not in certified (local contests etc.)")
    for m in quest[:8]:
        print(m.rstrip())
    miss = reverse_check(out, cert, COUNTY)
    for k in miss:
        print(f"  [MISSING from CSV] {k}")
    for w in warns[:20]:
        print(w.rstrip())
    if warns:
        print(f"  ... {len(warns)} block warnings total")
    return bad


if __name__ == "__main__":
    sys.exit(main())
