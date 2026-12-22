#!/usr/bin/env python3
"""Parse the Jackson County 2026-11-03 general SOVC (244-page PDF) into a CSV.

Structure (per page): fixed header ("Statement of Votes Cast ... ELECTION DAY
OFFICIAL Page N/244"); contest title (x0~190, top 92-128, may wrap; repeated
on every page of the contest); candidate header block (top 128-172: Reg./Total
+ one column per candidate at x=254/320/386 carrying FIRST name, LAST name and
a '(PARTY)' token across three stacked rows -- YES/NO questions collapse the
candidate block to a single 'YES'/'NO' header row); then precinct label rows
(x0=44) each followed by method rows (Normal / Absentee / Provisional) whose
numbers share the label's visual row.  The 'Jurisdiction Wide' element (x0=36,
first page of a contest) is a bare section marker with no numbers.

Facts verified before relying on them:
  * the report has no write-in column and no printable county-total row;
  * every Absentee method row prints a zero Total (the county counts absentee
    ballots centrally; they never carry precinct attribution here);
  * some header names truncate (LANGKRAEH(R)), so partisan candidate names are
    taken from the certified county file, matched per column by the '(X)'
    party token; judges/amendments/Prop A map into the certified schema
    directly (retention: party 'Yes Votes'/'No Votes', candidate = judge).

Run:  uv run 2026/parsers/parse_general_jackson.py
"""
import difflib
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_general_common import (  # noqa: E402
    SRC_DIR, county_certified, crosscheck, reverse_check, output_path,
    titlecase_name,
)

from natural_pdf import PDF  # noqa: E402

PDF_PATH = os.path.join(SRC_DIR, "Jackson MO SOVC Official 11.03.26.pdf")
_INT_RE = re.compile(r"^\d+$")
_PCT_RE = re.compile(r"^[\d.]+%$")

_TITLE_RES = [
    (re.compile(r"^FOR STATE AUDITOR$"), ("State Auditor", "", "cands")),
    (re.compile(r"^UNITED STATES REPRESENTATIVE (?:/ ?)?DISTRICT (\d+)$"),
     ("U.S. House", "{d}", "cands")),
    (re.compile(r"^STATE SENATOR (?:/ ?)?DISTRICT (\d+)$"),
     ("State Senate", "{d}", "cands")),
    (re.compile(r"^STATE REPRESENTATIVE (?:/ ?)?DISTRICT (\d+)$"),
     ("State House", "{d}", "cands")),
    (re.compile(r"^MISSOURI SUPREME COURT JUDGE - (.*)$"),
     ("Missouri Supreme Court", "", "retention")),
    (re.compile(r"^MISSOURI COURT OF APPEALS JUDGE,\s*(?:/ ?)?WESTERN DISTRICT - (.*)$",
                re.S),
     ("Court of Appeals - Western District", "", "retention")),
    (re.compile(r"^16TH JUDICIAL CIRCUIT (ASSOCIATE )?JUDGE DIVISION NO\. (\d+) - (.*)$",
                re.S),
     ("judge-retention", None, "judge")),
    (re.compile(r"^CONSTITUTIONAL AMENDMENT NO\. (\d+)$"),
     (None, None, "measure")),
    (re.compile(r"^PROPOSITION ([A-Z0-9]+)$"), (None, None, "measure")),
]

_METHOD_RE = re.compile(r"^(Normal|Absentee|Provisional)$")


def _row_clusters(page, tol=2.0):
    """[(top, [(x0, text)])] grouping elements on the same visual row."""
    rows, cur, last = [], [], None
    for e in sorted(page.find_all("text"), key=lambda e: (e.top, e.x0)):
        if last is not None and abs(e.top - last) > tol:
            rows.append((last, cur))
            cur = []
        cur.append((e.x0, (e.text or "").strip()))
        last = e.top
    if cur:
        rows.append((last, cur))
    return [(round(t, 1), c) for t, c in rows if c]


def _page_data(page):
    """(title_lines, candidate-column dict, data rows) for one page."""
    title, cols, data = [], {}, []
    zone = "title"
    header_done = False
    for top, cells in _row_clusters(page):
        texts = [t for _, t in sorted(cells) if t]
        if not texts:
            continue
        joined = " ".join(texts)
        if re.search(r"Statement of Votes Cast|JACKSON COUNTY|Date:|Time:|"
                     r"Page \d+/|GENERAL ELECTION|NOVEMBER 3, 2026|"
                     r"ELECTION DAY|^OFFICIAL\b", joined, re.I):
            continue
        label_cells = [t for x, t in sorted(cells) if x <= 60 and t]
        cand_cells = [(x, t) for x, t in sorted(cells) if x >= 245 and t]
        if zone == "title":
            if top < 129:
                if not label_cells:
                    title.extend(texts)
                continue
            zone = "header"
        if zone == "header" and not header_done:
            if re.search(r"Jurisdiction Wide", joined):
                continue
            if label_cells:
                header_done = True
                zone = "data"
                # fall through: this row is the page's first precinct label
            else:
                for x, t in cand_cells:
                    cols.setdefault(x, []).append((top, t))
                continue
        # data zone
        if not label_cells:
            continue
        label = label_cells[0]
        if _METHOD_RE.match(label):
            nums = [(x, t) for x, t in sorted(cells)
                    if x > 150 and _INT_RE.fullmatch(t)]
            if not nums:
                continue
            reg = int(nums[0][1])
            total = int(nums[1][1]) if len(nums) > 1 else 0
            votes = [int(t) for _, t in nums[2:]]
            data.append({"method": label, "label": None,
                         "reg": reg, "total": total, "votes": votes})
        else:
            data.append({"method": None, "label": joined,
                         "reg": None, "total": None, "votes": []})
    return title, cols, data


def _header_candidates(cols, ncand):
    """Return [(name, party_token)] as printed, in column order."""
    out = []
    for x in sorted(cols)[:ncand]:
        first, last, party = [], [], ""
        for _, t in cols[x]:
            m = re.fullmatch(r"\((\w+)\)", t)
            if m and not party:
                party = m.group(1)
                continue
            # merged last-name + party token ('TODD (REP)')
            m2 = re.search(r"^(.*?)\s*\(([A-Za-z]{3})\)$", t)
            if m2 and not party:
                party = m2.group(2).upper()
                if m2.group(1).strip():
                    last.append(m2.group(1).strip())
                continue
            if t.isupper():
                last.append(t)
            else:
                first.append(t)
        out.append((" ".join(first + last).strip(), party))
    return out


def _name_key(s):
    return re.sub(r"[^a-z]", "", (s or "").lower())


def main():
    OUT = output_path("Jackson")
    pdf = PDF(PDF_PATH)
    cert = county_certified("Jackson")
    # proper-case certified candidates (county_certified returns lowered
    # keys; keep the printed spelling for output)
    import csv as _csv
    partisans = {}       # (office, dist) -> {party: name}
    retention = {}       # (office, dist) -> judge name
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "20261103__mo__general__county.csv")) as f:
        for r in _csv.DictReader(f):
            if r["county"].strip().lower() != "jackson":
                continue
            k = (r["office"].lower(), r["district"].strip())
            if r["party"] in ("Yes Votes", "No Votes"):
                retention.setdefault(k, {})[r["party"]] = r["candidate"]
            elif r["party"]:
                partisans.setdefault(k, {})[r["party"]] = r["candidate"]

    rows, warns = [], []
    sums, key_order, contest_ctx = {}, [], {}
    pending, pending_used = None, True
    n_pages_title = 0
    row_tot_bad = 0
    contests = {}

    for pi in range(len(pdf.pages)):
        title, cols, data = _page_data(pdf.pages[pi])
        joined = " ".join(title)
        matched = None
        for rx, spec in _TITLE_RES:
            m = rx.match(joined)
            if m:
                matched = (rx, spec, m)
                break
        if matched is None:
            if title:
                warns.append(f"  [!] p{pi+1} no title match {joined!r}")
            continue
        n_pages_title += 1
        rx, spec, m = matched
        kind = spec[2]
        dnum = m.group(1) if (spec[1] and "{d}" in spec[1]) else None
        office = spec[0]
        if kind == "cands":
            dist = spec[1].format(d=dnum) if dnum else spec[1]
        elif spec[0] == "judge-retention":
            assoc = bool(m.group(1))
            office = "Associate Circuit Judge" if assoc else "Circuit Judge"
            dist = f"16 - Division {m.group(2)}"
            kind = "retention"
        elif kind in ("retention", "measure"):
            dist = spec[1] or ""
            if spec[0] is None:
                if kind == "measure":
                    jt = joined
                    am = re.search(r"Constitutional Amendment No\. (\d+)", jt,
                                   re.I)
                    pm = re.search(r"Proposition ([A-Z0-9]+)", jt, re.I)
                    office = (f"Constitutional Amendment {am.group(1)}"
                              if am else f"Proposition {pm.group(1)}")

        key = (office.lower(), dist)
        judge = None
        if kind == "cands":
            maxcols = max([len(d["votes"]) for d in data if d["method"]] or [0])
            printed = _header_candidates(cols, maxcols)
            cert_list = partisans.get(key, {})
            cands, used = [], set()
            for i, (name, ptok) in enumerate(printed):
                cn = cert_list.get(ptok)
                if cn:
                    used.add(ptok)
                else:
                    # party token missing / merged: difflib-match the printed
                    # name against the not-yet-used certified candidates
                    best, best_s = None, 0.0
                    for p, nm in cert_list.items():
                        if p in used:
                            continue
                        s = difflib.SequenceMatcher(
                            None, _name_key(name), _name_key(nm)).ratio()
                        if s > best_s:
                            best, best_s = (p, nm), s
                    if best and best_s > 0.5:
                        cn, ptok = best[1], best[0]
                        used.add(ptok)
                    else:
                        warns.append(f"  [!] p{pi+1} {office} {dist}: col {i} "
                                     f"'{name}' ptok '{ptok}' unmatched")
                        cn = cn or titlecase_name(name)
                cands.append((cn, ptok))
            if len(cands) < maxcols:
                warns.append(f"  [!] p{pi+1} {office} {dist}: cols {maxcols} "
                             f"> headers {len(cands)}")
        elif kind == "retention":
            judge = retention.get(key, {}).get("Yes Votes")
            if not judge:
                m2 = m.group(3)
                judge = titlecase_name(" ".join(m2.split())) if m2 else None
            cands = [("Yes", "Yes Votes"), ("No", "No Votes")]
            judge_ok = judge
        else:
            cands = [("Yes", ""), ("No", "")]

        mode = "groups"
        for d in data:
            if d["method"] is None:
                lab = (d["label"] or "").strip()
                if lab.lower().startswith("total"):
                    # county 'Total' block (or its repeated combined row):
                    # summary of everything above -- never emitted as a
                    # precinct; clear pending so the next label stands alone
                    mode = "total"
                    pending, pending_used = None, True
                    continue
                mode = "groups"
                if pending is not None and not pending_used:
                    # two label rows with no method row between: a wrapped
                    # precinct label
                    pending = f"{pending} {lab}"
                else:
                    pending = lab
                pending_used = False
                continue
            if mode == "total":
                continue  # Total-block method rows are summary duplicates
            pending_used = True
            if pending is None:
                warns.append(f"  [!] p{pi+1} method row without precinct")
                continue
            votes = d["votes"]
            if sum(votes) != d["total"]:
                row_tot_bad += 1
                warns.append(f"  [!] p{pi+1} {office} {dist} '{pending}' "
                             f"{d['method']}: votes {votes} != total "
                             f"{d['total']}")
            # accumulate per (group, contest): Normal/Absentee/Provisional
            # rows merge into one per-precinct set (the duplicate_entries
            # test keys on county/precinct/office/district/party/candidate)
            k = (pending, office, dist, kind)
            if k not in sums:
                sums[k] = []
                key_order.append(k)
                contest_ctx[k] = (kind, cands, judge)
            acc = sums[k]
            if len(votes) > len(acc):
                acc.extend([0] * (len(votes) - len(acc)))
            for i, v in enumerate(votes):
                acc[i] = acc[i] + int(v)

    # emit accumulated rows
    out_rows = []
    for k in key_order:
        pending, office, dist, kind = k
        kind_c, cands, judge = contest_ctx[k]
        acc = sums[k]
        if not any(acc):
            continue  # a group with zero votes in this contest: no rows
        for i, v in enumerate(acc):
            if kind == "cands":
                cn, ptok = cands[i]
                out_rows.append(["Jackson", pending, office, dist, ptok,
                                 cn, int(v)])
            elif kind == "retention":
                yn = "Yes" if i == 0 else "No"
                out_rows.append(["Jackson", pending, office, dist,
                                 f"{yn} Votes", judge or yn, int(v)])
            else:
                yn = "Yes" if i == 0 else "No"
                out_rows.append(["Jackson", pending, office, dist, "", yn,
                                 int(v)])
            contests.setdefault((office, dist, kind), 0)
            contests[(office, dist, kind)] = contests[(office, dist, kind)] + 1

    print(f"title-pages={n_pages_title} rows={len(out_rows)} "
          f"contests={len(contests)} precinct-groups={len(set(r[1] for r in out_rows))}")
    print(f"row-total-mismatches={row_tot_bad}")
    for w in warns[:25]:
        print(w)
    for (o, d, k), n in sorted(contests.items()):
        print(f"  {o} {d} [{k}] rows={n}")
    from parse_primary_sources import write_csv
    write_csv(OUT, out_rows)
    bad, msgs = crosscheck(out_rows, cert, "Jackson")
    print("\n".join(m for m in msgs if not m.startswith("  [?]")))
    print(f"  [?] {sum(1 for m in msgs if m.startswith('  [?]'))} uncertified rows")
    miss = reverse_check(out_rows, cert, "Jackson")
    for k in miss:
        print(f"  [MISSING from CSV] {k}")
    return bad


if __name__ == "__main__":
    sys.exit(main())
