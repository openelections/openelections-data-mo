#!/usr/bin/env python
"""Scrape county-level results from the Missouri SOS Election Night Reporting site.

Source page: https://enr.sos.mo.gov/CountyResults.aspx

Why this script exists
----------------------
``scraper.py`` in this repo drives the *old* archive endpoint
(``enrarchives.sos.mo.gov/enrnet/PickaRace.aspx``), which no longer serves
election forms -- it now redirects to the generic SOS site.  The current
election-night reporting app lives at ``enr.sos.mo.gov`` and is what this
script talks to.

The site sits behind a Cloudflare bot challenge that returns HTTP 403 to
ordinary HTTP clients, so requests are made with ``curl_cffi`` using Chrome
TLS/HTTP fingerprinting (``impersonate="chrome"``).

How the page works
------------------
It is an ASP.NET WebForms app with a two-step postback:

1. pick an election from ``cboElectionNames`` and click ``btnElectionType``
   ("Choose Election");
2. pick a county from ``cboCounty`` and click ``btnCountyChange`` ("Submit"),
   which renders the results table ``MainContent_dgrdResults``.

The results table mixes several row shapes, all keyed off a single office at a
time::

    ['Office/ Candidate Name', 'Party', 'Votes', '% of Votes']   # header
    ['State Auditor', '', '', '116 of 116 Precincts Reported']   # office heading
    ['Jane Doe', 'Republican', '1,234', '55.000%']               # candidate
    ['', 'Party Total:', '2,000', '']                            # party subtotal
    ['', 'YES', '3,798', '79.941%']                              # ballot measure
    ['', 'Total Votes:', '4,751', '']                            # office total

Only candidate and ballot-measure rows are emitted; heading and subtotal rows
are dropped.

Usage
-----
    uv run scrape_county_results.py                       # 2026-08-04 primary
    uv run scrape_county_results.py --date 20261103       # a general election
    uv run scrape_county_results.py --limit 3             # quick smoke test

The default output path follows the repo's year-directory layout and the
OpenElections naming convention, e.g. ``2026/20260804__mo__primary__county.csv``.
"""

from __future__ import annotations

import argparse
import csv
import html
import re
import sys
import time
from datetime import datetime
from pathlib import Path

from curl_cffi import requests as cr

BASE_URL = "https://enr.sos.mo.gov/CountyResults.aspx"
ELECTION_SELECT = "ctl00$MainContent$cboElectionNames"
COUNTY_SELECT = "ctl00$MainContent$cboCounty"
CHOOSE_ELECTION_BUTTON = "ctl00$MainContent$btnElectionType"
COUNTY_BUTTON = "ctl00$MainContent$btnCountyChange"
RESULTS_TABLE_ID = "MainContent_dgrdResults"

CSV_HEADER = ["county", "office", "district", "party", "candidate", "votes"]

# SOS office label (lowercased, sans district) -> OpenElections standard name.
OFFICE_MAP = {
    "u.s. president and vice president": "President",
    "president": "President",
    "u.s. senator": "U.S. Senate",
    "u.s. representative": "U.S. House",
    "governor": "Governor",
    "lieutenant governor": "Lieutenant Governor",
    "secretary of state": "Secretary of State",
    "state treasurer": "State Treasurer",
    "attorney general": "Attorney General",
    "state auditor": "State Auditor",
    "state senator": "State Senate",
    "state representative": "State House",
    "circuit judge": "Circuit Judge",
    "associate circuit judge": "Associate Circuit Judge",
}

PARTY_MAP = {
    "republican": "REP",
    "democratic": "DEM",
    "democrat": "DEM",
    "libertarian": "LIB",
    "green": "GRE",
    "constitution": "CST",
    "constitutional": "CST",
    "independent": "IND",
    "nonpartisan": "",
    "non-partisan": "",
    "write-in": "WI",
    "write in": "WI",
    "progressive": "PRO",
    "socialist": "SOC",
    "reform": "REF",
    "natural law": "NLP",
}

DATE_RE = re.compile(r"([A-Z][a-z]+)\s+(\d{1,2}),\s*(\d{4})")


def strip_tags(fragment: str) -> str:
    """Collapse an HTML fragment to a single normalized line of text."""
    text = re.sub(r"<[^>]+>", " ", fragment)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def form_state(page: str) -> dict[str, str]:
    """Return the page's hidden form fields, ready to POST back."""
    state: dict[str, str] = {}
    for match in re.finditer(r"<input\b[^>]*type=\"hidden\"[^>]*>", page, re.I):
        tag = match.group(0)
        name = re.search(r"name=\"([^\"]+)\"", tag)
        value = re.search(r"value=\"([^\"]*)\"", tag)
        if name:
            state[name.group(1)] = html.unescape(value.group(1)) if value else ""
    return state


def select_options(page: str, name: str) -> list[tuple[str, str]]:
    """Return the (value, label) pairs for a <select> identified by ``name``."""
    match = re.search(
        r"<select\b[^>]*name=\"%s\"[^>]*>(.*?)</select>" % re.escape(name),
        page,
        re.S | re.I,
    )
    if not match:
        return []
    return [
        (value, strip_tags(label))
        for value, label in re.findall(
            r"<option[^>]*value=\"([^\"]*)\"[^>]*>(.*?)</option>", match.group(1), re.S | re.I
        )
    ]


def parse_results_table(page: str) -> list[list[str]]:
    """Return the results grid as a list of cell lists (empty if absent)."""
    match = re.search(
        r"<table\b[^>]*id=\"%s\".*?</table>" % RESULTS_TABLE_ID, page, re.S | re.I
    )
    if not match:
        return []
    return [
        [strip_tags(cell) for cell in re.findall(r"<t[hd]\b[^>]*>(.*?)</t[hd]>", row, re.S | re.I)]
        for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", match.group(0), re.S | re.I)
    ]


def normalize_office(label: str) -> tuple[str, str]:
    """Split an SOS office label into (OpenElections office, district)."""
    label = label.strip()

    amendment = re.match(r"constitutional amendment\s+no\.?\s*(\d+)", label, re.I)
    if amendment:
        return f"Constitutional Amendment {amendment.group(1)}", ""

    measure = re.match(r"^(proposition|question)\s+(.+)$", label, re.I)
    if measure:
        return f"{measure.group(1).title()} {measure.group(2)}", ""

    district = re.match(r"^(.*?)\s+-\s+(?:district|circuit)\s+(.+)$", label, re.I)
    if district:
        base = district.group(1).strip()
        return OFFICE_MAP.get(base.lower(), base), district.group(2).strip()

    return OFFICE_MAP.get(label.lower(), label), ""


def normalize_party(label: str) -> str:
    label = label.strip()
    if not label:
        return ""
    return PARTY_MAP.get(label.lower(), label)


def parse_votes(text: str) -> int | None:
    cleaned = text.replace(",", "").replace("%", "").strip()
    if not cleaned:
        return None
    try:
        return int(cleaned)
    except ValueError:
        return None


def parse_county_results(page: str) -> list[tuple[str, str, str, str, int]]:
    """Turn one county's results grid into (office, district, party, candidate, votes)."""
    results: list[tuple[str, str, str, str, int]] = []
    office_label: str | None = None

    for cells in parse_results_table(page):
        if not any(cells):
            continue
        cell = cells + [""] * (4 - len(cells))
        name, party, votes_text, pct = cell[0], cell[1], cell[2], cell[3]

        if name.lower() == "office/ candidate name":  # column header
            continue
        if party in ("Party Total:", "Total Votes:"):  # subtotal rows
            continue
        if name and not party and not votes_text:  # office heading
            office_label = name
            continue

        office, district = normalize_office(office_label or "")

        if not name and party.upper() in ("YES", "NO"):  # ballot measure
            votes = parse_votes(votes_text)
            if votes is not None:
                results.append((office, district, "", party.title(), votes))
            continue

        if name:  # candidate row
            votes = parse_votes(votes_text)
            if votes is not None:
                results.append((office, district, normalize_party(party), name, votes))

    return results


def election_type(label: str) -> str:
    lowered = label.lower()
    if "primary" in lowered:
        return "primary"
    if "general" in lowered:
        return "general"
    return "special"


def find_election(page: str, date: str, explicit_id: str | None) -> tuple[str, str, str]:
    """Return (value, label, election_type) for the requested election."""
    options = select_options(page, ELECTION_SELECT)
    if explicit_id:
        for value, label in options:
            if value == explicit_id:
                return value, label, election_type(label)
        raise SystemExit(f"Election id {explicit_id!r} not found in the dropdown.")

    for value, label in options:
        match = DATE_RE.search(label)
        if not match:
            continue
        parsed = datetime.strptime(f"{match.group(1)} {match.group(2)} {match.group(3)}", "%B %d %Y")
        if parsed.strftime("%Y%m%d") == date:
            return value, label, election_type(label)

    available = "; ".join(f"{v}->{l}" for v, l in options) or "(none)"
    raise SystemExit(f"No election on {date} found. Available: {available}")


class Scraper:
    """A curl_cffi session that walks the CountyResults.aspx postbacks.

    The page chains ``__VIEWSTATE`` between responses, so one session can serve
    many counties: prime it once by choosing the election, then submit each
    county in turn, feeding the previous response's state into the next POST.
    """

    def __init__(self, timeout: int = 60, retries: int = 3) -> None:
        self.timeout = timeout
        self.retries = retries
        self.session = cr.Session(impersonate="chrome")
        self.election_value: str = ""
        self.state: dict[str, str] = {}

    def _get(self, url: str):
        return self.session.get(url, timeout=self.timeout)

    def _post(self, data: dict[str, str]):
        return self.session.post(BASE_URL, data=data, timeout=self.timeout)

    def prime(self, election_value: str) -> None:
        """Open the page and select the election, leaving county submissions ready."""
        self.election_value = election_value
        page = self._get(BASE_URL).text
        state = form_state(page)
        state[ELECTION_SELECT] = election_value
        state[CHOOSE_ELECTION_BUTTON] = "Choose Election"
        response = self._post(state)
        self.state = form_state(response.text)

    def county(self, code: str) -> str:
        """Submit one county and return the response HTML."""
        last_error: Exception | None = None
        for attempt in range(1, self.retries + 1):
            data = dict(self.state)
            data[ELECTION_SELECT] = self.election_value
            data[COUNTY_SELECT] = code
            data[COUNTY_BUTTON] = "Submit"
            try:
                response = self._post(data)
                if response.status_code != 200 or RESULTS_TABLE_ID not in response.text:
                    raise RuntimeError(
                        f"unexpected response (HTTP {response.status_code}, "
                        f"{len(response.text)} bytes)"
                    )
                self.state = form_state(response.text)
                return response.text
            except Exception as error:  # noqa: BLE001 - re-primed below
                last_error = error
                time.sleep(attempt * 2)
                self.prime(self.election_value)
        raise RuntimeError(f"county {code} failed after {self.retries} attempts: {last_error}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--date", default="20260804", help="election date as YYYYMMDD (default: 20260804)")
    parser.add_argument("--election-id", help="explicit SOS election id, overriding --date")
    parser.add_argument("--output", type=Path, help="output CSV path (default: <year>/<date>__mo__<type>__county.csv)")
    parser.add_argument("--delay", type=float, default=1.0, help="seconds to pause between counties (default: 1.0)")
    parser.add_argument("--limit", type=int, help="only scrape the first N counties (for testing)")
    args = parser.parse_args(argv)

    scraper = Scraper()
    landing = scraper._get(BASE_URL).text
    election_value, election_label, etype = find_election(landing, args.date, args.election_id)
    counties = select_options(landing, COUNTY_SELECT)
    if args.limit:
        counties = counties[: args.limit]

    output = args.output or Path(args.date[:4]) / f"{args.date}__mo__{etype}__county.csv"
    output.parent.mkdir(parents=True, exist_ok=True)

    print(f"Election: {election_label} (id={election_value})")
    print(f"Scraping {len(counties)} reporting jurisdictions -> {output}")

    scraper.prime(election_value)

    rows: list[list[str | int]] = []
    for index, (code, county) in enumerate(counties, start=1):
        page = scraper.county(code)
        parsed = parse_county_results(page)
        rows.extend([county, office, district, party, candidate, votes] for office, district, party, candidate, votes in parsed)
        print(f"  [{index:>3}/{len(counties)}] {county:<20} {len(parsed):>4} rows")
        if index < len(counties):
            time.sleep(args.delay)

    with output.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_HEADER)
        writer.writerows(rows)

    print(f"Wrote {len(rows)} rows to {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
