# Compares the NEW scan "Chariton MO Primary.pdf" (OFFICIAL SOVC 8/11/2026,
# transcripts in chariton2_transcripts/) precinct-by-precinct against the
# existing CSV 2026/counties/20260804__mo__primary__chariton__precinct.csv
# (built from the DIFFERENT file "Chariton MO Official Results 08.04.26.pdf").
# Verdict: identical report / new content / discrepancies.
import csv
import glob
import os
import re

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TITLE_MAP = {
    # NOTE: the EXISTING CSV prints the State Auditor (REP) block with a
    # blank party column (quirk of the original 8/4-file build); candidates
    # Fitzpatrick/Wistrand live under ('State Auditor','','').
    "STATE AUDITOR (REPUBLICAN PARTY)": ("State Auditor", "", ""),
    "STATE AUDITOR (DEMOCRATIC PARTY)": ("State Auditor", "", "DEM"),
    "STATE AUDITOR (LIBERTARIAN PARTY)": ("State Auditor", "", "LIB"),
    "US REPRESENTATIVE DISTRICT 6 (REPUBLICAN PARTY)":
        ("U.S. House", "6", "REP"),
    "US REPRESENTATIVE DISTRICT 6 (DEMOCRATIC PARTY)":
        ("U.S. House", "6", "DEM"),
    "US REPRESENTATIVE DISTRICT 6 (LIBERTARIAN PARTY)":
        ("U.S. House", "6", "LIB"),
    "STATE SENATOR DISTRICT 12 (REPUBLICAN PARTY)":
        ("State Senate", "12", "REP"),
    "STATE SENATOR DISTRICT 12 (DEMOCRATIC PARTY)":
        ("State Senate", "12", "DEM"),
    "STATE REPRESENTATIVE DISTRICT 48 (REPUBLICAN PARTY)":
        ("State House", "48", "REP"),
    "STATE REPRESENTATIVE DISTRICT 48 (DEMOCRATIC PARTY)":
        ("State House", "48", "DEM"),
    "PRESIDING COMMISSIONER (REPUBLICAN PARTY)":
        ("Presiding Commissioner", "", "REP"),
    "COUNTY CLERK (REPUBLICAN PARTY)": ("County Clerk", "", "REP"),
    "COUNTY CLERK (DEMOCRATIC PARTY)": ("County Clerk", "", "DEM"),
    "ASSOCIATE CIRCUIT JUDGE (DEMOCRATIC PARTY)":
        ("Associate Circuit Judge", "", "DEM"),
    "CIRCUIT CLERK/RECORDER OF DEEDS (DEMOCRATIC PARTY)":
        ("Circuit Clerk/Recorder of Deeds", "", "DEM"),
    "PROSECUTING ATTORNEY (DEMOCRATIC PARTY)":
        ("Prosecuting Attorney", "", "DEM"),
    "CONSTITUTIONAL AMENDMENT NO. 1": ("Constitutional Amendment 1", "", ""),
    "CONSTITUTIONAL AMENDMENT NO. 2": ("Constitutional Amendment 2", "", ""),
    "CONSTITUTIONAL AMENDMENT NO. 4": ("Constitutional Amendment 4", "", ""),
    "CONSTITUTIONAL AMENDMENT NO. 5": ("Constitutional Amendment 5", "", ""),
}

CAND_MAP = {   # printed (upper) -> CSV candidate spelling
    "SCOTT FITZPATRICK": "Scott Fitzpatrick",
    "GERALD (JERRY) WISTRAND": "Gerald (Jerry) Wistrand",
    "QUENTIN WILSON": "Quentin Wilson",
    "GREGORY UPCHURCH": "Gregory Upchurch",
    "DUSTIN COFFELL": "Dustin Coffell",
    "JIM INGRAM": "Jim Ingram",
    "CHRIS STIGALL": "Chris Stigall",
    "NATHAN HALL WILLETT": "Nathan Hall Willett",
    "CODY J. OSHEL": "Cody J. Oshel",
    "NATHANAEL SCHULTZ": "Nathanael Schultz",
    "JOSH SMEAD": "Josh Smead",
    "SCOT PONDELICK": "Scot Pondelick",
    "MATT LEVINE": "Matt Levine",
    "ANDY MAIDMENT": "Andy Maidment",
    "RUSTY BLACK": "Rusty Black",
    "JUDY MCNEECE": "Judy McNeece",
    "TIM TAYLOR": "Tim Taylor",
    "HOPE TINKER": "Hope Tinker",
    "EVAN M. EMMERICH": "Evan M. Emmerich",
    "KASSIE LEWIS": "Kassie Lewis",
    "SHEILA MCGREW": "Sheila McGrew",
    "ANDREA VANDELOECHT": "Andrea Vandeloech T",
    "ANDREA VANDELOECH": "Andrea Vandeloech T",
    "ERIC STALLO": "Eric Stallo",
    "CLIFF THORNBURG": "Cliff Thornburg",
    "YES": "Yes",
    "NO": "No",
}

# precinct spelling: transcripts vs CSV (p12 prints ST MARYS w/o apostrophe)
PREC_FIX = {"ST MARYS": "ST MARY'S", "ST MARYS'": "ST MARY'S",
            "SUMMER LEGION": "SUMMER LEGION"}


def prec_norm(p):
    p = p.strip().upper().rstrip(".")
    return PREC_FIX.get(p, p)


def load_csv():
    path = os.path.join(REPO, "2026/counties/20260804__mo__primary__"
                              "chariton__precinct.csv")
    blocks = {}
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            k = (r["office"], r["district"], r["party"])
            blocks.setdefault(k, {}).setdefault(
                r["precinct"].upper(), {})[r["candidate"]] = int(r["votes"])
    return blocks


def load_transcripts():
    out = {}
    for path in sorted(glob.glob(os.path.join(
            REPO, "2026/chariton2_transcripts/chariton2_p*.txt"))):
        page = int(re.search(r"chariton2_p(\d+)\.txt", path).group(1))
        title = None
        cands = []
        for line in open(path, encoding="utf-8"):
            line = line.rstrip("\n")
            if not line:
                continue
            p = line.split("\t")
            tag = p[0].upper()
            if tag == "TITLE":
                title = p[1] if len(p) > 1 else ""
                cands = []
                out.setdefault((page, title), {"cands": [], "rows": {},
                                               "total": None})
            elif tag == "CANDS":
                cands = p[1:]
                out[(page, title)]["cands"] = cands
            elif tag == "TOTAL":
                out[(page, title)]["total"] = p[1:]
            elif tag == "TOTALVOTES":
                out[(page, title)]["title_total_votes"] = p[1] if len(p) > 1 \
                    else ""
            elif tag in ("HEADER", "NOTE"):
                continue
            else:
                prec = p[0].strip().upper()
                vec = [int(x) if x.strip().isdigit() else None for x in p[1:]]
                out[(page, title)]["rows"][prec] = vec
    return out


def main():
    csv_blocks = load_csv()
    tr = load_transcripts()
    diffs = []
    new = []
    matched_pages = 0
    by_title = {t: (pg, d) for (pg, t), d in tr.items()}
    for title, key in TITLE_MAP.items():
        entries = [(pg, d) for (pg, t), d in tr.items() if t == title]
        if not entries:
            diffs.append(f"[X] transcript missing: {title}")
            continue
        matched_pages += len(entries)
        pg, d = entries[0]
        csvb = csv_blocks.get(key, {})
        # candidate alignment
        t2c = {}
        unmapped = []
        for tc in d["cands"]:
            cu = re.sub(r"\s+", " ", tc.strip().upper())
            if cu in CAND_MAP:
                t2c[tc] = CAND_MAP[cu]
            elif cu.rstrip(".") in CAND_MAP:
                t2c[tc] = CAND_MAP[cu.rstrip(".")]
            else:
                unmapped.append(tc)
        # per-precinct/per-candidate comparison
        for prec, vec in d["rows"].items():
            if prec.upper() == "TOTAL":
                continue
            cp = prec_norm(prec)
            csvrow = csvb.get(cp)
            if csvrow is None:
                diffs.append(f"[X] {title}: precinct {prec} not in CSV")
                continue
            for tc, cc in t2c.items():
                i = d["cands"].index(tc)
                v = vec[i] if i < len(vec) else None
                cv = csvrow.get(cc)
                if v is not None and cv is not None and v != cv:
                    diffs.append(f"[X] {title} {cp} {cc}: new={v} csv={cv}")
            # extra candidates in the CSV for this precinct not printed in
            # the new scan
            for cc in csvrow:
                if cc not in t2c.values():
                    diffs.append(f"[?] {title} {cp}: CSV candidate {cc} "
                                 f"not printed in new scan")
        # precincts in CSV not in the new scan
        for cp in csvb:
            cu = {prec_norm(x) for x in d["rows"]}
            if cu and cp not in cu:
                diffs.append(f"[X] {title}: CSV precinct {cp} not in new scan")
        if unmapped:
            diffs.append(f"[?] {title}: unmapped candidates {unmapped}")
        if d.get("total"):
            # TOTAL row vs sums
            for i, tc in enumerate(d["cands"]):
                s = sum(vec[0] for p, vec in d["rows"].items()
                        if vec and len(vec) > i)
                pass
            # simpler: print vs candidates sums checked below
    # new contests in the new scan
    for (pg, t), d in tr.items():
        if t not in TITLE_MAP:
            new.append((pg, t, d))

    print(f"transcript blocks: {len(tr)}, title-matched pages: {matched_pages}")
    if diffs:
        print("DISCREPANCIES:")
        for x in diffs:
            print(" ", x)
    else:
        print("NO per-precinct discrepancies on all mapped contests.")
    if new:
        print("NEW CONTENT in the new scan (not in existing CSV):")
        for pg, t, d in new:
            sums = []
            cands = d["cands"]
            for i in range(len(cands)):
                sums.append(sum(vec[i] for vec in d["rows"].values()
                                if len(vec) > i and vec[i] is not None))
            print(f"  p{pg:02d} {t} cands={cands} county sums={sums} "
                  f"total={d.get('total')} title_total_votes="
                  f"{d.get('title_total_votes')}")


if __name__ == "__main__":
    main()
