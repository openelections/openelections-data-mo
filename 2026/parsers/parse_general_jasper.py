#!/usr/bin/env python3
"""Parse the Jasper County 2026-11-03 general-election sources.

Sources (ES&S-style vendor):
  * "Jasper MO official results 11.03.26.pdf" -- county totals per contest,
    clean 'Candidate Party Total' blocks; supplies the candidate ORDER for
    each contest plus a printed crosscheck baseline.  Extra named write-ins
    can trail a block as 'Total' + 'Name WRITE-IN v pct%' micro-rows.
  * "Jasper MO official results by precinct 11.03.26.pdf" (60 pages) -- the
    precinct matrix.  Page anatomy per contest (page sequence alternates):
      A-type pages: per-row [precinct, Times Cast, Registered, precinct
        repeat, vote1, vote2, ... (trailing Total Votes if the page
        completes the contest's candidate list)];
      B-type pages: same rows minus the turnout columns / precinct repeat,
        continuing the candidate list, ending in Total Votes.
    The candidate column set RESTARTS on every A-type page (each page pair
    is one 29-ish-row precinct block), so a running cursor assigns county-
    file candidates in order: A page -> cursor 0; B page -> continue;
    Total column ends a block.  Candidate-name header cells are rotated
    (extracted text is reversed garbage) -- names come from the county file
    in order, validated by bijecting each column's contest sum onto the
    county-file votes.

Precinct rows include the counting groups Absentee / Central Poll /
Provisional / Federal (kept, matching the 2026 primary Jasper CSV) and junk
aggregate rows ('County - Total', 'Cumulative' headers) which are skipped.

Run:  uv run 2026/parsers/parse_general_jasper.py [--dump]
"""
import os
import re
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_general_common import (  # noqa: E402
    SRC_DIR, ELECTION, county_certified, crosscheck, reverse_check, output_path,
    guess_retention_office, retention_lookup, retention_office_case,
)
from parse_primary_sources import (  # noqa: E402
    clean_candidate, is_ballot_measure, normalize_office, titlecase_name,
)

from natural_pdf import PDF  # noqa: E402

COUNTY = "Jasper"
COUNTY_FILE = "Jasper MO official results 11.03.26.pdf"
PREC_FILE = "Jasper MO official results by precinct 11.03.26.pdf"
RETENTION = {}
RETENTION_OFFICE = {}

_NUM_RE = re.compile(r"^[\d,]+$")
_CAND_RE = re.compile(r"^(.+?)\s+(REP|DEM|LIB|GRE|IND|CST|NON|WRITE-IN)\s+"
                      r"([\d,]+)\s+[\d.]+%$")
_PLAIN_WI_RE = re.compile(r"^Write-?in\s+([\d,]+)\s+[\d.]+%$")
_YN_RE = re.compile(r"^(YES|NO)\s+([\d,]+)\s+[\d.]+%$")
_TOTV_RE = re.compile(r"^Total Votes\s+([\d,]+)$")
_VOTE4_RE = re.compile(r"\(Vote for \d+\)\s*$")
_JUNK_LABELS = {"County", "County - Total", "Cumulative", "Cumulative - Total",
                "Times Cast", "Registered Voters"}


def _num(t):
    return int(t.replace(",", ""))


# ---------------------------------------------------------------------------
# county-results file: ordered contests
# ---------------------------------------------------------------------------

def parse_county_file(path):
    """-> ordered [(title, [(label, party, votes), ...]), ...]."""
    pdf = PDF(path)
    lines = []
    for pg in pdf.pages:
        for ln in (pg.extract_text() or "").split("\n"):
            ln = ln.strip()
            if ln:
                lines.append(ln)
    contests, cur_title, cur_cands = [], None, []

    def flush():
        if cur_title is not None:
            contests.append((cur_title, list(cur_cands)))

    for ln in lines:
        if ln.startswith("Page:") or ln in ("Total", "Candidate Party Total"):
            continue
        if _TOTV_RE.match(ln) or re.match(r"^Times Cast\b", ln):
            continue
        m = _CAND_RE.match(ln)
        if m:
            cur_cands.append((m.group(1).strip(), m.group(2),
                              int(m.group(3).replace(",", ""))))
            continue
        m = _PLAIN_WI_RE.match(ln)
        if m:
            cur_cands.append(("Write-in", "WRITE-IN",
                              int(m.group(1).replace(",", ""))))
            continue
        m = _YN_RE.match(ln)
        if m:
            cur_cands.append((m.group(1).title(), "",
                              int(m.group(2).replace(",", ""))))
            continue
        if _VOTE4_RE.search(ln):
            flush()
            cur_title, cur_cands = ln, []
            continue
    flush()
    return contests


# ---------------------------------------------------------------------------
# precinct matrix
# ---------------------------------------------------------------------------

def _page_lines(pg):
    """Rows of the page as lists of (x0, text) cells, y-banded."""
    els = [e for e in pg.find_all('text') if e.text.strip()]
    tops = sorted(set(round(e.top, 1) for e in els))
    bands, cur = [], []
    for t in tops:
        if cur and t - cur[-1] <= 3.5:
            cur.append(t)
        else:
            if cur:
                bands.append(cur)
            cur = [t]
    if cur:
        bands.append(cur)
    rows = []
    for b in bands:
        cells = sorted([e for e in els if b[0] - 3.5 <= e.top <= b[-1] + 3.5],
                       key=lambda e: e.x0)
        rows.append([(c.x0, c.text.strip()) for c in cells])
    return rows


def _row_cells(cells):
    """Split a row into (labels, nums, pcts)."""
    labels, nums, pcts = [], [], []
    for _, t in cells:
        if _NUM_RE.match(t):
            nums.append(t)
        elif t.endswith("%"):
            pcts.append(t)
        else:
            labels.append(t)
    return labels, nums, pcts


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _row_bands(els):
    tops = sorted(set(round(e.top, 1) for e in els))
    bands, cur = [], []
    for t in tops:
        if cur and t - cur[-1] <= 3.5:
            cur.append(t)
        else:
            if cur:
                bands.append(cur)
            cur = [t]
    if cur:
        bands.append(cur)
    return bands


def parse_precinct_file(path, contests):
    """-> (contest_rows, contest_cols, warns)

    Column identification is by rotated-header anchors: each column's
    vertical name text (extracted reversed) is fuzzy-matched against the
    county-file candidate order, so candidate columns need not sit in
    county order on the page (USH7's column layout is
    [Craig, Write-in, Total Votes, KevinVanStory]).  Numeric cells assign
    to the anchor whose [x0-10, x0+25] interval they fall into; a cell is a
    vote only if a percent cell follows within ~35pt (or it is a zero on a
    B-page, where the 'Federal' rows print no percents).  Times
    Cast / Registered / Total Votes intervals are excluded from votes.
    Row validation: candidate votes sum to the printed Total Votes cell
    (when the page carries one)."""
    import difflib
    pdf = PDF(path)
    warns = []
    contest_rows = defaultdict(dict)
    contest_cols = defaultdict(dict)
    cur = None
    pending = defaultdict(dict)  # contest_idx -> precinct -> block accumulator
    prev_cols = {}               # contest_idx -> previous page's column mapping

    for pno, pg in enumerate(pdf.pages):
        els = [e for e in pg.find_all('text') if e.text.strip()]
        bands = _row_bands(els)
        first_data_top = None
        for b in bands:
            cells = [e for e in els if b[0] - 3.5 <= e.top <= b[-1] + 3.5]
            if any(_NUM_RE.match(e.text.strip()) for e in cells):
                first_data_top = b[0]
                break
        # title
        title = None
        for i, b in enumerate(bands):
            cells = [e for e in els if b[0] - 3.5 <= e.top <= b[-1] + 3.5]
            for e in cells:
                if _VOTE4_RE.search(e.text.strip()):
                    title = e.text.strip()
                    break
            if title:
                break
        if title:
            match = [i for i, (t, _) in enumerate(contests) if t == title]
            if not match:
                warns.append(f"  [X] p{pno+1}: title {title!r} not in county file")
                continue
            cur = match[0]
        elif cur is None:
            continue  # turnout pages 1-2 / junk before first title

        title_c, cands = contests[cur]
        cand_norm = [_norm(l) for l, _, _ in cands]
        # -- rotated header anchors (above the first data row)
        anchors = defaultdict(list)
        for e in els:
            if e.top >= (first_data_top or 999) - 2:
                continue
            if (e.x1 - e.x0) <= 12 and len(e.text.strip()) <= 2:
                anchors[round(e.x0, 0)].append(e)
        col_info = {}          # x_anchor -> ('cand', idx) | ('total',) | ('turnout',)
        for x0, chs in anchors.items():
            chs.sort(key=lambda e: e.top)
            vt = _norm("".join(e.text for e in chs)[::-1])
            if not vt:
                continue
            if vt in ("timescast", "registered", "voters", "registeredvoters",
                      "precinct", "qualifiedwritein") or "qualified" in vt:
                col_info[x0] = ("turnout",)
                continue
            if difflib.SequenceMatcher(None, vt, "totalvotes").ratio() > 0.75:
                col_info[x0] = ("total",)
                continue
            best, bi, bs = None, None, 0.0
            for ci, cn in enumerate(cand_norm):
                if not cn:
                    continue
                r = difflib.SequenceMatcher(None, vt, cn).ratio()
                if cn in vt and len(cn) >= 4:
                    r = max(r, 0.95)
                if r > bs:
                    bi, bs = ci, r
            if bs >= 0.55 and bi is not None:
                col_info[x0] = ("cand", bi)
        cand_x = [x for x, info in col_info.items() if info[0] == "cand"]
        total_x = [x for x, info in col_info.items() if info[0] == "total"]
        turn_x = [x for x, info in col_info.items() if info[0] == "turnout"]
        cand_idx_at = [col_info[x][1] for x in cand_x]
        if len(set(cand_idx_at)) != len(cand_idx_at):
            # long candidate names wrap into a second anchor x-column that
            # also fuzzy-matches; keep the leftmost anchor per candidate
            seen_idx, keep = set(), []
            for x, info in sorted(col_info.items()):
                if info[0] == "cand":
                    if info[1] in seen_idx:
                        col_info[x] = ("turnout",)  # duplicate anchor
                        continue
                    seen_idx.add(info[1])
            cand_x = [x for x, info in col_info.items() if info[0] == "cand"]
            cand_idx_at = [col_info[x][1] for x in cand_x]
        if not cand_x:
            # headerless continuation pages (e.g. SH163's p22) print no
            # rotated headers -- reuse the previous page's column mapping
            prev = prev_cols.get(cur)
            if prev:
                cand_x, total_x, turn_x, cand_idxs = prev
                warns.append(f"  [f] p{pno+1} {title_c}: no anchors; reused "
                             f"previous page columns")
            else:
                warns.append(f"  [X] p{pno+1} {title_c}: no candidate anchors "
                             f"matched (anchors={dict(col_info)})")
                continue
        else:
            cand_idxs = [col_info[x][1] for x in cand_x]
            prev_cols[cur] = (cand_x, total_x, turn_x, cand_idxs)
        contest_cols[cur][pno] = sorted(cand_idxs)

        def iv(xa):
            return (xa - 10, xa + 25)

        for b in bands:
            if first_data_top is not None and b[0] < first_data_top - 0.5:
                continue
            cells = sorted([e for e in els if b[0] - 3.5 <= e.top <= b[-1] + 3.5],
                           key=lambda e: e.x0)
            labels = [e.text.strip() for e in cells
                      if not _NUM_RE.match(e.text.strip())
                      and not e.text.strip().endswith("%")]
            nums = [(e.x0, e.x1, e.text.strip()) for e in cells
                    if _NUM_RE.match(e.text.strip())]
            if not nums:
                continue
            lab0 = labels[0] if labels else ""
            if re.match(r"^Page: \d+ of \d+$", lab0) or \
                    re.match(r"^\d{1,2}/\d{1,2}/\d{4}", lab0):
                continue
            if lab0 in _JUNK_LABELS or lab0.startswith("Cumulative") or \
                    all(l in _JUNK_LABELS for l in labels):
                continue
            prec = lab0.strip()
            # map cells to columns
            votes_map, total_val = {}, None
            pct_cells = [c for c in cells if c.text.strip().endswith("%")]
            for (x0, x1, txt) in nums:
                cx = (x0 + x1) / 2
                val = _num(txt)
                # total column first, then candidate, then turnout: the
                # rotation sub-anchors ('(REP)', 'QualifiedWriteIn') sit
                # right of the name anchor and overlap the vote cells
                if any(a - 10 <= cx <= a + 25 for a in total_x):
                    if total_val is not None and total_val != val:
                        warns.append(f"  [X] p{pno+1} {title_c} {prec!r}: two "
                                     f"total cells? {total_val} vs {val}")
                    total_val = val
                    continue
                hits = [i for i, a in enumerate(cand_x)
                        if iv(a)[0] <= cx <= iv(a)[1]]
                if len(hits) > 1:
                    warns.append(f"  [.] p{pno+1} {title_c} {prec!r}: cell "
                                 f"{txt}@{x0:.0f} matches {len(hits)} "
                                 f"candidate intervals")
                    continue
                if len(hits) == 1:
                    cidx = col_info[cand_x[hits[0]]][1]
                    # a vote cell has a percent cell right after it; zeros on
                    # B-type pages (no turnout anchors, 'Federal' rows) may not
                    has_pct = any(c.x0 - x1 <= 35 and c.x1 > x1
                                  for c in pct_cells)
                    if not has_pct and val != 0 and turn_x:
                        warns.append(f"  [.] p{pno+1} {title_c} {prec!r}: "
                                     f"nonzero {txt}@{x0:.0f} has no pct, "
                                     f"skipped")
                        continue
                    votes_map[cidx] = val
                    continue
                if not any(a - 10 <= cx <= a + 25 for a in turn_x):
                    warns.append(f"  [.] p{pno+1} {title_c} {prec!r}: stray "
                                 f"cell {txt}@{x0:.0f} matched no column")
                    continue
            if not votes_map:
                continue
            # accumulate the precinct's block (a block's printed Total spans
            # all pages of the block, e.g. Fitz/Wilson on the A page +
            # Coffell/Write-in on the B page)
            pend = pending[cur].setdefault(prec, {"votes": {}, "total": None})
            for cidx, v in votes_map.items():
                if cidx in pend["votes"] and pend["votes"][cidx] != v:
                    warns.append(f"  [X] {title_c} {prec!r}: conflicting votes "
                                 f"{pend['votes'][cidx]} vs {v} for column "
                                 f"{cidx}")
                pend["votes"][cidx] = v
            if total_val is not None:
                if pend["total"] is not None and pend["total"] != total_val:
                    warns.append(f"  [X] {title_c} {prec!r}: two total values "
                                 f"{pend['total']} vs {total_val}")
                pend["total"] = total_val
            # completion: every county candidate column seen (the named
            # write-in columns are optional -- they print after Total) and a
            # Total present -> validate: Jasper's printed Total row INCLUDES
            # the generic write-in column but EXCLUDES the named one
            main = [j for j, (l, p, _) in enumerate(cands)
                    if not (p == "WRITE-IN" and l.lower() != "write-in")]
            if pend["total"] is not None and \
                    all(j in pend["votes"] for j in range(len(cands))):
                s_all = sum(pend["votes"].values())
                s_main = sum(pend["votes"][j] for j in main)
                tot = pend["total"]
                if s_all != tot and s_main != tot:
                    warns.append(f"  [!] {title_c} {prec!r}: block sum "
                                 f"{s_all} (main {s_main}) != printed Total "
                                 f"{tot}")
                del pending[cur][prec]
                contest_rows[cur][prec] = dict(pend["votes"])
    # any precincts that never completed a block
    for ci_, pend_map in pending.items():
        for prec, pv in pend_map.items():
            warns.append(f"  [?] {contests[ci_][0]} {prec!r}: incomplete "
                         f"block votes={pv['votes']} total={pv['total']}")
    return contest_rows, contest_cols, warns


# ---------------------------------------------------------------------------
# assembly
# ---------------------------------------------------------------------------

def emit(rows_in, contests):
    rows, warns = [], []
    for idx, (title, cands) in enumerate(contests):
        office_raw = re.sub(r"\s*\(Vote for \d+\)\s*$", "", title)
        office, dist = normalize_office(office_raw)
        low = title.lower()
        for prec, cmap in rows_in[idx].items():
            for j, v in cmap.items():
                if j >= len(cands):
                    continue
                label, party, _votes = cands[j]
                if is_ballot_measure(office):
                    rows.append([COUNTY, prec, office, dist, "",
                                 clean_candidate(label, is_ballot_measure=True), v])
                elif label.lower() == "write-in":
                    rows.append([COUNTY, prec, office, dist, "WI",
                                 "Write-Ins", v])
                else:
                    rkey = guess_retention_office(low)
                    if party == "" and label.upper() in ("YES", "NO") and rkey \
                            and rkey in RETENTION:
                        rows.append([COUNTY, prec,
                                     RETENTION_OFFICE.get(rkey, rkey), dist,
                                     f"{label.title()} Votes",
                                     RETENTION[rkey], v])
                    else:
                        p = {"WRITE-IN": "WI"}.get(party, party)
                        # county-file labels are already properly cased
                        rows.append([COUNTY, prec, office, dist, p, label, v])
    return rows, warns


def main():
    dump = "--dump" in sys.argv
    cert0 = county_certified(COUNTY)
    RETENTION.update(retention_lookup(cert0))
    RETENTION_OFFICE.update(retention_office_case(COUNTY))
    contests = parse_county_file(os.path.join(SRC_DIR, COUNTY_FILE))
    print(f"{len(contests)} contests from county file")
    if dump:
        for t, c in contests:
            print(f"   {t} <- {c}")
        return 0
    rows_in, cols, warns = parse_precinct_file(os.path.join(SRC_DIR, PREC_FILE),
                                               contests)
    for w in warns:
        print(w)
    print(f"{len(rows_in)} contests parsed from matrix")

    # column-count / candidate-count sanity per contest: page A col counts
    print("\n-- per-contest column structure:")
    for idx in sorted(cols):
        title, cands = contests[idx]
        pages = sorted(cols[idx])
        pattern = [cols[idx][p][0] for p in pages if cols[idx][p]]
        tot = sum(pattern[:])
        print(f"  {title[:58]:<58} cand={len(cands)} pages={pages} "
              f"cols/page={pattern}")

    # bijection check: each column's contest sum vs county votes (in order)
    print("\n-- column sums vs county file (per contest):")
    fixes = {}
    for idx in sorted(rows_in):
        title, cands = contests[idx]
        sums = defaultdict(int)
        for prec, cm in rows_in[idx].items():
            for j, v in cm.items():
                sums[j] += v
        maxj = max(sums) + 1 if sums else 0
        got = [sums[j] for j in range(maxj)]
        expect = [v for _, _, v in cands]
        if got == expect:
            continue
        if sorted(got) == sorted(expect):
            # column order differs from county order: biject on values
            from collections import Counter
            fix = {}
            used = set()
            ok = True
            for j in range(maxj):
                m = [k for k, v in enumerate(expect)
                     if v == sums[j] and k not in used]
                if not m:
                    ok = False
                    break
                used.add(m[0])
                fix[j] = m[0]
            if ok:
                fixes[idx] = fix
                print(f"  [fix] {title}: column sums {got} reordered into "
                      f"county order {expect}")
            else:
                print(f"  [X] {title}: sums {got} do not biject onto "
                      f"county {expect}")
        else:
            print(f"  [X] {title}: sums {got} != county {expect}")

    # apply fixes
    for idx, fix in fixes.items():
        new = {}
        for prec, cm in rows_in[idx].items():
            new[prec] = {fix[j]: v for j, v in cm.items()}
        rows_in[idx] = new

    rows, w2 = emit(rows_in, contests)
    for w in w2:
        print(w)
    out = output_path(COUNTY)
    from parse_primary_sources import write_csv
    write_csv(out, rows)
    print(f"\nwrote {out}: {len(rows)} rows, "
          f"{len(set(r[1] for r in rows))} precincts")
    cert = county_certified(COUNTY)
    bad, msgs = crosscheck(rows, cert, COUNTY)
    print("\n".join(msgs))
    miss = reverse_check(rows, cert, COUNTY)
    for k in miss:
        print(f"  [MISSING from CSV] {k}")
    return bad


if __name__ == "__main__":
    sys.exit(main())
