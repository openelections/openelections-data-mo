#!/usr/bin/env python3
"""Christian County -- Dominion 'Precinct Summary Report' (54 pages, 2/precinct).

Run:  uv run 2026/parsers/parse_general_christian.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_general_dominion_ps import run  # noqa: E402

if __name__ == "__main__":
    bad = run("Christian",
              "Christian MO Precinct Summary Official 11.03.26.pdf",
              "20261103__mo__general__christian__precinct.csv")
    sys.exit(1 if bad else 0)
