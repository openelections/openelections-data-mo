#!/usr/bin/env python3
"""Parse the Chariton County (Dominion SOVC, scanned) 2026-11-03 general
OCR cache into an OpenElections CSV.

Layout (verified on every page): one table of 15 rows per page -- banner row
('Turnout | <TITLE>'), header row [Reg. Voters, Ballots Cast, % Turnout,
Write-in, Reg. Voters, Total Votes, <CAND (PARTY)> ... (votes+pct pairs),
WRITE IN, Over votes, Under votes], then 12-13 data rows (11 precincts +
ABSENTEE + a trailing county 'Total' row).

Row anatomy: every row is [leading junk/name cells...][reg, ballots, %turnout,
write-in-ballots, reg2, TOTAL VOTES, v1, p1, ..., vn, pn, over, under].
So TOTAL VOTES sits at index (leading_cells + 5) and candidate votes at
TV_idx+1+2k.  Vote columns are read POSITIONALLY and validated against the
printed Total Votes, so turnout/write-in/Over-Under cells can never shift
the slice.

Attribution: OCR sometimes drops a precinct's label cell entirely (p010)
or leaves the 'Jurisdiction Wide' county banner merged in front of row 1
(every page).  Rows are therefore keyed by their constant Reg. Voters value
(unique per precinct in-turnout pages identical across pages) with the
printed label used when it is present, so a missed label can never
mis-attribute a row.  The trailing 'Total' row is county-level: excluded
from data, kept for a per-contest printed-total validation.

Run:  uv run 2026/parsers/parse_general_chariton.py
"""
import html
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_general_common import (  # noqa: E402
    ELECTION, OUT_DIR, county_slug, county_certified, crosscheck,
    reverse_check, guess_retention_office, retention_pairs, normalize_office,
    normalize_party, titlecase_name,
)
from parse_primary_sources import write_csv  # noqa: E402
from parse_primary_ocr import _reconcile_names  # noqa: E402

CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ocr_cache")
CDIR = "Chariton_MO_Official_Results_11_03_26"

_PARTY_SUFFIX = re.compile(r"^(.*)\s+\((REPUBLICAN|REP|DEM|DEMOCRATIC|LIB|"
                           r"LIBERTARIAN|GREEN|GRE|CONSTITUTION|CST|"
                           r"NONPARTISAN|NON|IND)\)$", re.I)
_SKIP_HDR = ("reg. voters", "ballots cast", "% turnout", "write-in",
             "total votes", "over votes", "under votes", "over", "under")


def _tables(md):
    for m in re.finditer(r"<table[^>]*>(.*?)</table>", md):
        rows = []
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", m.group(1)):
            rows.append([html.unescape(re.sub(r"<[^>]+>", "", c)).strip()
                         for c in re.findall(r"<td[^>]*>(.*?)</td>", row)])
        yield rows


def _title_of(row0):
    parts = [c.strip() for c in row0 if c.strip() and c.strip().lower() != "turnout"]
    return re.sub(r"\s+", " ", " ".join(parts))


def _hdr_cands(row1):
    """(name, party) pairs from the header row, keeping printed order.
    'WRITE IN' is a candidate ('Write-in' turnout column is not)."""
    out = []
    for c in row1:
        t = re.sub(r"\s+", " ", c.strip())
        low = t.lower()
        if not t or low in _SKIP_HDR or low == "write-in":
            continue
        m = _PARTY_SUFFIX.match(t)
        if low == "write in":
            out.append(("Write-Ins", "WI"))
            continue
        if m:
            out.append((m.group(1).strip().title(),
                        normalize_party(m.group(2))))
            continue
        if t.upper() in ("YES", "NO"):
            out.append((t.title(), ""))
            continue
        name = t.title() if not t.isupper() else t
        out.append((name, ""))
    return out


def _is_num(c):
    return bool(re.fullmatch(r"[\d,]+", c.strip()))


def _row_votes(cells, n):
    """Candidate votes from one data row: the (v, pct, v, pct, ...) block
    following TOTAL VOTES.  TOTAL VOTES is identified as the leftmost
    numeric cell X such that the n contiguous vote/pct pairs starting right
    after it sum to X -- misaligned starts inevitably put a percent token in
    a vote slot and are rejected.  Handles dash cells and junk anywhere in
    the turnout skeleton, and recovers a single trailing truncated pair as
    X minus the others.  Returns (votes, total_votes) or (None, None)."""
    idx_num = [i for i, c in enumerate(cells) if _is_num(c)]
    for pos, s in enumerate(idx_num):
        if pos == 0:
            continue  # TV needs a numeric cell to its left
        if not _is_num(cells[s - 1]):
            continue
        tv = int(cells[s - 1].replace(",", ""))
        votes, i, ok = [], s, True
        while len(votes) < n and i < len(cells):
            c = cells[i].replace(",", "").strip()
            m = re.fullmatch(r"(\d+)\s+\d[\d.,]*%", c)
            if m:
                votes.append(int(m.group(1)))
            elif re.fullmatch(r"\d+", c):
                votes.append(int(c))
            elif c in ("", "-"):
                votes.append(0)
            else:
                ok = False
                break
            i += 2
        if not ok:
            continue
        if len(votes) == n - 1 and i >= len(cells):
            votes.append(tv - sum(votes))   # trailing pair truncated
        if len(votes) != n or sum(votes) != tv:
            continue
        return votes, tv
    return None, None


def main():
    cert = county_certified("Chariton")
    ret = retention_pairs("Chariton")
    cdir = os.path.join(CACHE_DIR, CDIR)
    pages = sorted(int(m.group(1)) for m in
                   (re.match(r"p(\d+)\.md$", f)
                    for f in os.listdir(cdir)) if m)

    # ---- pass A: parse every (page, title, candidates, rows) and collect
    # raw data rows: [page, tkey, cands, lab, first_num, tv, votes] ----
    warns = []
    raw = []
    reg_votes = {}      # reg(int) -> {label: count}; majority wins
    for page in pages:
        md = open(os.path.join(cdir, f"p{page:03d}.md")).read()
        for rows in _tables(md):
            if len(rows) < 3:
                continue
            title = _title_of(rows[0])
            cands = _hdr_cands(rows[1])
            if not title:
                warns.append(f"p{page:03d}: no title")
                continue
            if "precincts" in title.lower():
                continue
            tkey = re.sub(r"\s+", " ", title).upper()
            for cells in rows[2:]:
                # printed label: first alphabetic cell that is not the
                # county banner junk or 'Total'
                lab = None
                for c in cells:
                    t = c.strip()
                    if not t or not re.search(r"[A-Za-z]", t):
                        continue
                    if "jurisdiction" in t.lower():
                        continue
                    lab = t
                    break
                num_idx = [i for i, c in enumerate(cells) if _is_num(c)]
                first_num = (int(cells[num_idx[0]].replace(",", ""))
                             if num_idx else None)
                votes, tv = _row_votes(cells, len(cands))
                if lab and lab.lower() == "total":
                    continue  # junk duplicate / county row
                if first_num == 5376:
                    continue  # county Total row (any label)
                if votes is None:
                    if lab and first_num is not None:
                        warns.append(f"p{page:03d} {tkey} {lab}: bad row")
                    continue
                raw.append([page, tkey, cands, lab, first_num, votes, tv])
                if lab and first_num:
                    reg_votes.setdefault(first_num, {})
                    reg_votes[first_num][lab] = \
                        reg_votes[first_num].get(lab, 0) + 1

    reg_map = {r: max(v.items(), key=lambda kv: kv[1])[0]
               for r, v in reg_votes.items()}
    for r, labs in sorted(reg_map.items()):
        if len(labs) > 1 or len(reg_votes[r]) > 1:
            print(f"  [~] reg {r}: majority label {labs!r} "
                  f"(votes {reg_votes[r]})")

    # ---- pass B: resolve each row to a precinct ----
    entries = []          # (tkey, cands, prec, votes)
    for page, tkey, cands, lab, first_num, votes, tv in raw:
        prec = None
        if first_num == 190:
            prec = "ABSENTEE"       # reg1 prints '-' for Absentee
        elif first_num in reg_map:
            prec = reg_map[first_num]
            if lab and lab != reg_map[first_num]:
                warns.append(f"p{page:03d} {tkey} {lab}: label shifted "
                             f"-> {reg_map[first_num]} (reg {first_num})")
        elif lab:
            prec = lab
        else:
            warns.append(f"p{page:03d} {tkey}: unresolvable reg "
                         f"{first_num}")
            continue
        entries.append([tkey, cands, prec, votes])

    def emit():
        rows_out = []
        for tkey, cands, prec, votes in entries:
            low = tkey.lower()
            # retention questions -> certified schema
            rkey = guess_retention_office(low)
            if rkey and rkey in ret and cands and \
                    {c[0].upper() for c in cands} <= {"YES", "NO"}:
                office, judge = ret[rkey]
                for (cname, _cp), v in zip(cands, votes):
                    party = f"{cname.title()} Votes"
                    rows_out.append(["Chariton", prec, office, "", party,
                                     judge, v])
                continue
            office, dist = normalize_office(tkey)
            am = re.search(r"AMENDMENT NO\.\s*(\d+)", tkey, re.I)
            if am:
                office, dist = f"Constitutional Amendment {am.group(1)}", ""
            for (cname, cparty), v in zip(cands, votes):
                if cname == "Write-Ins":
                    party, nn = "WI", "Write-Ins"
                else:
                    party, nn = cparty, titlecase_name(cname)
                rows_out.append(["Chariton", prec, office, dist or "", party,
                                 nn, v])
        return rows_out

    rows = emit()

    rows, _renames = _reconcile_names(rows, cert, "Chariton")
    bad, msgs = crosscheck(rows, cert, "Chariton")
    print("\n".join(m for m in msgs if not m.startswith("  [?]")))
    nq = sum(1 for m in msgs if m.startswith("  [?]"))
    if nq:
        print(f"  [?] {nq} rows not in certified file (local contests etc.)")
    miss = reverse_check(rows, cert, "Chariton")
    for k in miss:
        print(f"  [MISSING from CSV] {k}")
    for w in warns:
        print(f"  [!] {w}")
    path = os.path.join(OUT_DIR,
                        f"{ELECTION}__{county_slug('Chariton')}__precinct.csv")
    write_csv(path, rows)
    n_prec = len(set(r[1] for r in rows))
    print(f"  wrote {path}  ({len(rows)} rows, {n_prec} precincts), "
          f"crosscheck mismatch(es): {bad}")
    return bad


if __name__ == "__main__":
    sys.exit(main())
