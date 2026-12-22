# OCR batch — per-county status notes (Aug 2026 primary)

Vendor formats seen so far:
- **Dominion "Election Summary Report"** — county totals ONLY, no precinct
  detail → dead end for precinct CSVs.
  Confirmed in: Barry, Bates, Callaway, Carroll, Cedar*, Chariton, Clinton,
  Cole Cumulative, Daviess, Dent (+ text-layer twins Cass, Jefferson, Phelps,
  Ralls, Howard-Total, DeKalb, Holt, Pike, Dunklin, Webster, Johnson,
  Lafayette, Buchanan-Summary, Camden-Summary, Greene-Summary, KC-Full).
  *Cedar says "7 of 9 Precincts Reported" — even if detail existed it
  wouldn't be certified-complete.
- **SOS SOVC "Statement of Votes Cast"** — real per-precinct detail.
  Stoddard parser: `parse_primary_ocr.py::parse_stoddard` (DONE, 252 rows,
  0 mismatches, tests OK).
- **ES&S "Official Election Results"** — Adair parser: `parse_adair` (DONE,
  generic since this session: `parse_adair(county, cdir_name=...)` reuses the
  same block-detection for any ES&S layout county).
- **Dominion "Precinct Summary Report"** — Buchanan parser (DONE; needed
  visually-read precinct-name labels because OCR turned banners into <img>).
- **Hickory compact SOVC**: DONE via `parse_hickory` (320 rows, 8 precincts,
  0 mismatches, 4 test groups OK). OCR artifacts universal in this county
  and likely in other Dominion SOVC counties — see "SOVC OCR row-shift"
  below.
- **Howard Dominion "Precinct Summary Report"** (2 pages/precinct, 8
  blocks): DONE via `parse_howard` (257 rows, 8 precincts, 0 mismatches,
  4 test groups OK). Names read visually from rendered images
  (/tmp/hw1-01.png etc.): Prairie-Burton, Bonne Femme, Moniteau, Franklin,
  Boonslick, Chariton, Richmond, Absentee — OCR kept the banner only on
  even-page "Page 2/2" strips for blocks 5-8. New OCR artifact fixed
  generically in `parse_precinct_summary`: candidate name split across two
  <tr>s (name part 1 + votes row, name-tail row with empty cells) — now
  appended to the previous row instead of emitting a 0-vote duplicate.

## SOVC OCR row-shift (IMPORTANT for other SOVC counties)

In Hickory's OCR, the numeric block is frequently shifted UP one row
relative to the precinct-label column: the 'Jurisdiction Wide' banner cell
carries the first precinct's numbers, each label gets the next precinct's
numbers, and a duplicate Total row follows. Candidate votes within a
shifted number-block stay internally consistent, so crosscheck (which only
validates candidate sums) CANNOT catch this — precinct attribution would
be silently scrambled. Detected in `parse_hickory` when the 'Jurisdiction
Wide' row carries numbers; re-paired positionally (number row i belongs to
label row i+1). Two related artifacts also handled:
- doubled label: 'Jurisdiction Wide' + precinct name split across two
  label cells (numbers already aligned);
- merged final labels: '<precinct> ABSENTEE' in one cell (expand, absentee
  numbers arrive on the following OCR row).

Also: Reg. Voters differs per contest — district/ward-restricted contests
(State House 126/128) report smaller reg values than county-wide pages, so
reg values can NOT be compared across contests; only same-coverage contests
share reg values. Verified page maps and per-precinct votes for Hickory
against rendered images (/tmp/hickory_p18r.png, hk_p8r.png, hk_p9r.png,
hk_p29r.png, hickory_p24-24.png).

## Chariton (SOVC, 21 pages) — DONE
288→312 rows, 13 precincts (12 + ABSENTEE as its own precinct, matching the
printed tables), parse via `parse_henry(..., "Chariton_MO_Official_Results_
08_04_26", use_transcripts=False)`. Verified: crosscheck 0 (18 certified
candidates + 6 local rows), all 4 external test groups OK, and my own
rendered-image reads of p2 (US House 6 REP, all 65 cells incl. the tricky
Liberty Bills 5/16/22/0/3 and Central Poll 0/0/7/0/0 rows) and p8 (US House
6 DEM) match the CSV exactly. New OCR artifacts fixed generically:
- **Over/Under votes leak**: trailing bare Over/Under value cells inflated
  the digit list so `digits[-n:]` shifted candidate attribution. Fix:
  `_henry_row_votes` reads votes positionally from the exact SOVC row
  layout `[reg, bc, %turnout, creg, tv, v1, p1, …, vn, pn, over, under]`
  (keeping `-` cells as placeholders) and validates against Total Votes;
  falls back to vote/% pairing (`_henry_pairs`), then the digit slice.
- **Generic cells[0] labels**: some tables print 'Jurisdiction Wide' in
  cells[0] and the precinct name in cells[1]; a promoted own-cell label is
  now passed as both block and sublabel so the walk never treats it as a
  county-total row. 'ABSENTEE' in cells[0] keeps its own block label.
- **Row-shift (Hickory-style) in single-value-row tables**: p8's DEM table
  had values moved UP onto the previous label (banner row carried ST
  MARY's votes, county Total landed on the ABSENTEE row); re-paired
  positionally (values of row i belong to the label of row i+1).
- HTML entities in labels (&#x27;) unescaped via `html.unescape`.
- AMENDED after the Benton work: the amendment pages (p18 etc.) print the
  table UNSHIFTED with the top 'Jurisdiction Wide' row a byte-identical
  DUPLICATE of the first precinct row and the true Total row at the
  bottom; the position-only row-shift re-pair originally misfired on
  these (scrambled per-precinct attribution, crosscheck caught it only
  via a −18 diff on Amendment 2). The re-pair is now cancelled when
  rows[1]'s values are byte-identical to rows[0]'s (dup signature). After
  the fix: 416 rows (zero-vote rows now kept), crosscheck 0, 4 test
  groups OK; hand-checked p18's full column set against certified
  (YES sums 66+204+52+82+52+157+121+71+393+47+62+6+84 = 1397 exactly).

## Henry (SOVC, 53 pages) — DONE
OCR damaged too many pages to trust standalone → rendered-image transcription
pipeline: subagents transcribed ALL pages to `2026/henry_transcripts/pNN.txt`
(TITLE/CANDS/rows TSV, TITLE2 marker for two-party pages; agents A-G covered
p3, p19-p36, p37-p43, p44-p51, p13-p18+p52-p53, p1-p12). `parse_henry`
prefers transcripts, falls back to OCR. Verification: (1) separate script
re-walks transcripts and compares per-precinct vote vectors positionally vs
CSV — 274/274 groups, 0 problems; (2) my own image reads of p2 (US House 4
REP) and p10 (Auditor DEM) match CSV exactly; (3) crosscheck vs certified
county totals 0 mismatches (30 certified candidates); (4) all 4 external
test groups OK. 518 rows, 10 precincts (BEAR CREEK/DEEPWATER, BENSON CENTER,
CLINTON WARD 1, FAIRVIEW, LEESVILLE, OSAGE, SPRINGFIELD/TEBO, URICH,
WINDSOR, ABSENTEE). 12 office groups: State Auditor (3 parties), U.S. House
4 (REP/DEM/LIB), State Senate 28, State House 126, various county offices
(REP/DEM), township committee contests (mostly single-precinct pages 19-51),
amendments 1/2/4/5 (no Amendment 3 on this ballot, statewide). OCR artifacts
documented: banner-shift (numbers move onto the precinct's banner row, Normal
row keeps zeros — parse_henry keeps the row with the larger vote sum),
candidate names split across two <tr> rows, merged cells "24 100.00%",
collapsed pages (hallucinated header junk); p11 is a turnout-only page with
no contest.

## Benton (SOVC, 28 pages) — DONE
Via `parse_henry(..., "Benton_MO_Official_Results_08_04_26",
use_transcripts=False)`. 395→350 rows, 8 precincts + ABSENTEE (matches the
report's "Number of Precincts 8"). Verified: crosscheck 0 (32 certified
candidates), all 4 external test groups OK, and my own rendered-image reads
of p7 (printed 4/25 — State House 57 REP: all cells incl. TOM's genuine
zero votes; precinct really is named TOM, not truncated) and p19 (printed
16/25 — compact prefix-2 US House DEM page: WHITE 13/4/7/1/8/6/6,
TOM 27/18/14/3/20/14/12, ABSENTEE 51/8/15/3/42/34/25) match the CSV
exactly. New OCR/parsing artifacts fixed generically:
- **Prefix-2 compact tables**: some pages print
  [Reg. Voters, Total Votes, v1, p1, …] (no turnout trio); prefix is now
  measured per contest from the header and validated against the first
  digit-bearing row (`_henry_row_votes` prefix arg, 4-tuple contests).
- **Truncated last candidate pair**: p19's 7-candidate table lost the
  final (Randy Miller) pair to OCR truncation — recovered as
  Total Votes minus the others (exact for single truncation).
- **Banner title fragments in candidate headers**: p20 printed 'STATE
  SENATOR DISTRICT' (colspan residue, from the banner row) as a candidate
  header cell, inflating n and emitting a zero-vote phantom candidate.
  Banner-row cells are now candidates ONLY when the header row confirms
  them; unconfirmed banner cells feed the title instead.
- **'0 -' merged cell** (vote + dash-%, e.g. TOM's zero row) was dropped
  from the value cells, deflating the row into the Ballots-Cast/turnout-%
  pairs fallback (wrong 576): the value-cell regex now keeps '0 -' and
  `_henry_row_votes` parses it as votes + dash percent.
- **'Absentee' subrow promotion**: value rows labeled 'Absentee' right
  after their block's 'Normal' row (Benton prints Normal/Absentee subrows
  under every banner, and under ABSENTEE too) were promoted into a
  phantom 'Absentee' precinct — now kept as subrows of the open block.
- Literal "\n" escapes in OCR cell text (e.g. "STATE AUDITOR\\n(REPUBLICAN
  PARTY)") are unescaped in `_henry_clean_label`.
- Garbled titles handled per page via `_BENTON_FALLBACK_TITLES`
  (fb replaces the title, keeping real candidates unless it's an
  amendment → force YES/NO). NOTE: shared-code changes re-verified Henry
  (518 rows, 0 mismatch, 274/274 transcript groups) and Chariton — see
  next section for the Chariton re-pair regression this surfaced.

- Iron, Lawrence, Lewis, Marion, McDonald OCR'd (all since parsed — see
  their sections); Montgomery and Morgan converted (batch 2, parse pending);
  Newton (80 pages) converting.

# Newton (Dominion "Precinct Summary", 80 pages) — DONE
`parse_mcdonald(county, cdir_name=..., page_titles=...)`. Two contests per
PDF page pair; every votes table's spillover slice (bottom of the internal
report page) appears as a separate PDF page whose ONLY real text is the
page footer ('Page: N of 60|80' — OCR emits it as a ## heading), which
`_MCD_JUNK_TITLE` now rejects; truly garbled footer titles
('l'ayus a la po', 'rage, 3 or 00', 't uye, o o', 'raye, 12 01 00',
'rage, le 01 00') are cleared via the `page_titles` override ("" forces
continuation). Fixes vs the McDonald first pass, all now generic in
`parse_mcdonald`:
- `_MCD_AGG` gained a generic '<name> county (- total)' alternative —
  Newton's 'Newton County - Total' aggregate rows previously loaded as a
  fake precinct, doubling every candidate sum.
- Write-in continuation tables (header cell exactly 'Write-in', rows
  Diamond 6 / Absentee 3 etc.) are now captured as candidate 'Write-Ins'
  and emitted with party WI (Stone/Cape convention) — 4 committee
  contests (Committeeman Diamond 6+3, Committeeman Staples #21 5+1,
  Crowder Committeeman 4, Crowder Committeewoman 1).
- `_MCD_FIXES` per-cache-dir label repairs: precincts 'Newtonla'→Newtonia
  (p065), 'Homet'→Hornet (p073); candidate 'tami (renfro) ovens'→
  'Tami (Renfro) Owens' (p047).
- p055 OCR lost its printed title entirely — page-title override 'Auditor
  (REP)' holds Matt Major's 27 contest rows (Newton County's Auditor
  office, local, not certified). Unopposed county offices get their own
  page printing only the winning candidate at 100.00% (Collector Jessica
  Crawford, County Clerk Tami (Renfro) Owens, ACJ Skouby, Recorder Jenny
  Cullers Childers, Pros Attorney William Lynch).
Cheryle Perkins IS (REP) — a three-way State House 160 Republican primary
(Wright 1257 / Russell 2053 / Perkins 3293); her table is on a title-less
continuation page and correctly merges into the SH160 REP contest.
Verified: crosscheck 0 (27 certified candidates), reverse-check all 27
certified keys present, all 4 external test groups OK, and image
verification of ALL 80 pages by 5 subagents (zero vote-value errors; all
zero-value Unresolved Write-In continuation pages are dropped by design).
29→27 precincts after the label repairs (23 precincts + Absentee/Central
Poll/Provisional/Federal).

## Known summary-only (no precinct CSV possible)
All Dominion Election Summary counties listed above + Laclede (garbled
text-layer, but the 3 per-precinct files cover only 3 of 15 precincts →
partial coverage, crosscheck would fail) + Knox (2 single-precinct +
absentee summaries of a larger precinct set → partial, skip) + Iron (OCR
batch 2 confirmed: Dominion Election Summary, county totals per contest
only, 4 pages; Montgomery OCR'd batch 2, 8 pages: county-total blocks in
the McDonald-style layout (## headings + Times Cast tables) WITHOUT
per-precinct pages; Morgan OCR'd batch 2, 4 pages "Election Summary
Report": county totals per contest only; Lewis OCR'd, 4 pages "Election
Summary Report" for its 8 precincts: county totals per contest only).

## Cole (Scytek, 33 pages) — DONE
`parse_cole` + `_COLE_IMAGE_FIXES` (dict of values OCR dropped but printed
on the page image, verified visually; applied post-parse keyed by contest).
Crosscheck 0, reverse-check 0, 4 test groups OK, per-precinct verification
against rendered page images. NOTE: for OCR'd counties, crosscheck only
validates candidate SUMS, never precinct attribution — row-shifts preserve
sums, so image verification of every page against `pdftoppm -r 120` renders
(REVERSE pattern of the Cole fix) is REQUIRED for every OCR county. Reverse
check: iterate all certified keys and flag any missing from the CSV — the
forward crosscheck silently skips candidates wholly absent from the CSV.

## Lawrence (ES&S "Official Election Results", 43+3 pages) — DONE
Two files (Precincts 43pp + Summary 3pp), `parse_lawrence` (generic ES&S
group layout, parse_adair's block detection). Three shift families
handled; precinct labels canonicalized against a label-canon list; OCR
typo 'Wice' repaired; unattributable value rows kept as a 'SkippedShifted'
placeholder; duplicate header rows deduped and stray 'Total ' header
residue stripped. Crosscheck 0, reverse-check clean, 4 test groups OK.

## McDonald (Dominion "Precinct Summary", 32 pages) — DONE
`parse_mcdonald`: per contest one page with a `## Title …` markdown heading
(NOT a center div) + a turnout table (Times Cast / Registered Voters
headers — skipped) + a votes table. County/McDonald-county aggregate rows
skipped but Absentee/Central Poll/Provisional/Federal kept as precincts.
Candidate columns can CONTINUE on the next title-less page (USH7 REP
continues on p011, PresComm REP on p020). Vote cells are combined
'59 71.95%' (colspan) or split '59'+'71.95%' pairs. 'Unresolved'+'Write-In'
may be two header cells or one combined 'Unresolved Write-In' cell —
`_MCD_SKIP_HDR` matches all forms (the combined form previously created a
phantom 'Write-Ins' candidate equal to the contest total). Titles carry a
dangling bare party word to strip ('State Auditor (REP) (Vote for 1) REP').
'James Mccool' capitalization matches existing repo convention
(Mccann/Mccollum). 444 rows, 16 precincts, crosscheck 18 checked/0
mismatch, 4 test groups OK, every page image-verified (p12-16, 18-20, 27-28
+ full-page reads). SOURCE GAP: Amendments 4/5 exist only in the p003
county summary (certified 813/2412 and 648/2581) — no precinct pages exist
in the source PDF; forward-check [?] + reverse-check 4 MISSING keys for
Amd 4/5, documented as a source limitation.

## Marion (Dominion "Statement of Votes Cast", 25 pages) — DONE
`parse_marion`. One contest per page (p001-p003 are aggregate-only
summaries). KEY TECHNIQUE: OCR shifts value rows up/down relative to the
wrapped two-line precinct labels (e.g. the 'Jurisdiction Wide' label row
carries 1ST WARD's numbers), so labels are NOT trusted — every value row is
keyed by the precinct's constant Reg. Voters count, unique per precinct
(`_MAR_REG` fingerprint map, built from the p006 image). Duplicate
(reg, votes) rows at wrap points (p009, p020) collapse via the per-precinct
dict. Title overrides in `_MAR_PAGE_TITLE` for OCR-lost banner rows (p006
PresComm REP, p012 Pros Attorney REP, p013 Collector of Revenue REP Donna
Goodin, p018 Collector DEM Teya Stice, p020 USH6 LIB Andy Maidment — that
whole contest would otherwise merge into the previous one or be dropped);
`_MAR_IMAGE_FIXES` for OCR-dropped values (p022 1st Ward NO=142; p025 adds
Miller [126,156] and all-zero Liberty [0,0] — the school proposition covers
only 9 precincts + Absentee; Circuit Clerk District II covers only 8 +
Absentee: genuinely district-restricted, Total Reg 12558). 769 rows,
17 precincts, reverse-check all 32 certified keys present, 4 test groups
OK, all 25 page images verified. SOURCE DISCREPANCY (documented, honest
data kept): the PDF's own printed Total rows EQUAL the extracted sums
(column sums verified by image review), but the SOS certified county file
is +3/+4 on every REP contest and all four amendments while DEM/LIB
contests match exactly (Auditor REP 3595 vs 3597, Amd 1 Yes 4895 vs 4899,
SS18 Sharpe 2444 vs 2447) — crosscheck reports 13 mismatches; the values
printed in the county's official SOVC are kept. Likely the certified
totals include late-canvass ballots absent from this 8/7 10:55 AM print.
## Ste. Genevieve (Dominion SOVC side-by-side, 40 pages) — DONE
`parse_ste_genevieve`. 393 rows, 13 precincts (12 + ABSENTEE), crosscheck 0,
reverse-check 0, 4 test groups OK, ALL 40 page images verified (5
subagents). Format: each page one contest, header turnout columns
(Reg. Voters | Ballots Cast | % Turnout) beside the contest columns;
data-row digits shift UP one OCR row relative to the wrapped two-line
precinct labels here too — the parser pairs number rows to labels
positionally, keyed by the precinct's constant Reg. Voters value.
Page-title overrides for OCR-lost banner rows (p009, p037, p039);
p022 is township-restricted (prints only its 4 precincts); internal page 7
missing from OCR cache (recovered from the image). One cosmetic OCR noise
row 'GORDON HESLOPH' reconciled to 'Gordon Heslop' downstream by
_reconcile_names. Printed Total sections verified for Amd 1 (3296/1072),
Amd 2 (1241), Amd 4 (688/3738), Amd 5 (524/3901). Local rows kept as [?]:
Associate Circuit Judge + committee posts.

## Worth (Official Election Returns, 2 pages) — DONE
`parse_worth`. 277 rows, 8 precincts: ABSENTEE, ALLEN, E FLETCHALL, GREENE,
MIDDLEFORK, SMITH, W FLETCHALL, W UNION (source prints 'E Fletchall'/
'W Fletchall'; OCR inserted an extra 'r' — fixed from 300dpi zooms).
Layout: candidates-as-rows x precinct-columns, 10-cell value rows, junk
trailing rows (Amendment 1-5 banners carrying 'Yes | 92' etc.) rejected.
Title remaps: 'AUDITOR' -> State Auditor, 'CLERK OF CIRCUIT COURT' ->
Circuit Clerk (OE convention), 'STATE REP 2ND DISTRICT' -> State House 2,
'STATE SENATOR 12th'/'US REPRESENTATIVE 6TH DISTRICT' -> State Senate 12 /
U.S. House 6. Amendment votes merged across party blocks into
`amends[(amend_no, prec_idx, cand)]`. 'Wistrand J' printed truncation
reconciled to Gerald (Jerry) Wistrand Jr. via certified rename.
DOCUMENTED SOURCE DISCREPANCIES: 5 printed rows are internally
inconsistent (page Total disagrees with its own precinct cells: Amd1 Yes
10 vs 9, Amd2 No 20 vs 0, Amd4 Yes 10 vs 1, Amd4 No 19 vs 9, Amd5 Yes 10
vs 1 — all LIB, [!] warnings fire); precinct cells are kept. Printed
county totals disagree with certified by ±1 on Amd rows (419/133, 623/146,
149/427, 92/470 printed vs 420/133, 624/145, 149/428, 92/471 certified) —
the 7 crosscheck mismatches are exactly those rows and are accepted.
Both page images verified. 9 [?] local rows (Auditor/Circuit Clerk/commitee
posts), reverse-check 0, tests OK.

## Platte (Dominion SOVC side-by-side matrix, 42 pages) — DONE
`parse_platte`. 1495 rows, 30 precincts (29 named + ABSENTEE), crosscheck
0, reverse-check 0, 4 test groups OK. Format: one contest per page, header
row0 = [Turnout, contest-title(+wrapped junk)], row1 = [Reg. Voters, Ballots
Cast, % Turnout, Reg. Voters, Total Votes, candidate names...]. Precinct
rows start with county reg + county ballots; ABSENTEE prints '-' for
county reg so its number sequence is one shorter (`_pl_row` handles both).
Merged 'v p%' cells keep their leading vote. KEY TECHNIQUE: p008's header
was reflowed by OCR (row0 'Mike Jones | Ryan Gerster', row1 'Sean Pouche |
Ryan Gerster'), so candidate columns are assigned by BIJECTING each
column's county sum onto the certified candidate totals (`_pl_assign`) —
falls back to header order only for local contests. Requires the
by_contest key lookup lowercased to match certified keys.
`_PL_FIX_ROWS` pages (transcribed whole from rendered images, with
per-row sum asserts):
- p033 (printed 32/42, Committeewoman 12-4): OCR collapsed the page into a
  single table and shifted rows; also `len(tables)==1` so the fix check
  must run BEFORE the two-tables requirement.
- p022 (printed 21/42, County Clerk REP): OCR dropped Jera Pruitt's whole
  vote column; 31-row transcription, column sums match the printed Total
  row (Calvillo 4456, Wojtkiewicz 3119, Pruitt 3411). 'Russ "Wojo"
  Wojtkiewicz' from the printed header.
- p024 (printed 23/42, Recorder of Deeds REP): OCR junk in the header row
  ('110', '33.85%') would have emitted candidate '110'; full 31-row
  transcription; row '41 Park Hill North' prints 206 66.03% / 106 33.97% /
  Total 312 (OCR read 208 in the cell; 300dpi zoom confirms the print is
  206 — 206+106=312 is consistent with the printed Total).
- p040 (printed 39/42, KC Question 2 GO Convention Bonds): row labels
  garbled ('1151' as a precinct name); 13-row transcription (Yes 6988 /
  No 4979 = Total 11967 printed). Office 'Question 2 Kansas City'.
Verification: image-verified by direct review (p022, p024, p040, p032,
p033) plus 7 subagents over the remaining 37 pages — all 41 data pages
(PDF 2-43) verified against 200/300dpi renders, zero numeric errors.
The subagent run against pages 8-13 confirmed every SS34-REP precinct
value (e.g. 01 Riverside = 71/268/31; column sums 4166/6557/885 =
printed Total) and its initial flag that Jones/Gerster were swapped
came from a stale pre-fix dump; the final CSV assigns names by
certified-total bijection and matches the printed column order exactly.

## Candidate-name case repair (ALL 2026 counties) — done
`fix_candidate_case.py`. titlecase_name() naive-.title()s every name, so
Mc/Mac surnames were emitted as 'Judy Mcneece', 'Tracy Mccreery',
'Mary Mckenna' etc.; crosscheck compares lowercase so nothing failed —
1012 certified rows quietly wrong. The repair rewrites each candidate
label to the certified file's own (correct) spelling when the lowercase
(contest, dist, party, candidate) key matches, plus a LOCAL_NAME_FIX map
for local-contest candidates (printed mixed-case spellings read from the
county source PDFs: 'Steven E. McIntosh', 'Shad McGuire', 'Mary McKenna',
'Gail McCann Beatty', ...). NOTE: 'Roth Mcelvain' is the certified file's
own spelling and is kept as-is. Reverse-check re-run over all county CSVs:
0 gaps. If titlecase_name is ever improved, this pass remains harmless.

# 2026-11-03 GENERAL ELECTION — parsing campaign (Dec 2026)

Certified crosscheck file: `2026/20261103__mo__general__county.csv` (scraped
from enr.sos.mo.gov via `scrape_county_results.py --date 20261103`). Shared
helpers for the general: `2026/parse_general_common.py` (ELECTION,
county_certified, crosscheck, reverse_check, retention helpers). All CSVs
written to `2026/counties/20261103__mo__general__<county>__precinct.csv` and
gated on the 4 external test groups + image/text spot verification.

## Done — text-layer sources
- **Boone** (ES&S wide CSV `20261103PGN.csv`, dialect with 4 header rows;
  `ZZZ COUNTY TOTALS` footer must be skipped — it doubles column sums);
  3,965 rows/61 precincts; PGN PDF used as spot-check reference.
- **St Louis County** (long-format CSV, same dialect as primary);
  72,005 rows/974 precincts, 93/93 certified checked.
- **Christian** (Dominion Precinct Summary, 54pp text) 841 rows/27 precincts;
  **Ralls** (24pp) 320 rows/8 precincts — shared core
  `parse_general_dominion_ps.py`; both 0 mismatches.
- **Lafayette** (ES&S per-precinct PDFs, 19 files) 950 rows/18 precincts.
  NOTE: printed Total Votes EXCLUDES write-in rows; write-in % uses it anyway.
- **Jackson** (county SOVC text, 244pp) 4,800 rows/117 precinct groups,
  60 certified checked; document has no write-in column — certified write-in
  (named KathleenMae Rogers) rows absent, documented. County `Total` summary
  block must be suppressed (it double-counts as a fake 'Total' precinct).
- **Kansas City** (ES&S Ward Precinct Canvass text, 680pp) 7,777 rows/135
  sections/26 contests; W14-P16,17 printed twice with complementary halves —
  merged by summing, results equal certified; W21 label absent but sums
  reconcile; SS8 0-vote contest absent from report (documented gap).
- **Jefferson** (Dominion SOVC text, 149pp) 2,538 rows/51 precincts +
  Central Poll + by-mail Absentee aggregates; grand-total validation per
  contest: precincts+CP+AB = printed Total for all 39 contests.
- **Cass** (Dominion SOVC pages interleaved with county Summary in the
  'Election Summary' PDF, 30pp text) 1,436 rows/39 sections + Absentee = 40.
- **St Louis City** (Precinct Results, 2745pp = 183 precincts × 15pp) 11,892
  rows; 184th primary precinct (W09-P04A) has no section — votes confirmed
  not lost via certified sums.
- **Greene** (ES&S Summary Precinct Results, 522pp) 4,750 rows/82 sections;
  values are text-layer only (raster renders blank) — verified by full-file
  pdftotext -layout re-extraction, 0/4750 diffs.
- **Knox** — PRIMARY WAS summary-only; general's 6 files (5 precincts +
  Absentee) are COMPLETE: 228 rows/6 precincts, all 24 certified candidates
  match exactly (the ALL header's "7th precinct" is the Absentee count).

## Done — OCR sources
- **Adair** (ES&S block report, 85pp OCR) 546 rows/12 precincts (KV1-KV4 +
  TSU + Rural/Brashear/Novinger + Absentee/Central/Provisional/Federal);
  all 85 pages image-verified. OCR artifacts handled generically in
  `parse_general_adair.py`: 'Precincts Reported' div reads as a heading and
  must be skipped; merged '1,158 56.76%' vote cells; party column collapsed
  to votes (party backfilled from certified); header-carried party tables
  ('Candidate | REP | Total'); merged 'David Goring REP' name/party;
  trailing 'Write-in (undeclared)' dup tables (skip; OCR variant
  'underdared' included); heading-less continuation tables restored via
  page override (Rural p044 + Federal p078 = Hardwick 432/323 + 6/4 —
  3500 certified = 3062+432+6 exactly); 'Unofficial Election Results' KV4
  header accepted; KV3 block spans 6 pages with 3 contests/page.

### OCR counties done (Dec 13)
- **Carroll** (Dominion Precinct Summary, 26pp OCR) 524 rows/13 precincts;
  banner names OCR-lost on 9/13 sections — all 13 read visually; the print
  reads 'EGYPT I/EGYPT II/PRAIRIE' (OCR doubled the II).
- **Holt** (18pp: 3pp county summary + 5 Precinct-Summary sections) 155
  rows/5 sections (Craig, Maitland, Mound City, Oregon, ABSENTEE). Was
  summary-only in the PRIMARY; the general file carries real sections.
- **Platte** (Dominion SOVC, 27pp OCR) 1,612 rows/29 precincts + Absentee,
  29/29 certified checked. Label rows untrustworthy — value rows keyed by
  constant Reg. Voters fingerprints (29 unique regs sum to printed county
  total). _CV_FIXES render transcriptions: p013 Absentee Total (5442+8429+19),
  p019 Houston Lake Use Tax (68/27), p022 Prop F (1460/2503). Prop P/F/I are
  City-of-Parkville questions (place-prefixed); 'Mary Mckenna'->McKenna.
- **Chariton** (Dominion SOVC, 16pp OCR) 468 rows/11 precincts + ABSENTEE,
  23/23 certified checked, all 16 pages image-verified; rows keyed by
  Reg.-Voters fingerprints (+ ABSENTEE by its 190-ballot fingerprint);
  'Rjsty Black'->'Rusty Black'; 'Andrea Vandeloech T' is the print's own wrap.
- **Cole** (Scytek Turnout & Abstract, 24pp OCR) 1,466 rows/29 precincts
  (labels match the primary CSV exactly after casing canonicalization),
  27/27 certified checked + all 11 local-only contests reconciled against
  the county Cumulative printed totals; all 22 data pages image-verified.
  OCR drops WRITE IN cells on multi-candidate pages — recovered as
  Total-Votes-minus-named-sum, each recovery image-confirmed.
- CACHE HYGIENE: two concurrent paddleocr_convert workers raced on the shared
  `2026/ocr_cache/chunk.pdf` path — Chariton got 4 phantom Holt pages
  (p016-p020) and Cole T&A shifted/dup pages; fixed by deleting the phantom
  pages and reconverting single-threaded. Never run two converters at once.

## Vendor summary (dead ends / not parseable)
- Bates, Benton, Callaway (Dominion Election Summary OCR, county totals
  only — every page repeats the same county turnout), Iron (3pp), Cedar
  (5pp garbled text summary): NO precinct data → no CSVs.
- Vernon (2pp canvass) 14 precincts counted but totals only; Jefferson
  Certification (13pp scanned); Cole Cumulative (3pp): totals documents,
  no precinct detail. Cole Turnout+Abstract (24pp) IS per-precinct (Ward N
  Precinct M matrices) — parsed by 2026/parse_general_cole.py.

## Cross-county conventions established this cycle
- Retention (judicial) questions → certified schema: office
  'Missouri Supreme Court' / 'Court of Appeals - <east|west|south>ern
  District' (also 'Circuit Judge'/'Associate Circuit Judge' with
  'NN - Division N' districts in some counties), party 'Yes Votes'
  (SOS also lists) / 'No Votes' (printed by counties, absent from
  SOS ENR — kept, shows as [?]), candidate = certified judge spelling.
- Write-Ins: source aggregate rows kept as candidate 'Write-Ins', party WI;
  SOS ENR splits some aggregates into named write-ins (Kevin VanStory,
  Kimberly Niffen, KathleenMae Rogers) with the aggregate key at 0 — the
  recurring documented mismatch pattern (precinct sums ≠ 0 aggregate) is
  accepted as a source-vs-SOS convention difference; printed values kept.
- The certified county file itself is a first-class deliverable
  (20261103__mo__general__county.csv), written by scrape_county_results.py.

# 2026-12-21 — VISION-transcribed batch: Atchison, Dade, Ozark, Putnam, Ripley — DONE

Five image-only PDFs parsed by rendering pages (pdftoppm -r 200, sips -r 270
for the two rotated SOVC counties), transcribing every page visually into
2026/<county>_transcripts/pNN.txt (TITLE/CANDS/rows TSV; new shared walker
2026/parse_transcript_common.py), then thin county parsers
2026/parse_primary_<county>.py -> finalize() (certified _reconcile_names +
crosscheck) + parse_primary_gates.gates + 4 test groups. All 5 GREEN.

- Atchison (1 page): county matrix, candidate rows x precinct columns
  [TARKIO, ROCK PORT, FAIRFAX, WESTBORO, ABSENTEE]. 160 rows / 5 precincts /
  15 contests; crosscheck 0 (25 certified keys), tests OK. Local offices
  (ACJ Brett Hurst, PresComm Curtis Livengood, County Clerk SUSETTE M.
  TAYLOR, Circuit Clerk Thyra (Davis) Beckman, Recorder Eliza Beasing,
  Treasurer Tasha Zach, Collector Diane Livengood) kept as [?]. The page
  prints 'GERALD (JERRY) WISTRAND FR.' and 'JUDY MCEECE'; renamed to the
  certified spellings (Wistrand Jr./McNeece) via a parser RENAME map.
- Dade (Dominion SOVC, 21 pages, rotated; sips -r 270): 5 precinct banners
  (ARCOLA LIONS CLUB, DADEVILLE COMMUNITY BUILDING, EVERETON COMMUNITY
  BUILDING, LOCKWOOD AMERICAN LEGION, GREENFIELD ELEMENTARY) + ABSENTEE
  block riding the county Total rows. 228 rows / 6 precincts / 21 contests;
  crosscheck 0 (30 keys), tests OK. Printed 'HARTZELL GRAY III' ->
  certified 'Hartzell Gray 3rd' via _reconcile_names. Last page
  (p21) is a district-restricted school question, 'STOCKTON R-I PROPOSITION
  STUDENTS FIRST' (Yes/No), printed only for ARCOLA/DADEVILLE/ABSENTEE —
  kept as [?]. No write-ins printed.
- Ozark (Dominion Precinct Summary, 20 pages = 10 sections x 2 pages, NOT
  rotated): precincts BARREN FORK, BIG CREE, THORNFIELD, BRIDGES, BAYOU,
  DAWT, LICK CREEK, PONTIAC, RICHLAND + ABSENTEE. Every VOTES box sum ==
  Total Votes (~190 boxes); 310 rows / 10 precincts / 19 contests;
  crosscheck 0 (20 keys), tests OK. ABSENTEE section's turnout prints
  '0 / 249 / N/A' (transcript TURNOUT 0 249 N/A). Amendment 3 not on the
  ballot (1/2/4/5 only).
- Putnam (Dominion SOVC, 19 pages, rotated): 8 precincts (UNION NE,
  UNION SW, LINCOLN, LIBERTY, GRANT, ELM, MEDICINE, YORK) + ABSENTEE
  (rides Total/Absentee row — no ABSENTEE block digits). 342 rows /
  9 precincts / 19 contests; crosscheck 0 (31 keys), tests OK. quirks:
  (a) scan page order scrambled — printed 'Page 11/19' is PDF p16 (after
  printed 12-16); NOTE lines in the transcripts record it. (b) titles wrap
  across multiple bare lines ('STATE REPRESENTATIVE'/'DISTRICT 3'/'(
  DEMOCRATIC PARTY)') — read_pages folds bare continuation lines into the
  open TITLE; 'Jurisdiction Wide' bare banner lines skipped. (c) local:
  ACJ Anthony Horvath, PresComm Munden/Pearson/Altiser, Clerk Brooks,
  Circuit Clerk Ream, Recorder 'DOTTSIE WOOD' (office prints RECORDER not
  RECORDER OF DEEDS).
- Ripley (Dominion Precinct Summary, 21 pages = 7 sections x 3 pages, NOT
  rotated): ST. BENEDICT, CORNER CAFE, ELLIOTT'S COMMUNITY CENTER,
  J AND N FARMS, GATEWOOD SCHOOL, PILGRIMS REST CHURCH + ABSENTEE.
  274 rows / 7 precincts / 26 contests; crosscheck 0 (21 keys), tests OK.
  128 sum-verified boxes. CIRCUIT JUDGE CIRCUIT 36 -> certified
  ('Circuit Judge','36'). Local extras [?]: ACJ Devin S Kirby, PresComm
  Jesse Roy, County Clerk Michael A. Williams, Clerk of the Circuit Court
  Ruth Austin, Recorder of Deeds Christi Kirby 750 vs 'DONNIE JOHNSON, JR.' 209
  (St. Benedict), Treasurer Terry L Slayton, Collector of Revenue Marcia Tackett,
  Public Administrator Shalee Padilla, Pros Attorney (DEM) Matt Michel,
  DONIPHAN TWP COMMITTEEMAN (Collins vs Jerry "Shaky" Lynxwiler, printed
  only in St. Benedict + Absentee). District-restricted: RIPLEY COUNTY FPD
  DIRECTORS (Vote For 5: Aldrich/Dasch (BO)/Shepard/Pigg/Griffin) and
  RIPLEY COUNTY FPD ESTABLISH A FIRE PROTECTION DISTRICT (Yes/No, covers
  all precincts incl. all-zero Corner Cafe), plus EAST CARTER CO. R-II
  PROPOSITION KEEPING REDBIRDS STRONG (Corner Cafe + Absentee only).

Method/per-op notes for future batches:
- Concurrent transcription agents MUST use per-county zoom filenames in
  /tmp — shared /tmp/zoom.png collided between the Dade and Putnam agents
  (each noticed the foreign page and re-zoomed with unique names; gate
  sums proved no contaminated digits leaked into either transcript).
- Absentee precincts always emitted as "Absentee" (poll banners kept as
  printed, uppercase).
- Certified-file spellings win for certified keys (_reconcile_names by
  difflib on lowercase candidate keys, threshold ok for Wistrand III -> Jr,
  Gray III -> 3rd, Mceece -> McNeece).

# Gasconade / Douglas / Perry (vision transcription, Dec 21) — DONE
Three counties done WITHOUT any OCR service, by reading rendered page images
(pdftoppm -r 200/300 PNGs read visually by Claude) and hand-transcribing to
`2026/<county>_transcripts/pNN.txt` (TSV: TITLE/CANDS/rows/TOTAL, '#'
comments, a leading 2nd cell on TOTAL = contest Total Votes, optional REG
lines; a transcript file may continue an unterminated block). Parser
`2026/parse_primary_four.py` parses all three, asserts per-contest column
sums against the printed TOTAL, then crosschecks vs the certified county
file. All four external test groups OK for each CSV.

- **Gasconade** — "Results per Precinct" scan (each contest = its own small
  list table with TOTAL row; Total includes ABSENTEE/CENTRAL POLL/
  PROVISIONAL/FEDERAL as own precincts). 742 rows, 21 precincts
  (16 named + Absentee/Central Poll/Provisional/Federal), 24 contests.
  Crosscheck 0 (27 certified candidates), reverse-check clean. Local rows
  kept as [?] (Associate Circuit Judge Ada Brehe-Krueger, Presiding
  Commissioner Mundwiller/Schulte, Clerk of the Circuit Court Jenny
  Schneider, Clerk of the County Commission Danielle I Norsic, Collector
  Glenda Shockley, Prosecuting Attorney Mary E Weston, Recorder of Deeds
  Jessica Diebal, Treasurer Natasha Hesemann) + district-restricted City of
  Bland Question (33/30 + Absentee 1/1) and Osage County R-II School
  District Proposition T (Morrison/Rural Morrison 3/0, Third Creek 0/2).
- **Douglas** — Dominion SOVC landscape, image-only (23 report pages + 3
  summary pages + 1 blank; PDF's 27). One contest/page, 13 precincts +
  ABSENTEE. 414 rows, 23 contests, crosscheck 0 (22 certified), reverse
  check clean. Local rows kept as [?]. The county Summary Report pages
  (p25-27, totals-only) were used to resolve the SOVC's odd column wrap
  for Associate Circuit Judge: summary prints CHRISTOPHER S. HATLEY,
  which is kept.
- **Perry** — Dominion SOVC in portrait with the table rotated 90°; read
  after PIL-rotating the 300dpi renders. 22 report pages, 22 contests.
  414 rows, 13 precincts + Central Poll + Absentee (12 district-restricted
  contests drop ineligible precincts; Amd/Contest pages show district
  Reg.-Voters for FROHNA/LONGTOWN/SILVER LAKE where restricted). Crosscheck
  0 (22 certified incl. Circuit Judge / Scott A. Lipke with district
  '32 Division 1' exactly as certified), reverse-check clean. Local rows
  kept as [?] + district-restricted Perry County School District
  Proposition K.I.D.S. (Total 5300, Yes 3037 / No 2263; excludes
  Altenburg). Precinct label kept as printed: "BIEHLE/HIGHLAND - ST. MARUS
  PARISH CENTER" (print spells MARUS).
- Transcription errors caught by the printed-TOTAL asserts (Perry p01/p02
  Absentee rows initially read as 0; print shows ABSENTEE 358/64 (SA REP)
  and 422/69 (USH8 REP); Perry p03 Sattler column and p22 No column had
  two-cell shifts, both fixed from 300dpi re-reads).

## Montgomery primary — DEAD END (partial coverage)
"Montgomery MO Primary <Location>-Precinct-..." files (Absentee 8p,
Bellflower 7p, Big Spring 7p, Central Polling 8p) are Dominion Election
Summary reports: per-contest blocks with a single Total column, NO
per-precinct tables (matches the earlier OCR'd 8p "Official" file, county
totals only). Coverage check of State Auditor REP: Absentee 277+52=329,
Bellflower 192+47=239, Big Spring 113+17=130, Central Polling 10+5=15 →
sum 713 vs certified 2381/519 (total 2900): 9 of 13 precincts carry ~75%
of the vote and are absent from every source file → no precinct CSV
possible for the 2026 primary.

# 2026-12-21 — additional-primary-batch campaign summary (coordinator record)

Round 3 of the Aug 2026 primary (user added ~50 counties' worth of source files).
All outputs 2026/counties/20260804__mo__primary__<county>__precinct.csv; certified
crosscheck file 2026/20260804__mo__primary__county.csv. Full-repo run of all 4
external test groups passes.

## Parsed this round (18 counties)
- Warren — 832 rows, 26 precincts (26 Jasper-style text PDFs; Summary file used
  only to validate grand totals; Absentee/Central Poll/Provisional/Federal kept;
  LOCAL_NAME_FIX for 'Rodney W. McKinney'). parse_primary_warren.py.
- Franklin — 1589 rows, 36 precincts, single wide XLSX (merged-cell contest
  blocks, party inferred by certified map + arithmetic; ABSENTEE RV=0 as printed).
  parse_primary_franklin.py.
- Pettis — 500 rows, 11 precincts + ALL POLLS (absentee counting group; needed
  for reconciliation). Garbled text layer (rotated candidate headers) → 150/300dpi
  render transcription. parse_primary_pettis.py.
- Webster — 506 rows, 12 precinct columns from 300dpi render of diagonal headers
  (both Webster files byte-identical, parsed once). parse_primary_webster.py.
- Washington — 485 rows, 14 sections (Dominion Precinct Summary, OCR cache;
  ALL 42 data pages image-verified by 4 subagents; undervote/overvote skip,
  merged-cell + split-name + merged-contest fixes; 6 orphan-table office repairs
  via certified-key inference). parse_primary_washington.py.
- Moniteau — 457 rows, 11 precincts; garbled text layer parsed from pdfminer
  line geometry + VOTE_FIX table; ALL 33 pages image-verified. parse_primary_moniteau.py.
- Audrain — 606 rows, 16 precincts (Dominion SOVC rotated 90°, vision transcripts).
  parse_primary_audrain.py. Vandalia spans county lines (two Reg-Voter values, literal).
- Livingston — 480 rows, 13 groups (Dominion ESR per-county-group blocks; 6
  transcription subagents). parse_primary_livingston.py + livingston_transcripts/.
- Butler — 1097 rows, 25 precincts + CUMULATIVE (real 1-ballot adjustment row;
  emitted only where the cumulative equals the certified total: USH8 REP Smith,
  SH152 REP Shawan; amendment +1 tails NOT certified → not emitted).
  parse_primary_butler.py + butler_transcripts/.
- New Madrid — 434 rows, 14 sections (Dominion PS; 'Renee Westmoreland Smith' one
  wrapped candidate, 300dpi x3). parse_primary_new_madrid.py.
- Atchison 160/5, Dade 228/6, Ozark 310/10, Putnam 342/9, Ripley 274/7 —
  vision-transcribed (see that batch's section above; shared walker
  parse_transcript_common.py).
- Gasconade 742/21, Douglas 414/13+ABSENTEE, Perry 414/13+Central Poll+ABSENTEE
  (parse_primary_four.py; see that batch's section).

## Chariton — extended in place (2 patches)
1. New scan "Chariton MO Primary.pdf" (8/11 OFFICIAL, md5 939fe349…) vs the
   already-parsed 8/4 file: all 20 shared contests per-precinct IDENTICAL
   (chariton2_compare.py); only addition = page-21 "Chariton County Amb. Dist.
   Proposition: Ambulance District Property Tax Relief" (Yes 1299 / No 637 /
   over 1; 26 rows appended, image-verified at 300dpi, crosscheck + tests OK).
2. Pre-existing quirk fixed: the CSV's 26 State Auditor REP rows had a blank
   party column; now party=REP + certified spelling 'Gerald (Jerry) Wistrand Jr.'
   (26 rows, tests re-run OK).

## Dead ends documented this round (32 counties)
- County-totals-only (Dominion ESR unless noted): Barry, Bates, Callaway,
  Carroll, Cedar (7-of-9 anyway), Clinton, Daviess, Dent, Iron, Lewis, Morgan,
  Pulaski, Saline, Scotland, Taney, Osage, Pemiscot (its SOVC pages are absent —
  only the turnout table survived), Polk, Randolph (counting groups ED/A only),
  DeKalb, Jefferson, Ralls, Pike (ES&S All-Groups), Phelps (ES&S All-Groups),
  Knox (ALL file is totals-only; Baring/Edina/Absentee cover 3 of 6), Dunklin
  (web print, counting-group progress lines only), Vernon (ES&S canvass),
  Wright (county-website summary), Washington-Election-Summary (the 47p
  Certified file IS the Precinct Summary → parsed, unlike the summary twin).
- Partial coverage (counts short of certified): Bollinger (6 of 7+ groups,
  ~199-284 short; partial CSV deleted, transcripts+parser kept in 2026/),
  Carter (6 of 9 locations, reports self-report "7 of 9 / 77.78%"), Montgomery
  (4 of 13 locations carry ~25% of votes).
- Mislabeled source: "Cooper MO 2026 Primary.csv" is Cooper's Nov 3 2026
  GENERAL (slate + per-precinct sums match 20261103 certified ±3; no Aug 4
  primary races present) — do not parse as primary; candidate source for the
  general campaign.

## CERTIFIED-FILE D5/DISTRICT AUDIT (2026-12-21) — RESOLVED, not an artifact
The two certified files assign DIFFERENT congressional districts to 29 shared
counties (Aug primary vs Nov general). This was flagged as a possible SOS
race-id artifact; the audit concluded it is a REAL mid-cycle map difference:
- The general files are just the primary winners (slates identical per
  election for every district), but each district's county coverage moved.
- The counties' OWN certified reports flipped too: Jefferson SOVC prints
  U.S. House 3 in Nov (primary file/certified ENR said D2 in Aug), Cole
  Scytek exports D3 in Nov (was D5), Lafayette D4 (was D5), Boone ES&S splits
  precincts D3+D4 in Nov (was D3+D5).
- Live ENR (20261103, probed with 2026/probe_house_districts.py) prints
  Pettis as "U.S. Representative - District 4" (Alford 7672/Herrera 3838/
  Holbrook 347) and Jefferson as D3+D8 — matching the certified general file
  and the county SOVCs exactly. The Aug primary is no longer in ENR's live
  dropdown (archived), but 12 counties' certified primary PDFs parsed this
  round (Warren D3, Pettis/Moniteau D5, Washington D2, Butler/New Madrid D8,
  Atchison/Livingston D6, Audrain D3, Gasconade D2, Ozark/Douglas D8) all
  agree with the primary certified file, ruling out a scrape error.
- Conclusion: Aug 4 ran under the pre-2026 map (Pettis/Cooper/Boone-cooridor
  D5, Jefferson/Franklin/Washington D2, Audrain/Lincoln/Pike/Ralls/Monroe D3);
  Nov 3 under the mid-decade map. Both certified files are correct records of
  their own election; no CSV changes needed. Per-election crosschecks remain
  valid because each compares against the matching certified file.

## Operational lessons
- VISION-FIRST pivot: every image-only county was parsed by rendering at 200dpi
  (pdftoppm) + visual transcription per the Henry precedent — no PaddleOCR calls
  were needed this round; the singleton background converter was left running as
  a cache-builder only. Transcription subagents asserted per-block row sums
  against printed totals, which caught every error (e.g. Perry's rotated-table
  column shifts) before any CSV was written.
- NEVER let parallel visual agents share one zoom/scratch image path
  (/tmp/zoom.png cross-contaminated observed pages in batch 1 — all agents
  switched to per-county paths and re-verified; mandate per-county paths).
- Test-runner invocation confirmed (cd /Users/dwillis/code):
  uv run openelections-data-tests/run_tests.py <group> ./openelections-data-mo
  --files 2026/counties/<file.csv>  (--files paths are relative to root_path).
- Duplicates: "Audrain MO 2026 Primary.pdf"="Audrain MO Primary.pdf",
  "Butler MO 2026 Primary.pdf"="Butler MO Primary.pdf",
  "Webster MO Primary.pdf"="Webster MO Final Official Results 08.04.26.pdf"
  (md5 pairs); parse once.
- 2026/inventory_primary_sources.py: per-county source inventory (pages,
  text-layer, OCR-cache status, vendor sniff) — use it at the start of any batch.

# 2026-12-22 — parsers moved to 2026/parsers/
All 56 parser/probe/converter scripts moved from 2026/ into 2026/parsers/
(git mv; data untouched): parse_*.py, probe_*.py, paddleocr_convert*.py,
fix_candidate_case.py, scrape_county_results.py, inventory_primary_sources.py,
patch/compare one-offs, parse_transcript_common.py. Path constants updated for
the extra directory level: scripts at parsers/ read ROOT (repo root) and point
their data paths at <repo>/2026/{counties,ocr_cache,*_transcripts}; sibling
imports resolve via the script dir. Run any script as
`uv run 2026/parsers/<name>.py`. Verified: py_compile all 56; re-parse smoke
runs (Warren, Atchison, Holt, Moniteau) reproduce the shipped CSVs
byte-identically with crosscheck 0. NOTE: the bulk provenance dirs
(2026/*_transcripts/, 2026/ocr_cache/, stlcity_pages_cache.txt) were removed
from the working tree by the user on 2026-12-22 and the deletions committed —
they are rebuildable from the source PDFs (parsers recreate transcripts from
renders, ocr_cache via paddleocr_convert, stlcity cache from the source PDF
on first parse_general_stlcity.py run).
