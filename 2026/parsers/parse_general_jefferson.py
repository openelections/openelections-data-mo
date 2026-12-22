#!/usr/bin/env python3
"""Parse the Jefferson County (Dominion "Statement of Votes Cast") 2026-11-03
general per-precinct PDF into an OpenElections CSV.

Layout (verified against extracted pages):
  * One contest per section; the contest's first page carries a header:
    'Turnout <TITLE>' (+ an optional judge-name continuation line), then the
    column band ('Reg. Ballots % Reg. Total ...' / candidate names /
    '(REP) (DEM) (LIB) (WI)' party line).  Later pages of the same contest
    have no header.
  * Precinct rows: heading 'NN LOCATION' (possibly wrapped), then
    'Normal <reg> <ballots> <pct> <reg2> <totalvotes> (v p)... <over> <under>'
    and an all-zero 'Absentee' method row (by-mail absentee is NOT attributed
    to precincts in this print).
  * End of contest: county aggregates under 'CENTRAL POLL' (in-person),
    'ABSENTEE' (by-mail) and 'Total' (grand rows); the Total section can
    spill onto a header-less page of bare Normal/Absentee/Total rows.

Emission: each precinct's Normal row; the CENTRAL POLL Normal row as
precinct 'Central Poll'; the ABSENTEE Absentee row as precinct 'Absentee'
(all-zero rows skipped).  Validation: precincts + Central Poll + Absentee
must equal the printed grand Total row, which is what certified shows.

Run:  uv run 2026/parsers/parse_general_jefferson.py
"""
import csv
import os
import re
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_general_common import (  # noqa: E402
    SRC_DIR, county_certified, county_certified_raw, crosscheck, reverse_check,
    output_path,
    guess_retention_office,
)
from parse_primary_sources import (  # noqa: E402
    normalize_office, titlecase_name, write_csv,
)

from natural_pdf import PDF  # noqa: E402

SRC = os.path.join(SRC_DIR,
                   "Jefferson MO General Election by Precinct Official 11.03.26.pdf")
COUNTY = "Jefferson"

_JUNK_HDR = {"Reg.", "Reg", "Ballots", "%", "Total", "Voters", "Cast",
             "Turnout", "Votes", "Over", "Under"}
_JUNK_HDR_L = {w.lower() for w in _JUNK_HDR}
_PARTY_TOK = re.compile(r"^\((REP|DEM|LIB|WI|GRE|CST|IND|NON)\)$", re.I)
_PARTY_TAIL = re.compile(r"\s*\((REP|DEM|LIB|WI|GRE|CST|IND|NON)\)\s*$", re.I)


def _iv(s):
    s = str(s or "").strip().replace(",", "")
    if s == "-":
        return None
    return int(s) if s.isdigit() else None


def _is_junk_cell(t):
    """Header junk, word-wise: a merged cell like 'Turnout Voters' is junk
    only when every word is a known header word."""
    words = [w for w in t.split() if w]
    return bool(words) and all(w.lower().strip(".,") in _JUNK_HDR_L
                               for w in words)


def _page_lines(page):
    """Group a page's text cells into visual lines: list of cell lists,
    each cell (x0, x1, text), sorted left-to-right; lines top-to-bottom."""
    els = sorted((e.top, e.x0, e.x1, (e.text or "").strip())
                 for e in page.find_all("text") if (e.text or "").strip())
    groups = []
    for y, x0, x1, t in els:
        if groups and y - groups[-1][0] <= 3.0:
            groups[-1][1].append((x0, x1, t))
        else:
            groups.append((y, [(x0, x1, t)]))
    return [sorted(c, key=lambda c: c[0]) for _, c in groups]


def parse_row_n(tokens):
    """(n, votes, over, under, prefix) or None.  tokens after the method
    label; the turnout prefix is normally 5 tokens (reg, ballots, pct,
    reg2, totalvotes); a 6-token variant is tried second."""
    for p in (5, 6):
        rest = tokens[p:]
        if len(rest) % 2 != 0 or len(rest) < 2:
            continue
        over, under = _iv(rest[-2]), _iv(rest[-1])
        if over is None or under is None:
            continue
        pairs = rest[:-2]
        votes, ok = [], True
        for i in range(0, len(pairs), 2):
            v = _iv(pairs[i])
            if v is None:
                ok = False
                break
            votes.append(v)
        if ok:
            return len(votes), votes, over, under, p
    return None


class Contest:
    def __init__(self, title):
        self.title = title
        self.judge = ""           # retention judge continuation line
        self.n = None
        self.name_cells = []      # (order, x0, x1, text) header name cells
        self.anchors = None       # per-column (votes_x + pct_x) / 2
        self.prec = {}            # heading -> [votes per cand]
        self.cp = None            # central poll votes
        self.ab = None            # county absentee votes
        self.grand = None         # printed grand Total row votes
        self.warnings = []
        self._hdr_done = False   # contest header fully collected?

    def vec(self, key):
        if key not in self.prec:
            self.prec[key] = [0] * (self.n or 0)
        return self.prec[key]


def parse_pdf(path):
    pdf = PDF(path)
    contests, cur = [], None
    phase = "none"           # none | title | names
    heading, heading_pending = None, False
    section = "precinct"     # precinct | agg:<label>
    order = 0
    for pg in pdf.pages:
        phase = None  # page-top junk precedes the (repeated) header block
        for cells in _page_lines(pg):
            texts = [t for _, _, t in cells]
            joined = " ".join(texts).strip()

            # ---- contest header (repeated at the top of EVERY page of a
            # contest; same title => same contest, a judge-name line change
            # under an identical RETAIN title starts a new contest)
            if texts and texts[0] == "Turnout" and len(texts) > 1:
                T = joined[len("Turnout"):].strip().upper()
                if cur is not None and cur.title == T:
                    phase, heading, heading_pending, section = (
                        "title", None, False, "precinct")
                    continue
                cur = Contest(T)
                contests.append(cur)
                phase, heading, heading_pending, section = (
                    "title", None, False, "precinct")
                continue

            if cur is None:
                continue

            # ---- title continuation, until the 'Reg. Ballots' column band.
            # For candidate contests the lines between 'Turnout <TITLE>' and
            # the band are the candidate first-name line -- never part of the
            # title.  For RETAIN titles the extra line is the judge's name
            # (three identical 'RETAIN EASTERN ...' titles are told apart
            # only by it).
            if phase == "title":
                if any(t.startswith("Reg.") or "Ballots" in t for t in texts):
                    phase = "names"
                    if not cur._hdr_done:
                        # the band line itself carries the candidate surname
                        # cells (sometimes merged with the party token)
                        for x0, x1, t in cells:
                            if not _is_junk_cell(t):
                                cur.name_cells.append((order, x0, x1, t))
                                order += 1
                elif cur.title.startswith("RETAIN"):
                    if cur.judge and joined != cur.judge:
                        cur2 = Contest(cur.title)
                        cur2.judge = joined
                        contests.append(cur2)
                        cur = cur2
                    elif not cur.judge:
                        cur.judge = joined
                elif not cur._hdr_done:
                    # first-name line of the candidate header
                    for x0, x1, t in cells:
                        if not _is_junk_cell(t):
                            cur.name_cells.append((order, x0, x1, t))
                            order += 1
                continue

            # ---- aggregate section markers (single-cell labels)
            if len(texts) == 1:
                cur._hdr_done = True
                lab = joined.upper()
                m_h = re.match(r"^\d+\s+\S", joined)
                if lab == "JURISDICTION WIDE":
                    phase = None
                    section, heading, heading_pending = "precinct", None, False
                    continue
                if lab == "CENTRAL POLL":
                    phase = None
                    section, heading, heading_pending = "agg:cp", None, False
                    continue
                if lab == "ABSENTEE":
                    phase = None
                    section, heading, heading_pending = "agg:ab", None, False
                    continue
                if lab == "TOTAL":
                    phase = None
                    section, heading, heading_pending = "agg:total", None, False
                    continue
                if m_h:  # 'NN LOCATION' headings print as one merged cell
                    phase = None
                    heading = joined
                    heading_pending = True
                    if section.startswith("agg"):
                        cur.warnings.append(f"heading {heading!r} inside "
                                            "aggregate section")
                        section = "precinct"
                    continue
                if heading_pending:
                    heading = heading + " " + joined
                    continue
                cur.warnings.append(f"ignored single-cell line {joined!r}")
                continue

            # ---- data rows
            if texts[0] in ("Normal", "Absentee", "Total"):
                phase = None
                cur._hdr_done = True
                got = parse_row_n(texts[1:])
                if got is None:
                    cur.warnings.append(f"unparsed row {texts[0]} {joined[:80]}")
                    continue
                n, votes, over, under, p = got
                if cur.n is None:
                    cur.n = n
                elif n != cur.n:
                    cur.warnings.append(f"row has {n} cols, contest has {cur.n}"
                                        f": {joined[:70]}")
                    n = min(n, cur.n)
                    votes = votes[:n]
                    if cur.anchors is not None:
                        votes += [0] * max(0, cur.n - n)
                # vote-column x intervals from the first prefix-5 data row:
                # candidate j's column spans its votes cell x0 .. pct cell x1
                if cur.anchors is None and p == 5 and n == cur.n:
                    cur.anchors = [(cells[1 + 5 + 2 * j][0],
                                    cells[1 + 5 + 2 * j + 1][1])
                                   for j in range(cur.n)]
                if section == "precinct":
                    if texts[0] != "Normal":
                        continue  # precinct Absentee rows are all-zero
                    if heading is None:
                        cur.warnings.append("data row with no precinct heading "
                                            f"({joined[:60]})")
                    else:
                        heading_pending = False
                        vec = cur.vec(heading)
                        for j, v in enumerate(votes[:len(vec)]):
                            vec[j] += v or 0
                elif section == "agg:cp":
                    if texts[0] == "Normal" and any(votes):
                        cur.cp = (cur.cp or [0] * cur.n)
                        for j, v in enumerate(votes[:cur.n]):
                            cur.cp[j] += v or 0
                elif section == "agg:ab":
                    if texts[0] == "Absentee" and any(votes):
                        cur.ab = (cur.ab or [0] * cur.n)
                        for j, v in enumerate(votes[:cur.n]):
                            cur.ab[j] += v or 0
                elif section == "agg:total":
                    if texts[0] == "Total":
                        cur.grand = votes[:cur.n]
                continue

            # ---- precinct heading start (leading integer cell)
            if re.fullmatch(r"\d+", texts[0]):
                phase = None
                cur._hdr_done = True
                heading = " ".join(texts)
                heading_pending = True
                if section.startswith("agg"):
                    cur.warnings.append(f"heading {heading!r} inside aggregate "
                                        "section (resetting to precinct)")
                    section = "precinct"
                continue

            # ---- heading wrap or header name band cells
            if heading_pending:
                heading = heading + " " + joined
                continue
            if phase == "names" and not cur._hdr_done:
                for x0, x1, t in cells:
                    if not _is_junk_cell(t):
                        cur.name_cells.append((order, x0, x1, t))
                        order += 1
    return contests


def _precinct_label(heading):
    """'20 GRANDVIEW SCHOOL' -> 'Grandview School' (leading number dropped)."""
    txt = re.sub(r"^\d+\s+", "", heading).strip()
    out = []
    for w in txt.split():
        if "." in w:
            out.append(w)  # keep St. / K.C. as printed
        else:
            out.append(w.capitalize())
    return " ".join(out)


def build_names(contests):
    for cur in contests:
        ivs = cur.anchors
        if not ivs or not cur.name_cells:
            if cur.name_cells or cur.n:
                cur.warnings.append("no anchors/name cells for header")
            cur.cands = [("?", "")] * (cur.n or 0)
            continue
        # header cells are LEFT-ALIGNED ~20pt left of their column's votes
        # cell; boundaries sit just left of each column's pct right edge
        bounds = [ivs[j][1] - 5.0 for j in range(len(ivs) - 1)]

        def col_of(xc):
            for j, b in enumerate(bounds):
                if xc < b:
                    return j
            return len(bounds)

        cols = defaultdict(list)
        parties = defaultdict(str)
        for _o, x0, x1, t in cur.name_cells:
            c = (x0 + x1) / 2.0
            pm = _PARTY_TOK.match(t)
            if pm:
                parties[col_of(x0)] = parties[col_of(x0)] or pm.group(1).upper()
                continue
            tail = _PARTY_TAIL.search(t)  # merged 'NAME (DEM)' cell
            if tail:
                name_txt = t[:tail.start()]
                j = col_of(x0)
                parties[j] = parties[j] or tail.group(1).upper()
                if name_txt.strip() and not _is_junk_cell(name_txt):
                    cols[j].append((_o, name_txt.strip()))
                continue
            if _is_junk_cell(t):
                continue
            cols[col_of(x0)].append((_o, t))
        cands = []
        for j in range(len(ivs)):
            toks = sorted(cols.get(j, []))
            name = " ".join(t for _, t in toks).strip()
            cands.append((name, parties.get(j, "")))
        if len(cands) != (cur.n or 0):
            cur.warnings.append(f"name columns {len(cands)} != data cols {cur.n}")
        cur.cands = cands


def _nearest(x, anchors):
    return min(range(len(anchors)), key=lambda j: abs(x - anchors[j]))


# ---------------------------------------------------------------------------
# Office / candidate normalization
# ---------------------------------------------------------------------------

def normalize_contest(cur, certified, raw):
    """-> (office, district, cand_transform).  cand_transform maps
    (name, party) -> (candidate, party) for output rows."""
    title = cur.title
    if title.startswith("RETAIN "):
        key = guess_retention_office(title.lower())
        if key is None:
            return title, "", lambda n, p: (titlecase_name(n), p)
        # certified judges for this office: party 'Yes Votes' rows, verbatim
        # spelling from the certified file (its keys are lowercased)
        judges = sorted({c for (o, d, p, c) in raw
                         if o.lower() == key and p == "Yes Votes"})
        # match the printed judge name to a certified candidate
        def _alnum(s):
            return re.sub(r"[^a-z0-9]", "", s.lower())
        printed = _alnum(title.replace("RETAIN", "").replace("JUDGE", "")) \
            if "SUPREME" in title else _alnum(cur.judge)
        pick = None
        for jd in judges:
            if _alnum(jd) in printed or printed in _alnum(jd):
                pick = jd
        if pick is None and len(judges) == 1:
            pick = judges[0]
        if pick is None:
            return title, "", lambda n, p: (titlecase_name(n), p)
        # certified office spelling, not key.title()
        office_str = next((o for (o, _d, _p, _c) in raw
                           if o.lower() == key), key.title())
        def tf(n, p, office=office_str, judge=pick):
            if n.upper() == "YES":
                return (judge, "Yes Votes")
            if n.upper() == "NO":
                return (judge, "No Votes")
            return (titlecase_name(n), p)
        return office_str, "", tf

    m = re.match(r"CIRCUIT JUDGE CIRCUIT (\d+) DIVISION (\d+)$", title)
    if m:
        office, dist = "Circuit Judge", f"{m.group(1)} Division {m.group(2)}"
        return office, dist, lambda n, p: (titlecase_name(n), p)

    office, dist = normalize_office(title)
    return office, dist, lambda n, p: (titlecase_name(n), p)


def main():
    contests = parse_pdf(SRC)
    build_names(contests)
    certified = county_certified(COUNTY)
    raw = county_certified_raw(COUNTY)

    rows, warns = [], []
    for cur in contests:
        office, dist, tf = normalize_contest(cur, certified, raw)
        emitted = defaultdict(list)   # cand-key -> total, for grand check
        for heading, votes in cur.prec.items():
            prec = _precinct_label(heading)
            for (name, party), v in zip(cur.cands, votes):
                cand, p = tf(name, party)
                rows.append([COUNTY, prec, office, dist, p, cand, v])
                emitted[p, cand.lower()].append((prec, v))
        for label, agg in (("Central Poll", cur.cp), ("Absentee", cur.ab)):
            if agg and any(agg):
                for (name, party), v in zip(cur.cands, agg):
                    cand, p = tf(name, party)
                    rows.append([COUNTY, label, office, dist, p, cand, v])
        # grand-total validation
        if cur.grand is not None:
            for j in range(cur.n):
                name, party = cur.cands[j]
                cand, p = tf(name, party)
                s = sum(v for (_, v) in emitted.get((p, cand.lower()), [])) \
                    + (cur.cp[j] if cur.cp else 0) + (cur.ab[j] if cur.ab else 0)
                if cur.grand[j] != s:
                    warns.append(f"  [!] '{cur.title}' cand {name}: "
                                 f"precincts+CP+AB {s} != printed grand {cur.grand[j]}")

    warns.extend(w for cur in contests for w in
                 [f"  [{cur.title[:40]}] {w}" for w in cur.warnings])

    # certified reconciliation: for contest keys the certified file covers,
    # adopt its exact party/candidate spelling (fixes candidates whose party
    # token the print omitted, e.g. USH8's Rebecca Sharpe Lombard)
    by_key = defaultdict(set)
    for (o, d, p, c) in raw:
        by_key[(o.lower(), d, c.lower())].add((p, o, c))
    fixed = 0
    for r in rows:
        opts = by_key.get((r[2].lower(), r[3], r[5].lower()))
        # only fill a *missing* printed party (and match the certified
        # candidate spelling); never touch Yes Votes/No Votes retention rows
        if opts and len(opts) == 1 and r[4] == "":
            p, o, c = next(iter(opts))
            if (r[4], r[5], r[2]) != (p, c, o):
                r[4], r[5], r[2] = p, c, o
                fixed += 1
    if fixed:
        warns.append(f"  [reconciled {fixed} rows to certified party/name]")

    out = output_path(COUNTY)
    write_csv(out, rows)
    print(f"wrote {out}: {len(rows)} rows, "
          f"{len(set(r[1] for r in rows))} precincts, {len(contests)} contests")

    for w in warns:
        print(w)

    bad, msgs = crosscheck(rows, certified, COUNTY)
    print("\n".join(msgs))
    missing = reverse_check(rows, certified, COUNTY)
    for k in missing:
        print(f"  [MISSING from CSV] {k}")
    return bad


if __name__ == "__main__":
    sys.exit(main())
