#!/usr/bin/env python3
"""Ralls County -- Dominion 'Precinct Summary Report' (24 pages, 3/precinct).

Run:  uv run 2026/parsers/parse_general_ralls.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_general_dominion_ps import run  # noqa: E402

if __name__ == "__main__":
    bad = run("Ralls", "Ralls MO Official Results per Precinct 11.03.26.pdf",
              "20261103__mo__general__ralls__precinct.csv")
    sys.exit(1 if bad else 0)
