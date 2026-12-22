#!/usr/bin/env python3
"""
Common walkers for the vision-transcript county parsers (Dade / Ozark /
Putnam / Ripley, 2026 primary).  Transcripts live in
2026/<county>_transcripts/pNN.txt (tab-separated) and were transcribed from
200-dpi page renders of the source PDFs.  New file for these counties only;
shared ingest modules (parse_primary_sources / parse_primary_pdfs_more /
parse_primary_gates / parse_primary_ocr helpers) are imported, never edited.

Transcript line kinds:
  SOVC (Dade, Putnam):
    TITLE<TAB>CONTEST TITLE            (starts a contest table)
    CANDS<TAB>cand1<TAB>cand2 ...
    <precinct banner><TAB>Normal|Absentee<TAB>reg,tv,v1,p1,...
    Total<TAB>Normal|Absentee|Total<TAB>reg,tv,v1,p1,...
  Precinct Summary (Ozark, Ripley):
    PRECINCT<TAB>NAME
    TURNOUT<TAB>reg<TAB>ballots<TAB>pct
    TITLE<TAB>CONTEST TITLE
    CANDS<TAB>cand1<TAB>cand2 ...
    VOTES<TAB>total<TAB>v1<TAB>v2 ...
"""
import os
import re
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_primary_sources import (  # noqa: E402
    ELECTION, clean_candidate, county_slug, is_ballot_measure, normalize_office,
    write_csv,
)
from parse_primary_pdfs_more import crosscheck  # noqa: E402
from parse_primary_gates import county_certified  # noqa: E402
from parse_primary_ocr import _title_cell, _reconcile_names  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT_DIR = os.path.join(ROOT, "2026", "counties")

PROBLEMS = []


def problem(msg):
    print(f"  [X] {msg}")
    PROBLEMS.append(msg)


def warn(msg):
    print(f"  [!] {msg}")


def trans_dir(county):
    return os.path.join(ROOT, "2026", f"{county.lower()}_transcripts")


def read_pages(county):
    """[(page, lines)] with lines = (kind, parts); kinds:
    TITLE [title], CANDS [cands...], ROW [block, sub, vals], PRECINCT [name],
    TURNOUT [reg, ballots, pct], VOTES [tv, v1...]."""
    d = trans_dir(county)
    pages = []
    party_wrap = re.compile(
        r"\(?\s*(REPUBLICAN|DEMOCRAT(IC)?|LIBERTARIAN|GREEN|CONSTITUTION)"
        r"\s+PARTY\s*\)?\s*$", re.I)
    for fn in sorted(os.listdir(d)):
        m = re.match(r"p(\d+)\.txt$", fn)
        if not m:
            continue
        lines = []
        for line in open(os.path.join(d, fn)):
            line = line.rstrip("\n")
            if not line or line.startswith("#"):
                continue
            if "\t" not in line:
                # bare (tab-less) line: a wrapped title continuation
                txt = line.strip()
                if txt.lower().startswith("jurisdiction wide"):
                    continue
                prev_kind = lines[-1][0] if lines else None
                if prev_kind == "TITLE":
                    if party_wrap.search(txt) and "(" not in lines[-1][1][0]:
                        lines[-1][1][0] = lines[-1][1][0].rstrip() + " (" \
                            + txt.strip("()") + ")"
                    else:
                        lines[-1][1][0] = lines[-1][1][0].rstrip() + " " + txt
                else:
                    print(f"  [[BARE]] {fn}: {txt!r}")
                continue
            parts = line.split("\t")
            k = parts[0]
            if k in ("TITLE", "TITLE2"):
                lines.append(("TITLE", [parts[1] if len(parts) > 1 else ""]))
            elif k == "CANDS":
                lines.append(("CANDS", parts[1:]))
            elif k == "VOTES":
                lines.append(("VOTES", [p.strip() for p in parts[1:]]))
            elif k in ("PRECINCT", "TURNOUT"):
                lines.append((k, parts[1:]))
            elif k in ("NOTE", "CHECK"):
                print(f"  [[{k}]] {fn}: {' '.join(parts[1:])}")
            else:
                lines.append(("ROW", [parts[0],
                                      parts[1] if len(parts) > 1 else "",
                                      parts[2] if len(parts) > 2 else ""]))
        pages.append((int(m.group(1)), lines))
    return pages


def normalize_title(title):
    """(office, district, party) from a printed contest title."""
    office, party = _title_cell(title)
    if re.search(r"AMENDMENT", office or "", re.I):
        m = re.search(r"(\d+)", office)
        return (f"Constitutional Amendment {m.group(1)}", "", party)
    office, dist = normalize_office(office)
    return (office, dist, party)


def _votes_from_vals(vals, n):
    """[reg, tv, v1, p1, ..., vn, pn] (optionally a longer turnout prefix).
    Returns (reg, tv, votes) or None; blanks/dashes for turnout cells are
    tolerated ('-' first cells -> reg None)."""
    toks = [t.strip() for t in vals.split(",") if t.strip() != ""]

    def num(t):
        return int(t.replace(",", ""))

    is_int = lambda t: bool(re.fullmatch(r"[\d,]+", t))
    pct = lambda t: t == "-" or t.endswith("%")

    votes = []
    i = 2
    while i < len(toks) and len(votes) < n:
        if i + 1 < len(toks) and is_int(toks[i]) and pct(toks[i + 1]):
            votes.append(num(toks[i]))
            i += 2
        elif is_int(toks[i]):
            votes.append(num(toks[i]))
            i += 1
        else:
            i += 1
    if len(votes) != n:
        return None
    reg = num(toks[0]) if is_int(toks[0]) and len(toks) > 0 else None
    tv = num(toks[1]) if len(toks) > 1 and is_int(toks[1]) else None
    return reg, tv, votes


# ---------------------------------------------------------------------------
# SOVC "Statement of Votes Cast" transcripts (Dade / Putnam)
# one contest per page block, precinct banners with Normal/Absentee subrows
# ---------------------------------------------------------------------------

def sovc_entries(county):
    """-> [(printed_title, office, dist, party, precinct, cands, vec, tv)]
    with per-row and per-contest asserts; Absentee is its own precinct."""
    entries = []
    for page, lines in read_pages(county):
        # split the page into contest blocks at TITLE lines
        sections = []
        cur = None
        for kind, parts in lines:
            if kind == "TITLE":
                cur = {"title": parts[0], "cands": [], "rows": []}
                sections.append(cur)
            elif kind == "CANDS":
                cur["cands"] = parts
            elif kind == "ROW":
                cur["rows"].append(parts)
        for sec in sections:
            title, cands, rows = sec["title"], sec["cands"], sec["rows"]
            if not title or not cands:
                warn(f"p{page:03d}: empty section {title!r}")
                continue
            office, dist, party = normalize_title(title)
            n = len(cands)
            blocks = {}
            for b, sub, vals in rows:
                blob = re.sub(r"\s+", " ", b).strip()
                low = blob.lower()
                if low == "jurisdiction wide" or not blob:
                    # banner row: digits here would mean a shift; flag them
                    parsed = _votes_from_vals(vals, n)
                    if parsed and any(parsed[2]):
                        warn(f"p{page:03d} {title}: Jurisdiction-Wide row "
                             f"carries votes {parsed[2]}")
                    continue
                parsed = _votes_from_vals(vals, n)
                if parsed is None:
                    toks = [t for t in vals.split(",") if t.strip()
                            and re.fullmatch(r"[\d]+", t.strip())]
                    if toks:
                        problem(f"p{page:03d} {title} {blob} {sub}: "
                                f"unparseable vals {vals!r}")
                    continue
                reg, tv, votes = parsed
                if low.startswith("total"):
                    continue  # totals handled below
                key = "Absentee" if low.startswith("absentee") else blob
                slot = "Absentee" if sub.strip().lower() == "absentee" \
                    else "Normal"
                prev = blocks.setdefault(key, {}).get(slot)
                if prev is not None and prev != votes:
                    warn(f"p{page:03d} {title} {key} {slot}: duplicate "
                         f"different rows {prev} vs {votes}")
                blocks[key][slot] = votes
                if tv is not None and tv and sum(votes) != tv:
                    problem(f"p{page:03d} {title} {blob} {sub}: vote sum "
                            f"{sum(votes)} != printed Total Votes {tv}")
            # total rows (second pass over `rows`)
            TN = TA = TT = None
            for b, sub, vals in rows:
                if not b.lower().startswith("total"):
                    continue
                parsed = _votes_from_vals(vals, n)
                if parsed is None:
                    continue
                _, tv, votes = parsed
                if sub.strip().lower() == "normal":
                    TN = votes
                elif sub.strip().lower() == "absentee":
                    TA = votes
                else:
                    TT = votes

            def vec_of(key):
                nv = blocks.get(key, {}).get("Normal") or [0] * n
                av = blocks.get(key, {}).get("Absentee") or [0] * n
                return [x + y for x, y in zip(nv, av)]

            absentee = None
            for key in list(blocks):
                if key.upper().startswith("ABSENTEE"):
                    v = vec_of(key)
                    if any(v) or absentee is None:
                        absentee = ("Absentee", v)
            if absentee is None and TA is not None:
                absentee = ("Absentee", TA)
            prec_vecs = [(k, vec_of(k)) for k in blocks
                         if k not in ("Absentee",)
                         and not k.upper().startswith("ABSENTEE")]
            if TT is not None:
                acc = [0] * n
                for _, v in prec_vecs + ([absentee] if absentee else []):
                    acc = [x + y for x, y in zip(acc, v)]
                if acc != TT:
                    problem(f"p{page:03d} {title}: precinct+absentee sum "
                            f"{acc} != printed Total {TT}")
                if TN is not None:
                    psum = [sum(v[i] for _, v in prec_vecs) for i in range(n)]
                    if psum != TN:
                        problem(f"p{page:03d} {title}: precinct Normal sum "
                                f"{psum} != printed Total/Normal {TN}")
            for k, v in prec_vecs:
                entries.append((title, office, dist, party, k, cands, v, tv))
            if absentee:
                entries.append((title, office, dist, party, absentee[0],
                                cands, absentee[1], tv))
    return entries


# ---------------------------------------------------------------------------
# Precinct Summary transcripts (Ozark / Ripley): one precinct per page
# ---------------------------------------------------------------------------

def summary_entries(county):
    """-> entries with per-box sum asserts."""
    entries = []
    for page, lines in read_pages(county):
        precinct = None
        pending = None  # (title, cands)
        for kind, parts in lines:
            if kind == "PRECINCT":
                precinct = " ".join(parts)
            elif kind == "TITLE":
                pending = {"title": parts[0], "cands": []}
            elif kind == "CANDS":
                if pending is not None:
                    pending["cands"] = parts
            elif kind == "VOTES":
                if pending is None or precinct is None:
                    warn(f"p{page:03d}: VOTES without TITLE/PRECINCT")
                    continue
                title, cands = pending["title"], pending["cands"]
                office, dist, party = normalize_title(title)
                toks = [t for t in parts if t != ""]
                try:
                    tv = int(toks[0].replace(",", ""))
                    votes = [int(t.replace(",", "")) for t in toks[1:]]
                except ValueError:
                    problem(f"p{page:03d} {title}: non-numeric VOTES {parts!r}")
                    continue
                if cands and len(votes) != len(cands):
                    problem(f"p{page:03d} {precinct} {title}: "
                            f"{len(votes)} votes vs {len(cands)} cands")
                if sum(votes) != tv:
                    problem(f"p{page:03d} {precinct} {title}: sum "
                            f"{sum(votes)} != Total Votes {tv}")
                entries.append((title, office, dist, party, precinct, cands,
                                votes, tv))
                pending = None
    return entries


# ---------------------------------------------------------------------------
# emission + certified gates (shared)
# ---------------------------------------------------------------------------

def finalize(county, entries):
    """entries -> certified rename reconcile -> CSV + crosscheck report.
    Returns (rows_path, pages_rows)."""
    pages_rows = []
    for title, office, dist, party, prec, cands, votes, tv in entries:
        measure = bool(is_ballot_measure(office))
        for c, v in zip(cands, votes):
            pages_rows.append([county, prec, office, str(dist), party,
                               clean_candidate(c, measure), v])
    cert = county_certified(county)
    pages_rows, renames = _reconcile_names(pages_rows, cert, county)
    bad, msgs = crosscheck(pages_rows, cert, county)
    print("\n".join(m for m in msgs if not m.startswith("  [?]")))
    nq = sum(1 for m in msgs if m.startswith("  [?]"))
    if nq:
        print(f"  [?] {nq} rows not in certified file (local contests etc.)")
    path = os.path.join(OUT_DIR,
                        f"{ELECTION}__{county_slug(county)}__precinct.csv")
    write_csv(path, pages_rows)
    n_prec = len(set(r[1] for r in pages_rows))
    n_off = len(set((r[2], r[4]) for r in pages_rows))
    print(f"  wrote {path}: {len(pages_rows)} rows, {n_prec} precincts, "
          f"{n_off} contests, crosscheck mismatches: {bad}")
    return path, pages_rows, bad
