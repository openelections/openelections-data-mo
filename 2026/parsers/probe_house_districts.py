#!/usr/bin/env python3
"""Probe ENR live: which U.S. House rows does SOS report for selected counties?

Used in the 2026-12-21 district-label audit (see notes_ocr_counties.md): the
2026-08-04 primary and 2026-11-03 general disagree about congressional
district labels for 29 counties; this fetched live county pages from
enr.sos.mo.gov for both elections to decide whether one certified scrape was
mislabeling (conclusion: they were not – the map itself changed mid-cycle;
the primary is no longer in ENR's live dropdown, only the general can be
probed live, the primary side was verified against the counties' own
certified print).

Run:  uv run 2026/parsers/probe_house_districts.py [--date 20261103] [--counties Pettis,Warren]
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from scrape_county_results import (  # noqa: E402
    BASE_URL, Scraper, find_election, parse_results_table, select_options,
    COUNTY_SELECT,
)

DEFAULT_COUNTIES = ["Pettis", "Warren", "Boone", "Camden", "Clay", "St. Louis"]


def print_house_block(page, county):
    office = None
    printed = False
    for cells in parse_results_table(page):
        if not any(cells):
            continue
        name = cells[0]
        if name.lower() == "office/ candidate name":
            continue
        votes = cells[2] if len(cells) > 2 else ""
        party = cells[1] if len(cells) > 1 else ""
        if name and not votes:  # office heading (may carry precinct counts in col 4)
            office = name
            continue
        if office and re.search(r"representative", office, re.I):
            if not printed:
                print(f"  --- {county}")
                printed = True
            print(f"      [{office}] {name:32s} {party:13s} {votes}")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--date", default="20261103", help="election date (default: 20261103)")
    ap.add_argument("--counties", default=",".join(DEFAULT_COUNTIES))
    args = ap.parse_args()

    scraper = Scraper()
    landing = scraper._get(BASE_URL).text
    value, label, _ = find_election(landing, args.date, None)
    wanted = {name: code for code, name in select_options(landing, COUNTY_SELECT)}
    scraper.prime(value)
    print(f"===== {args.date}: {label}")
    for county in args.counties.split(","):
        county = county.strip()
        if county not in wanted:
            print(f"  --- {county}: not in dropdown")
            continue
        print_house_block(scraper.county(wanted[county]), county)


if __name__ == "__main__":
    main()
