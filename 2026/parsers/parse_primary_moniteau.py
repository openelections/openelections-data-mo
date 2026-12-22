#!/usr/bin/env python3
"""Parse Moniteau County's 2026-08-04 primary off the Dominion
"Precinct Summary Report" PDF (33 pages, text layer, character-damaged).

Layout: 11 sections of 3 pages each (ABSENTEE first), two contest columns
per page (left x0 < 306, right >= 306).  Each contest block: title line(s)
(ALL CAPS), "(<X> PARTY)" for partisan contests, "Vote For 1", "Votes",
"Total" [<number>], then candidate rows "NAME votes pct" (votes may sit on
a detached line, pct garbled, votes themselves damaged: "'156", "3'1",
"8/I", "9Z", ...).  Amendments print YES/NO rows; the Mid-Mo Ambulance
District question likewise (both party-less).

The text layer garbles digits, so every contest is validated three ways:
(a) rows must sum to the printed Total Votes, (b) a single garbled/wrong
cell is auto-recovered from the printed total (percent sanity check against
the printed percentage), (c) county sums crosscheck against the certified
SOS file.  Remaining garbles surface as GARBLE/SUM/NOVOTE/TITLE warnings
and are resolved from the rendered page images (pdftoppm -r 120) via
VOTE_FIX / NAME_FIX below; every page image is read and checked (see
notes_ocr_counties.md).
"""
import os
import re
import sys
from collections import defaultdict
from difflib import SequenceMatcher

from pdfminer.high_level import extract_pages
from pdfminer.layout import LTTextLineHorizontal, LTTextContainer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_primary_sources import (  # noqa: E402
    write_csv, titlecase_name, normalize_office,
)

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC_PDF = os.path.join(
    os.path.expanduser("~/code/openelections-sources-mo/2026/primary"),
    "Moniteau MO Primary.pdf")
OUT_CSV = os.path.join(REPO, "2026", "counties",
                       "20260804__mo__primary__moniteau__precinct.csv")
COUNTY = "Moniteau"

PRECT_INTACT = ["ABSENTEE", "CALIFORNIA 1 AND 2", "CALIFORNIA 3",
                "CLARKSBURG", "HARMONY", "HIGH POINT", "JAMESTOWN/LUPUS",
                "LATHAM", "MCGIRK", "TIPTON/FORTUNA", "WALKER WEST"]

# canonical keys -> printed title (fed to normalize_office)
CANON = [
    ("AUD", "STATE AUDITOR"),
    ("UH5", "US REPRESENTATIVE DISTRICT 5"),
    ("SS6", "STATE SENATOR DISTRICT 6"),
    ("SH58", "STATE REPRESENTATIVE DISTRICT 58"),
    ("CJ3", "CIRCUIT JUDGE CIRCUIT 26 DIVISION 3"),
    ("ACJ", "ASSOCIATE CIRCUIT JUDGE"),
    ("PRES", "PRESIDING COMMISSIONER OF THE COUNTY COMMISSION"),
    ("CLERK", "COUNTY CLERK"),
    ("CCC", "CLERK OF THE CIRCUIT COURT & EX OFFICIO RECORDER OF DEEDS"),
    ("TREAS", "COUNTY TREASURER"),
    ("PA", "PROSECUTING ATTORNEY"),
    ("COLL", "COLLECTOR OF REVENUE"),
    ("MOREAU", "MOREAU TOWNSHIP COMMITTEEMAN"),
    ("AMB", "MID-MO AMBULANCE DISTRICT QUESTION"),
]

PARTY_CANON = {"REP": "REPUBLICAN PARTY", "DEM": "DEMOCRATIC PARTY",
               "LIB": "LIBERTARIAN PARTY"}
DIST_PARTIES = {"NONPARTISAN", "REPUBLICAN PARTY", "DEMOCRATIC PARTY",
                "LIBERTARIAN PARTY"}
SUFFIXES = {"JR", "SR", "II", "III", "IV"}

# raw candidate name (upper) -> final casing (local contests)
NAME_FIX = {
    "JAMES BONECUTTER": "James Bonecutter",
    "JOE W LUTZ": "Joe W Lutz",
    "ROBERTA ELLIOTT": "Roberta Elliott",
    "MANDY BURGER": "Mandy Burger",
    "SARAH B. JONES": "Sarah B. Jones",
    "SARAH B.JONES": "Sarah B. Jones",
    "DERIK KINDE": "Derik Kinde",
    "RUSSELL P. HILL": "Russell P. Hill",
    "AARON J MARTIN": "Aaron J Martin",
    "GREG ROBINSON": "Greg Robinson",
    "RYAN FISHER": "Ryan Fisher",
}

# (precinct, key) -> list of fix dicts, applied in order.  Each dict:
#   ROWS [(name, votes), ...] contest-row override; TOTAL int; PARTY str
#   (overrides the parsed party, e.g. repairs leaks); MAXTOT n = apply only
#   when the parsed total is not an int or is <= n (separates same-key
#   REP/LIB contests whose party line failed to parse).
# Every value was read from the rendered page images (pdftoppm -r 120);
# see check_expected.py / notes_ocr_counties.md.
VOTE_FIX = {
    # ABS
    ("ABSENTEE", "CLERK"): [{"HAS": "ELLIOTT", "TOTAL": 166,
        "ROWS": [("Roberta Elliott", 166)]}],
    ("ABSENTEE", "TREAS"): [{"HAS": "SARAH", "TOTAL": 158,
        "ROWS": [("Sarah B. Jones", 158)]}],
    ("ABSENTEE", "AMEND2"): [{"TOTAL": 226, "ROWS": [("Yes", 168),
                                                      ("No", 58)]}],
    ("ABSENTEE", "AUD"): [{"HAS": "COFFELL", "PARTY": "LIB", "TOTAL": 0,
        "ROWS": [("Dustin Coffell", 0)]}],
    ("ABSENTEE", "UH5"): [{"HAS": "LANGK", "PARTY": "LIB", "TOTAL": 0,
        "ROWS": [("Randall (Randy) Langkraehr", 0)]}],
    # CALIFORNIA 1 AND 2
    ("CALIFORNIA 1 AND 2", "SH58"): [
        {"HAS": "HALEY", "PARTY": "REP", "TOTAL": 341,
         "ROWS": [("Willard Haley", 341)]},
        {"HAS": "KORENBERG", "PARTY": "DEM", "TOTAL": 75,
         "ROWS": [("Roger Korenberg", 75)]}],
    ("CALIFORNIA 1 AND 2", "AUD"): [
        {"HAS": "TZPAT", "TOTAL": 383, "ROWS": [("Scott Fitzpatrick", 346),
            ("Gerald (Jerry) Wistrand Jr.", 37)]},
        {"HAS": "LSO", "PARTY": "DEM", "TOTAL": 67, "ROWS": [
            ("Quentin Wilson", 48), ("Gregory Upchurch", 19)]},
        {"HAS": "COFFELL", "PARTY": "LIB", "TOTAL": 1, "ROWS": [
            ("Dustin Coffell", 1)]}],
    ("CALIFORNIA 1 AND 2", "SS6"): [
        {"HAS": "BUCKLES", "TOTAL": 406, "ROWS": [("Jake Vogel", 114),
            ("Derrick Spicer", 87), ("Lisa Thomas", 28),
            ("Amber Buckles", 13), ("Rudy Veit", 85), ("Ike Skelton", 79)]},
        {"HAS": "SALCEDO", "PARTY": "DEM", "TOTAL": 73,
         "ROWS": [("J. Don Salcedo", 73)]}],
    ("CALIFORNIA 1 AND 2", "UH5"): [
        {"HAS": "RATT", "TOTAL": 371},
        {"HAS": "CLEAVER", "PARTY": "DEM", "TOTAL": 73, "ROWS": [
            ("Emanuel Cleaver, II", 73)]},
        {"HAS": "LANGK", "PARTY": "LIB", "TOTAL": 0, "ROWS": [
            ("Randall (Randy) Langkraehr", 0)]}],
    ("CALIFORNIA 1 AND 2", "PRES"): [{"HAS": "BONECUTTER", "TOTAL": 414,
        "ROWS": [("Joe W Lutz", 156), ("James Bonecutter", 258)]}],
    ("CALIFORNIA 1 AND 2", "TREAS"): [{"HAS": "SARAH", "TOTAL": 364,
        "ROWS": [("Sarah B. Jones", 364)]}],
    ("CALIFORNIA 1 AND 2", "AMEND1"): [{"TOTAL": 511, "ROWS": [("Yes", 415),
        ("No", 96)]}],
    ("CALIFORNIA 1 AND 2", "AMEND2"): [{"TOTAL": 495, "ROWS": [("Yes", 381),
        ("No", 114)]}],
    ("CALIFORNIA 1 AND 2", "AMEND5"): [{"TOTAL": 517, "ROWS": [("Yes", 59),
        ("No", 458)]}],
    ("CALIFORNIA 1 AND 2", "AMB"): [{"TOTAL": 511, "ROWS": [("Yes", 333),
        ("No", 178)]}],
    # CALIFORNIA 3
    ("CALIFORNIA 3", "AUD"): [
        {"HAS": "TZPAT", "TOTAL": 367, "ROWS": [("Scott Fitzpatrick", 321),
            ("Gerald (Jerry) Wistrand Jr.", 46)]},
        {"HAS": "COFFELL", "PARTY": "LIB", "TOTAL": 0, "ROWS": [
            ("Dustin Coffell", 0)]}],
    ("CALIFORNIA 3", "SS6"): [
        {"HAS": "BUCKLES", "TOTAL": 399, "ROWS": [("Jake Vogel", 119),
            ("Derrick Spicer", 86), ("Lisa Thomas", 33), ("Amber Buckles", 8),
            ("Rudy Veit", 69), ("Ike Skelton", 84)]},
        {"HAS": "SALCEDO", "PARTY": "DEM", "TOTAL": 59,
         "ROWS": [("J. Don Salcedo", 59)]}],
    ("CALIFORNIA 3", "ACJ"): [{"HAS": "MART", "TOTAL": 362,
        "ROWS": [("Aaron J Martin", 362)]}],
    ("CALIFORNIA 3", "PRES"): [{"HAS": "BONECUTTER", "TOTAL": 402, "ROWS": [
        ("Joe W Lutz", 149), ("James Bonecutter", 253)]}],
    ("CALIFORNIA 3", "UH5"): [{"HAS": "LANGK", "PARTY": "LIB", "TOTAL": 0,
        "ROWS": [("Randall (Randy) Langkraehr", 0)]}],
    ("CALIFORNIA 3", "AMEND4"): [{"TOTAL": 490, "ROWS": [("Yes", 96),
        ("No", 394)]}],
    ("CALIFORNIA 3", "AMEND5"): [{"TOTAL": 492, "ROWS": [("Yes", 74),
        ("No", 418)]}],
    ("CALIFORNIA 3", "AMB"): [{"TOTAL": 484, "ROWS": [("Yes", 318),
        ("No", 166)]}],
    # CLARKSBURG
    ("CLARKSBURG", "CJ3"): [{"HAS": "KOEPPEN", "TOTAL": 84,
        "ROWS": [("Aaron Koeppen", 84)]}],
    ("CLARKSBURG", "SS6"): [
        {"HAS": "BUCKLES", "TOTAL": 108, "ROWS": [("Jake Vogel", 24),
            ("Derrick Spicer", 15), ("Lisa Thomas", 11),
            ("Amber Buckles", 2), ("Rudy Veit", 28), ("Ike Skelton", 28)]},
        {"HAS": "SALCEDO", "PARTY": "DEM", "TOTAL": 7,
         "ROWS": [("J. Don Salcedo", 7)]}],
    ("CLARKSBURG", "UH5"): [
        {"HAS": "RATT", "TOTAL": 98},
        {"HAS": "LANGK", "PARTY": "LIB", "TOTAL": 0, "ROWS": [
            ("Randall (Randy) Langkraehr", 0)]}],
    ("CLARKSBURG", "AUD"): [
        {"HAS": "LSO", "PARTY": "DEM", "TOTAL": 8, "ROWS": [
            ("Quentin Wilson", 5), ("Gregory Upchurch", 3)]},
        {"HAS": "COFFELL", "PARTY": "LIB", "TOTAL": 0, "ROWS": [
            ("Dustin Coffell", 0)]}],
    ("CLARKSBURG", "MOREAU"): [{"HAS": "FISHER", "TOTAL": 97, "ROWS": [
        ("Ryan Fisher", 36), ("Greg Robinson", 61)]}],
    ("CLARKSBURG", "AMEND2"): [{"TOTAL": 120, "ROWS": [("Yes", 78),
        ("No", 42)]}],
    ("CLARKSBURG", "AMEND4"): [{"TOTAL": 126, "ROWS": [("Yes", 24),
        ("No", 102)]}],
    # HARMONY
    ("HARMONY", "SS6"): [
        {"HAS": "BUCKLES", "TOTAL": 217, "ROWS": [("Jake Vogel", 64),
            ("Derrick Spicer", 34), ("Lisa Thomas", 9), ("Amber Buckles", 4),
            ("Rudy Veit", 66), ("Ike Skelton", 40)]},
        {"HAS": "SALCEDO", "PARTY": "DEM", "TOTAL": 16,
         "ROWS": [("J. Don Salcedo", 16)]}],
    ("HARMONY", "AUD"): [{"HAS": "LSO", "PARTY": "DEM", "TOTAL": 17,
        "ROWS": [("Quentin Wilson", 14), ("Gregory Upchurch", 3)]}],
    ("HARMONY", "UH5"): [{"HAS": "LANGK", "PARTY": "LIB", "TOTAL": 0,
        "ROWS": [("Randall (Randy) Langkraehr", 0)]}],
    ("HARMONY", "AMEND1"): [{"TOTAL": 250, "ROWS": [("Yes", 176),
        ("No", 74)]}],
    ("HARMONY", "AMEND4"): [{"TOTAL": 250, "ROWS": [("Yes", 61),
        ("No", 189)]}],
    ("HARMONY", "AMEND5"): [{"TOTAL": 252, "ROWS": [("Yes", 35),
        ("No", 217)]}],
    # HIGH POINT
    ("HIGH POINT", "SS6"): [
        {"HAS": "BUCKLES", "TOTAL": 188, "ROWS": [("Jake Vogel", 57),
            ("Derrick Spicer", 41), ("Lisa Thomas", 14), ("Amber Buckles", 3),
            ("Rudy Veit", 43), ("Ike Skelton", 30)]},
        {"HAS": "SALCEDO", "PARTY": "DEM", "TOTAL": 9,
         "ROWS": [("J. Don Salcedo", 9)]}],
    ("HIGH POINT", "AUD"): [{"HAS": "LSO", "PARTY": "DEM", "TOTAL": 8,
        "ROWS": [("Quentin Wilson", 6), ("Gregory Upchurch", 2)]}],
    ("HIGH POINT", "UH5"): [{"HAS": "CLEAVER", "PARTY": "DEM", "TOTAL": 9,
        "ROWS": [("Emanuel Cleaver, II", 9)]}],
    ("HIGH POINT", "SH58"): [{"HAS": "KORENBERG", "PARTY": "DEM",
        "TOTAL": 9, "ROWS": [("Roger Korenberg", 9)]}],
    ("HIGH POINT", "AMEND1"): [{"TOTAL": 209, "ROWS": [("Yes", 158),
        ("No", 51)]}],
    ("HIGH POINT", "AMEND4"): [{"TOTAL": 208, "ROWS": [("Yes", 56),
        ("No", 152)]}],
    ("HIGH POINT", "AMB"): [{"TOTAL": 199, "ROWS": [("Yes", 122),
        ("No", 77)]}],
    # JAMESTOWN/LUPUS
    ("JAMESTOWN/LUPUS", "AUD"): [
        {"HAS": "TZPAT", "TOTAL": 327, "ROWS": [("Scott Fitzpatrick", 282),
            ("Gerald (Jerry) Wistrand Jr.", 45)]},
        {"HAS": "LSO", "PARTY": "DEM", "TOTAL": 69, "ROWS": [
            ("Quentin Wilson", 48), ("Gregory Upchurch", 21)]},
        {"HAS": "COFFELL", "PARTY": "LIB", "TOTAL": 1, "ROWS": [
            ("Dustin Coffell", 1)]}],
    ("JAMESTOWN/LUPUS", "UH5"): [
        {"HAS": "RATT", "TOTAL": 333, "ROWS": [("Brad Patty", 25),
            ("Brett Hueffmeier", 39), ("Taylor Burks", 96),
            ("Rick Brattin", 142), ("Berton A. Knox", 9),
            ("Micah Beebe", 22)]},
        {"HAS": "CLEAVER", "PARTY": "DEM", "TOTAL": 69, "ROWS": [
            ("Emanuel Cleaver, II", 69)]},
        {"HAS": "LANGK", "PARTY": "LIB", "TOTAL": 1, "ROWS": [
            ("Randall (Randy) Langkraehr", 1)]}],
    ("JAMESTOWN/LUPUS", "SS6"): [
        {"HAS": "BUCKLES", "TOTAL": 368, "ROWS": [("Jake Vogel", 71),
            ("Derrick Spicer", 73), ("Lisa Thomas", 35), ("Amber Buckles", 10),
            ("Rudy Veit", 104), ("Ike Skelton", 75)]},
        {"HAS": "SALCEDO", "PARTY": "DEM", "TOTAL": 67,
         "ROWS": [("J. Don Salcedo", 67)]}],
    ("JAMESTOWN/LUPUS", "AMEND1"): [{"TOTAL": 476, "ROWS": [("Yes", 345),
        ("No", 131)]}],
    ("JAMESTOWN/LUPUS", "AMEND2"): [{"TOTAL": 458, "ROWS": [("Yes", 351),
        ("No", 107)]}],
    ("JAMESTOWN/LUPUS", "AMEND5"): [{"TOTAL": 480, "ROWS": [("Yes", 62),
        ("No", 418)]}],
    # LATHAM
    ("LATHAM", "UH5"): [
        {"HAS": "RATT", "TOTAL": 89, "ROWS": [("Brad Patty", 11),
            ("Brett Hueffmeier", 13), ("Taylor Burks", 30),
            ("Rick Brattin", 27), ("Berton A. Knox", 2), ("Micah Beebe", 6)]},
        {"HAS": "LANGK", "PARTY": "LIB", "TOTAL": 0, "ROWS": [
            ("Randall (Randy) Langkraehr", 0)]}],
    ("LATHAM", "AUD"): [
        {"HAS": "TZPAT", "TOTAL": 87, "ROWS": [("Scott Fitzpatrick", 71),
            ("Gerald (Jerry) Wistrand Jr.", 16)]},
        {"HAS": "LSO", "PARTY": "DEM", "TOTAL": 9, "ROWS": [
            ("Quentin Wilson", 7), ("Gregory Upchurch", 2)]},
        {"HAS": "COFFELL", "PARTY": "LIB", "TOTAL": 0, "ROWS": [
            ("Dustin Coffell", 0)]}],
    ("LATHAM", "SS6"): [{"HAS": "BUCKLES", "TOTAL": 93, "ROWS": [
        ("Jake Vogel", 32), ("Derrick Spicer", 19), ("Lisa Thomas", 6),
        ("Amber Buckles", 4), ("Rudy Veit", 12), ("Ike Skelton", 20)]}],
    ("LATHAM", "TREAS"): [{"HAS": "SARAH", "TOTAL": 83,
        "ROWS": [("Sarah B. Jones", 83)]}],
    ("LATHAM", "AMEND5"): [{"TOTAL": 119, "ROWS": [("Yes", 22), ("No", 97)]}],
    ("LATHAM", "AMB"): [{"TOTAL": 114, "ROWS": [("Yes", 67), ("No", 47)]}],
    # MCGIRK
    ("MCGIRK", "CJ3"): [{"HAS": "KOEPPEN", "TOTAL": 297,
        "ROWS": [("Aaron Koeppen", 297)]}],
    ("MCGIRK", "AUD"): [
        {"HAS": "TZPAT", "TOTAL": 325, "ROWS": [("Scott Fitzpatrick", 279),
            ("Gerald (Jerry) Wistrand Jr.", 46)]},
        {"HAS": "COFFELL", "PARTY": "LIB", "TOTAL": 0, "ROWS": [
            ("Dustin Coffell", 0)]}],
    ("MCGIRK", "COLL"): [{"HAS": "HILL", "TOTAL": 312,
        "ROWS": [("Russell P. Hill", 312)]}],
    ("MCGIRK", "TREAS"): [{"HAS": "SARAH", "TOTAL": 313,
        "ROWS": [("Sarah B. Jones", 313)]}],
    ("MCGIRK", "UH5"): [{"HAS": "LANGK", "PARTY": "LIB", "TOTAL": 0,
        "ROWS": [("Randall (Randy) Langkraehr", 0)]}],
    ("MCGIRK", "SS6"): [{"HAS": "SALCEDO", "PARTY": "DEM", "TOTAL": 44,
        "ROWS": [("J. Don Salcedo", 44)]}],
    ("MCGIRK", "SH58"): [{"HAS": "KORENBERG", "PARTY": "DEM", "TOTAL": 48,
        "ROWS": [("Roger Korenberg", 48)]}],
    ("MCGIRK", "AMEND1"): [{"TOTAL": 426, "ROWS": [("Yes", 316),
        ("No", 110)]}],
    ("MCGIRK", "AMEND2"): [{"TOTAL": 413, "ROWS": [("Yes", 311),
        ("No", 102)]}],
    ("MCGIRK", "AMEND4"): [{"TOTAL": 437, "ROWS": [("Yes", 96),
        ("No", 341)]}],
    ("MCGIRK", "AMEND5"): [{"TOTAL": 437, "ROWS": [("Yes", 65),
        ("No", 372)]}],
    ("MCGIRK", "AMB"): [{"TOTAL": 427, "ROWS": [("Yes", 287), ("No", 140)]}],
    # TIPTON/FORTUNA
    ("TIPTON/FORTUNA", "SS6"): [
        {"HAS": "BUCKLES", "TOTAL": 458, "ROWS": [("Jake Vogel", 147),
            ("Derrick Spicer", 78), ("Lisa Thomas", 53), ("Amber Buckles", 13),
            ("Rudy Veit", 73), ("Ike Skelton", 94)]},
        {"HAS": "SALCEDO", "PARTY": "DEM", "TOTAL": 76,
         "ROWS": [("J. Don Salcedo", 76)]}],
    ("TIPTON/FORTUNA", "AUD"): [{"HAS": "LSO", "PARTY": "DEM",
        "TOTAL": 79, "ROWS": [("Quentin Wilson", 59), ("Gregory Upchurch", 20)]}],
    ("TIPTON/FORTUNA", "UH5"): [{"HAS": "LANGK", "PARTY": "LIB", "TOTAL": 3,
        "ROWS": [("Randall (Randy) Langkraehr", 3)]}],
    ("TIPTON/FORTUNA", "AMEND1"): [{"TOTAL": 575, "ROWS": [("Yes", 401),
        ("No", 174)]}],
    ("TIPTON/FORTUNA", "AMEND2"): [{"TOTAL": 563, "ROWS": [("Yes", 396),
        ("No", 167)]}],
    ("TIPTON/FORTUNA", "AMEND4"): [{"TOTAL": 581, "ROWS": [("Yes", 135),
        ("No", 446)]}],
    ("TIPTON/FORTUNA", "AMEND5"): [{"TOTAL": 583, "ROWS": [("Yes", 108),
        ("No", 475)]}],
    # WALKER WEST
    ("WALKER WEST", "SS6"): [
        {"HAS": "BUCKLES", "TOTAL": 405, "ROWS": [("Jake Vogel", 123),
            ("Derrick Spicer", 63), ("Lisa Thomas", 26), ("Amber Buckles", 8),
            ("Rudy Veit", 111), ("Ike Skelton", 74)]},
        {"HAS": "SALCEDO", "PARTY": "DEM", "TOTAL": 36, "ROWS": [
            ("J. Don Salcedo", 36)]}],
    ("WALKER WEST", "SH58"): [{"HAS": "KORENBERG", "PARTY": "DEM",
        "TOTAL": 37, "ROWS": [("Roger Korenberg", 37)]}],
    ("WALKER WEST", "TREAS"): [{"HAS": "SARAH", "TOTAL": 347,
        "ROWS": [("Sarah B. Jones", 347)]}],
    ("JAMESTOWN/LUPUS", "SH58"): [{"HAS": "KORENBERG", "PARTY": "DEM",
        "TOTAL": 64, "ROWS": [("Roger Korenberg", 64)]}],
    ("WALKER WEST", "AUD"): [
        {"HAS": "TZPAT", "TOTAL": 363, "ROWS": [("Scott Fitzpatrick", 323),
            ("Gerald (Jerry) Wistrand Jr.", 40)]},
        {"HAS": "LSO", "PARTY": "DEM", "TOTAL": 37, "ROWS": [
            ("Quentin Wilson", 26), ("Gregory Upchurch", 11)]},
        {"HAS": "COFFELL", "PARTY": "LIB", "TOTAL": 0, "ROWS": [
            ("Dustin Coffell", 0)]}],
    ("WALKER WEST", "UH5"): [
        {"HAS": "RATT", "TOTAL": 358},
        {"HAS": "CLEAVER", "PARTY": "DEM", "TOTAL": 37, "ROWS": [
            ("Emanuel Cleaver, II", 37)]},
        {"HAS": "LANGK", "PARTY": "LIB", "TOTAL": 0, "ROWS": [
            ("Randall (Randy) Langkraehr", 0)]}],
    ("WALKER WEST", "AMEND1"): [{"TOTAL": 469, "ROWS": [("Yes", 364),
        ("No", 105)]}],
    ("WALKER WEST", "AMEND2"): [{"TOTAL": 445, "ROWS": [("Yes", 311),
        ("No", 134)]}],
    ("WALKER WEST", "AMEND5"): [{"TOTAL": 479, "ROWS": [("Yes", 76),
        ("No", 403)]}],
    ("WALKER WEST", "AMB"): [{"TOTAL": 467, "ROWS": [("Yes", 272),
        ("No", 195)]}],
}



def alpha(s):
    return re.sub(r"[^A-Za-z]", "", s or "").upper()


def ratio(a, b):
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


# --------------------------------------------------------------------------
# vote-token parsing
# --------------------------------------------------------------------------

def _pct_ish(tok):
    lo = tok.lower()
    return ("%" in tok or "o/o" in lo or "yo" in lo or "vo" in lo
            or re.search(r"/[o0]+$", lo) or re.search(r"/[o0]\W?$", lo))



_DIG_TOKEN = re.compile(r"^[\dIlLoO!'.,?:(\)\[\]{}|~/\\-]+$")


def _digitish(tok):
    if _pct_ish(tok):
        return False
    return bool(_DIG_TOKEN.fullmatch(tok) and
                (re.search(r"\d", tok) or re.search(r"[IlLoO!]", tok)))


def _suffix_tok(tok):
    return re.sub(r"[.,'\"]", "", tok or "").upper() in SUFFIXES


def _clean_digits(tok):
    """-> digit string of a digit-ish token (I/l/L/! -> 1, O/o -> 0),
    else None."""
    t = tok.strip().strip("'\"")
    if not t or _pct_ish(t):
        return None
    if not _DIG_TOKEN.fullmatch(t):
        return None
    if re.search(r"[IlLoO!]", t) and "." in t and \
            len(re.findall(r"\d", t)) >= 2:
        return None  # "3.t6" style mixed garble
    out = []
    for c in t:
        if c.isdigit():
            out.append(c)
        elif c in "IlL!":
            out.append("1")
        elif c in "Oo":
            out.append("0")
    return "".join(out) or None


def _row_votes(line):
    """Candidate row -> (name, status, value, pct)."""
    tokens = line.split()
    pct_idx = next((i for i, t in enumerate(tokens) if _pct_ish(t)), None)
    body = tokens[:pct_idx] if pct_idx is not None else tokens
    runs, cur = [], []
    first_dig = None
    for i, t in enumerate(body):
        if _suffix_tok(t):
            continue  # roman-numeral / suffix name parts are not values
        if _digitish(t):
            if first_dig is None:
                first_dig = i
            cur.append(t)
        else:
            if cur:
                runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    name = " ".join(body[:first_dig] if first_dig is not None else body)
    pct = _pct_val(tokens) if pct_idx is not None else None
    if not runs:
        return (name.strip(), "none", None, pct)
    run = runs[-1]
    val = None
    if len(run) == 1:
        val = _clean_digits(run[0])
    elif len(run) == 2:
        d1, d2 = _clean_digits(run[0]), _clean_digits(run[1])
        if d1 is not None and d2 is not None and len(d1) == 1 and \
                not run[0].strip().strip("'\"").isdigit() and \
                len(d2) <= 3 and not _pct_ish(run[1]):
            val = d1 + d2  # "'t" + "58" -> 158
        else:
            val = d1
    if val is None:
        return (name.strip(), "garble",
                run[0] if len(run) == 1 else " ".join(run), pct)
    return (name.strip(), "ok", int(val), pct)


def _pct_val(tokens):
    """Printed percent value (float) from a pct-ish token, if parseable."""
    for t in tokens:
        if not _pct_ish(t):
            continue
        m = re.match(r"^[^\d]*?(\d{1,3})[.,](\d{1,2})", t)
        if m:
            return float(f"{m.group(1)}.{m.group(2)}")
        return None
    return None


# --------------------------------------------------------------------------
# header detection
# --------------------------------------------------------------------------

def _page_rows():
    """[(page, top, x0, text)] using pdfminer LTTextLineHorizontal, one
    entry per visual line (top = -y0, larger = higher on the page)."""
    out = []
    for pnum, pg in enumerate(extract_pages(SRC_PDF)):
        for obj in pg:
            if not isinstance(obj, LTTextContainer):
                continue
            for line in obj:
                if not isinstance(line, LTTextLineHorizontal):
                    continue
                t = re.sub(r"\s+", " ", line.get_text().strip())
                if t:
                    out.append((pnum, round(-line.y0, 1), line.x0, t))
    return out


_ROWS = _page_rows()


def header_precinct(rows):
    """rows = one page's [(top, x0, text)] sorted by top."""
    top_sorted = sorted(rows)
    anchor = next((i for i, (t, x0, s) in enumerate(top_sorted)
                   if ratio(alpha(s)[:9], "ELECTIONRESULTS"[:9]) >= 0.6
                   and "RE" in alpha(s)[:14]
                   and x0 < 400), None)
    if anchor is None:
        return ""
    at = top_sorted[anchor][0]
    for t, x0, s in top_sorted[anchor + 1:]:
        if x0 > 400 or t < at + 0.5 or t > at + 18:  # banner sits ~9pt below
            continue
        raw = re.sub(r"\s*/\s*", "/", s.upper()).strip()
        if raw in PRECT_INTACT:
            return raw
        best = max(PRECT_INTACT, key=lambda p: ratio(alpha(raw), alpha(p)))
        if ratio(alpha(raw), alpha(best)) >= 0.7:
            return best
        return raw
    return ""


# --------------------------------------------------------------------------
# title / party helpers
# --------------------------------------------------------------------------

_KEY_RE = re.compile(
    r"(DISTRICT|AUDITOR|JUDGE|CLERK|TREASURER|ATTORNEY|COLLECTOR|REVENUE|"
    r"AMENDMENT|COMMITT|TOWNSHIP|AMBULANCE|QUESTION|COMMISSION|"
    r"REPRESENTATIVE|SENATE)", re.I)


def is_title_like(line):
    a = alpha(line)
    if len(a) < 5:
        return False
    if ratio(a[:16], "CONSTITUTIONALAMENDMENT") >= 0.55:
        return True
    if _KEY_RE.search(line):
        return True
    return any(ratio(a, alpha(t)) >= 0.75 for _, t in CANON)


def title_key(line):
    up = re.sub(r"\s+", " ", line).strip().upper()
    a = alpha(up)
    if ratio(a[:16], "CONSTITUTIONALAMENDMENT") >= 0.6:
        m = re.search(r"NO\.?\s*'?\s*(\d|(?<![A-Za-z])[I1l])", up)
        if m:
            g = m.group(1)
            num = int(g) if g.isdigit() else 1
        else:
            digits = [c for c in up if c.isdigit()]
            num = int(digits[-1]) if digits else None
        return f"AMEND{num}" if num else None
    # Mid-Mo Ambulance (garbles survive only fuzzily)
    if ratio(a, "MIDMOAMBULANCEDISTRICTQUESTION") >= 0.6 or \
            "AMBULANCE" in a:
        return "AMB"
    best, bk = 0.0, None
    for key, title in CANON:
        r = ratio(a, alpha(title))
        if r > best:
            best, bk = r, key
    return bk if best >= 0.62 else None


def party_of(line):
    a = alpha(line)
    if len(a) < 6:
        return None
    for key, full in PARTY_CANON.items():
        if (ratio(a, alpha(full)) >= 0.55
                and ("PAR" in a or "PART" in a)) or \
                ratio(a, alpha(full)) >= 0.75:
            return key
    return None


# --------------------------------------------------------------------------
# parsing
# --------------------------------------------------------------------------

class Contest:
    def __init__(self, precinct):
        self.precinct = precinct
        self.key = None
        self.title = ""
        self.party = None
        self.total = "unset"   # int | ('garble', raw) | 'unset' | 'pending'
        self.rows = []         # [name, status, value, pct]


_ROW_PCT = {}  # (precinct, key, party, name-upper) -> pct value


def parse_pdf():
    warns = []
    seen = set()

    def w(msg):
        if msg not in seen:
            seen.add(msg)
            warns.append(msg)

    contests = []

    def close(cont):
        if cont is not None:
            contests.append(cont)

    npages = max(p for p, _t, _x, _s in _ROWS) + 1
    for pi in range(npages):
        page_rows = [(t, x0, s) for p, t, x0, s in _ROWS if p == pi]
        precinct = PRECT_INTACT[pi // 3]
        label = header_precinct(page_rows)
        if alpha(label) != alpha(precinct):
            w(f"[!] page {pi+1}: banner reads {label!r}, expected "
              f"{precinct!r}")
        body = [(t, x0, s) for t, x0, s in page_rows if t < 705]
        cols = ([], [])
        for t, x0, s in sorted(body):
            c = cols[0 if x0 < 290 else 1]
            if c and 0 <= t - c[-1][0] <= 4.0:
                c[-1] = (c[-1][0], c[-1][1] + [(t, x0, s)])
            else:
                c.append((t, [(t, x0, s)]))
        col_lines_all = []
        for c in cols:
            col = []
            for top, cl in c:
                txt = " ".join(s for _t, _x, s in
                               sorted(cl, key=lambda e: e[1]))
                col.append((top, re.sub(r"\s+", " ", txt).strip()))
            col_lines_all.append(col)
        for ci in (0, 1):
            col = col_lines_all[ci]
            cont = None
            dist_mode = False
            for tix, (_top, line0) in enumerate(col):
                line = re.sub(r"\s+", " ", line0).strip()
                aq = alpha(line)
                nums = re.findall(r"\d", line)
                nxt = (re.sub(r"\s+", " ", col[tix + 1][1]).strip()
                       if tix + 1 < len(col) else "")
                if not aq and not nums:
                    continue  # ^ / : / pure junk
                if ratio(aq[:10], "REGISTERED") >= 0.6 or \
                        "WRITE" in aq[:8].replace(" ", ""):
                    continue
                if dist_mode and not is_title_like(line):
                    continue
                if ratio(aq[:16], "PARTYDISTRIBUTION") >= 0.6:
                    dist_mode = True
                    continue
                if ratio(aq[:12], "TOTALBALLOTS") >= 0.75 or \
                        re.match(r"^bal", aq):
                    continue
                if not line.startswith("(") and any(
                        ratio(aq[:len(alpha(d))], alpha(d)) >= 0.6
                        for d in DIST_PARTIES):
                    continue  # unparenthesized distribution-table row
                # drop stray "Vote For <n>" / "Votes" header tokens
                line2 = _strip_header_toks(line)
                nums2 = re.findall(r"\d", line2)
                aq2 = alpha(line2)
                if not aq2:
                    if not nums2 or (line2 != line and
                                     len(line2.split()) <= 2):
                        # raw junk (":" / "^") or Vote-For header residue
                        continue
                is_title = is_title_like(line2)
                # bare numeric-only line
                if nums2 and len(aq2) <= 1 and not is_title:
                    if cont is None:
                        continue
                    digits = "".join(nums2)
                    if not digits:
                        continue
                    val = int(digits)
                    if cont.total in ("unset", "pending"):
                        cont.total = val
                    else:
                        pend = next((r for r in cont.rows if r[1] == "none"),
                                    None)
                        if pend is not None:
                            cont.rows.remove(pend)
                            cont.rows.append([pend[0], "ok", int(val),
                                              pend[3]])
                        else:
                            w(f"[!] late numeric line in {precinct} "
                              f"{cont.key}: {line2!r}")
                    continue
                if is_title:
                    close(cont)
                    cont = Contest(precinct)
                    dist_mode = False
                    k = title_key(line2)
                    if k:
                        cont.key = k
                    else:
                        w(f"[TITLE?] {precinct}: unmatched title line "
                          f"{line2!r}")
                        cont.title = line2
                    continue
                if cont is None:
                    continue
                # Total line (a Total-like token anywhere in the line);
                # BEFORE the wrapped-title branch so amendment "Total N"
                # lines are not eaten as title continuations
                ti = next((i for i, t in enumerate(line2.split())
                           if _total_token(t)), None)
                if ti is not None:
                    toks = line2.split()
                    if cont.total not in ("unset", "pending"):
                        w(f"[!] second Total line in {precinct} "
                          f"{cont.key}: {line2!r}")
                        continue
                    rest = toks[ti + 1:]
                    dparts = [d for d in (
                        _clean_digits(t) if re.search(r"\d", t) else None
                        for t in rest if not _pct_ish(t)) if d]
                    digits = "".join(dparts)
                    junk = re.sub(r"[\d.,']+|\s", "", " ".join(rest))
                    junk = re.sub(r"TOT[A4LN]{2,6}", "", junk)
                    if not rest:
                        # total token trailing: digits printed before it
                        pre = toks[:ti]
                        digits = "".join(re.findall(r"\d", " ".join(pre)))
                        junk = re.sub(r"[\d.,']+|\s", "", " ".join(pre))
                        rest = pre
                    if digits and not junk:
                        cont.total = int(digits)
                    elif digits:
                        w(f"[?] odd Total line {line2!r} in {precinct}")
                        cont.total = int(digits)
                    elif rest:
                        cont.total = ("garble", " ".join(rest))
                    else:
                        cont.total = "pending"
                    continue
                # wrapped title fragment (e.g. 'DEEDS') before party/Total
                if cont.rows == [] and cont.total == "unset" and \
                        cont.party is None and not party_of(line2):
                    k = title_key(line2)
                    if k and cont.key is None:
                        cont.key = k
                    else:
                        cont.title = (cont.title + " " + line2).strip()
                        if cont.key is None:
                            w(f"[TITLE?] {precinct}: unresolved title "
                              f"{cont.title!r}")
                    continue
                p = party_of(line2)
                if p:
                    if cont.party is None:
                        cont.party = p
                    else:
                        w(f"[!] second party line in {precinct} "
                          f"{cont.key}: {line2!r}")
                    continue
                # (Total line handled above, before title-continuation)
                # YES / NO rows
                m = re.match(r"^(Y[ES]*|N[O]*)\b\s*(.*)$", line2, re.I)
                if m and not alpha(m.group(2)) and not re.search(r"\d",
                                                                 m.group(2)):
                    lab = "Yes" if alpha(m.group(1))[:1] == "Y" else "No"
                    cont.rows.append([lab, "none", None, None])
                    continue
                name, status, value, pct = _row_votes(line2)
                if not name:
                    # pure votes line (name sat in a pending row above)
                    if status == "none":
                        continue
                    pend = next((i for i, r in enumerate(cont.rows)
                                 if r[1] == "none"), None)
                    if pend is None:
                        w(f"[!] votes without pending row in {precinct} "
                          f"{cont.key}/{cont.party}: {value!r}")
                        continue
                    cont.rows[pend] = [cont.rows[pend][0], status, value,
                                       pct]
                    continue
                # wrapped title fragment after the Total? guard already
                # handled above; here handle candidate rows
                if cont.rows and _suffix_tok(name) and \
                        cont.rows[-1][1] != "none":
                    cont.rows[-1][0] = cont.rows[-1][0] + " " + name.upper()
                    continue
                _ROW_PCT[(precinct, cont.key, cont.party,
                          name.strip().upper())] = pct
                if status == "none" and cont.rows and \
                        cont.rows[-1][1] in ("ok", "garble"):
                    # alpha-only line after a complete row: either a name
                    # wrap of the previous row (block ends / non-candidate
                    # next line) or an orphan name fragment (OCR split,
                    # next line is another candidate row)
                    if not is_title_like(line2) and not _next_cand(nxt):
                        cont.rows[-1][0] = cont.rows[-1][0] + " " + name
                        continue
                    w(f"[ORPHAN] {precinct} {cont.key}/{cont.party}: "
                      f"name fragment {name!r} (next: {nxt!r})")
                cont.rows.append([name, status, value, pct])
            close(cont)
    return contests, warns


_VOTES_TOK = re.compile(r"^V[O0][BLTSLE]{0,4}$")


def _total_token(t):
    a = alpha(t)
    if len(a) > 12:
        return False
    if ratio(a[:5], "TOTAL") < 0.8:
        return False
    if len(a) <= 8:
        return True
    return ratio(a[:10], "TOTALVOT") >= 0.5


def _strip_header_toks(line):
    toks = line.split()
    keep = []
    for t in toks:
        a = alpha(t)
        if len(t) <= 8 and (ratio(a[:5], "VOTES") >= 0.6 or
                            _VOTES_TOK.match(a) or a == "FOR" or
                            ratio(a[:8], "VOTEFOR1") >= 0.6):
            continue
        keep.append(t)
    if keep and len(keep) < len(toks) and \
            re.fullmatch(r"[1Il'? ]{1,3}", " ".join(keep)):
        return ""  # vote-for residue digit
    return " ".join(keep)


def _next_cand(nxt):
    toks = nxt.split()
    return bool([t for t in toks
                 if _digitish(t) and not _suffix_tok(t)]) \
        and not is_title_like(nxt)


def finalize(contests, warns):
    """Validate every contest, recover garbles, -> per-precinct rows."""
    out = []
    for cont in contests:
        if cont.key is None:
            if cont.rows or cont.title:
                warns.append(f"[TITLE?] {cont.precinct}: block with rows "
                             f"but no title: {cont.rows}")
            continue
        if not cont.rows:
            warns.append(f"[EMPTY] {cont.precinct} {cont.key} "
                         f"{cont.party}: no rows")
            continue
        vals = {}
        pcts = {}
        for n, st, v, pc in cont.rows:
            if not n:
                warns.append(f"[!] {cont.precinct} {cont.key}: row without "
                             f"name {v!r}")
                continue
            val = (v if st == "ok" and isinstance(v, int)
                   else ("garble", str(v)) if st == "garble"
                   else ("garble", str(v)) if st == "ok" else None)
            pcts.setdefault(n, pc)
            if n not in vals:
                vals[n] = val
            elif isinstance(val, int) and not isinstance(vals[n], int):
                vals[n] = val
        names = list(vals)
        total = cont.total
        if isinstance(total, tuple):
            warns.append(f"[GARBLE] {cont.precinct} {cont.key} "
                         f"{cont.party} Total prints {total[1]!r}")
            total = None
        elif total in ("unset", "pending"):
            warns.append(f"[NOTOT] {cont.precinct} {cont.key} "
                         f"{cont.party}: printed total unread")
            total = None
        else:
            total = int(total)
        garbled = [n for n, v in vals.items() if isinstance(v, tuple)]
        for n in garbled:
            warns.append(f"[GARBLE] {cont.precinct} {cont.key} "
                         f"{cont.party} {n!r} prints {vals[n][1]!r}")
        for n, v in vals.items():
            if v is None:
                warns.append(f"[NOVOTE] {cont.precinct} {cont.key} "
                             f"{cont.party} {n!r}: no votes")
        if total is not None and len(names) == 1 and garbled:
            n = garbled[0]
            vals[n] = total
            warns.append(f"[FIXED] {cont.precinct} {cont.key} {cont.party} "
                         f"{n}: {total} (single-candidate from total)")
        if total is not None and len(names) == 2 and len(garbled) == 1:
            n = garbled[0]
            other = next((v for k, v in vals.items() if k != n
                          and isinstance(v, int)), None)
            if other is not None and 0 <= total - other <= total:
                v = total - other
                pv = pcts.get(n)
                if pv is None or abs(v / total * 100 - pv) <= 0.35:
                    vals[n] = v
                    warns.append(f"[FIXED] {cont.precinct} {cont.key} "
                                 f"{cont.party} {n}: {v} (total {total} - "
                                 f"other {other})")
        if total is not None and len(names) == 2 and not garbled and \
                all(isinstance(v, int) for v in vals.values()) and \
                sum(vals.values()) != total:
            warns.append(f"[SUM] {cont.precinct} {cont.key} {cont.party}: "
                         f"{dict(vals)} -> {sum(vals.values())} != "
                         f"printed total {total}")
            fix = None
            for n in names:
                v = total - sum(x for k, x in vals.items() if k != n)
                if 0 <= v <= total:
                    pv = pcts.get(n)
                    if pv is None or abs(v / total * 100 - pv) <= 0.35:
                        fix = (n, v)
            if fix and fix[0] not in vals or fix:
                vals[fix[0]] = fix[1]
                warns.append(f"[FIXED] {cont.precinct} {cont.key} "
                             f"{cont.party} {fix[0]}: {fix[1]} "
                             f"(total {total}, pct check)")
        if total is not None and len(names) > 2 and len(garbled) == 1:
            n = garbled[0]
            others = [v for k, v in vals.items() if k != n
                      and isinstance(v, int)]
            if len(others) == len(names) - 1:
                v = total - sum(others)
                if 0 <= v <= total:
                    vals[n] = v
                    warns.append(f"[FIXED] {cont.precinct} {cont.key} "
                                 f"{cont.party} {n}: {v} (from total of "
                                 f"{len(names)} rows)")
        if total is not None and all(isinstance(v, int)
                                     for v in vals.values()):
            if sum(vals.values()) != total:
                warns.append(f"[SUM] {cont.precinct} {cont.key} "
                             f"{cont.party}: rows {dict(vals)} -> "
                             f"{sum(vals.values())} != total {total}")
        for n in names:
            v = vals[n]
            if isinstance(v, int):
                out.append([cont.precinct, cont.key, cont.party, n, v])
    return out


def apply_image_fixes(contests):
    for cont in contests:
        for fx in VOTE_FIX.get((cont.precinct, cont.key), []):
            has = fx.get("HAS")
            if has and not any(has in r[0].upper() for r in cont.rows):
                continue
            mt = fx.get("MAXTOT")
            if mt is not None and isinstance(cont.total, int) and \
                    cont.total > mt:
                continue
            if fx.get("PARTY"):
                cont.party = fx["PARTY"]
            if isinstance(fx.get("TOTAL"), int):
                cont.total = fx["TOTAL"]
            rows = fx.get("ROWS")
            if rows:
                cont.rows = [[n, "ok", v, None] for n, v in rows]
                continue
            for row in cont.rows:
                v = fx.get(row[0].strip().upper())
                if v is not None:
                    row[1], row[2] = "ok", int(v)


# --------------------------------------------------------------------------
# CSV assembly
# --------------------------------------------------------------------------

MEASURE_OFFICE = {"AMB": ("Question: Mid-Mo Ambulance District", "")}


def _office_for(key):
    if key in MEASURE_OFFICE:
        return MEASURE_OFFICE[key]
    if key.startswith("AMEND"):
        return ("Constitutional Amendment " + key[5:], "")
    title = next(t for k, t in CANON if k == key)
    office, dist = normalize_office(title)
    if office.startswith("Circuit Judge - Circuit"):
        m = re.search(r"Circuit (\d+)", office)
        dv = re.search(r"Division ([0-9IVX]+)", office)
        dist = (m.group(1) if m else "") + \
            (f" Division {dv.group(1)}" if dv else "")
        office = "Circuit Judge"
    return (office, dist)


_CERT_OFFICES = {"State Auditor", "U.S. House", "State Senate",
                 "State House", "Circuit Judge"}


def _cert_csv_rows():
    """Moniteau rows from the certified county CSV, with original casing."""
    import csv
    path = os.path.join(REPO, "2026", "20260804__mo__primary__county.csv")
    with open(path, newline="") as f:
        return [(r["office"].lower(), r["district"], r["party"],
                 r["candidate"]) for r in csv.DictReader(f)
                if r["county"].strip().lower() == "moniteau"]


def _local_name(cu, cand):
    if cu in NAME_FIX:
        return NAME_FIX[cu]
    best = max(NAME_FIX, key=lambda k: ratio(alpha(cu), alpha(k)))
    if ratio(alpha(cu), alpha(best)) >= 0.75:
        return NAME_FIX[best]
    return titlecase_name(cand)


def build_csv(prec_rows, cert_csv):
    out = []
    for prec, key, party, cand, v in prec_rows:
        office, dist = _office_for(key)
        pty = "" if key.startswith("AMEND") or key == "AMB" else (party or "")
        cu = re.sub(r"\s+", " ", cand.strip()).upper()
        if office in _CERT_OFFICES:
            cands = [c for (o, d, p, c) in cert_csv
                     if o == office.lower() and p == pty and
                     (d == "" or d == dist)]
            best, bv = 0.0, None
            for c in cands:
                r = ratio(alpha(cu), alpha(c))
                if r > best:
                    best, bv = r, c
            if best >= 0.6:
                name = bv
            else:
                name = _local_name(cu, cand)
        else:
            name = _local_name(cu, cand)
        out.append([COUNTY, prec, office, dist, pty, name, int(v)])
    return out


def crosscheck(csv_rows, cert, warns):
    _SUF = re.compile(r"\s*\b(jr\.?|sr\.?)\s*$", re.I)
    summed = defaultdict(int)
    for r in csv_rows:
        summed[(r[2].lower(), r[3], r[4], r[5].lower())] += int(r[6])
    bad = matched = 0
    for key, v in sorted(summed.items()):
        hit = None
        for ck, cv in cert.items():
            if ck[:3] == (key[0], key[1], key[2]) and \
                    _SUF.sub("", ck[3]) == _SUF.sub("", key[3]):
                hit = (ck, cv)
                break
        if hit:
            matched += 1
            if hit[1] != v:
                bad += 1
                warns.append(f"[X] {key}: precincts sum {v} != certified "
                             f"{hit[1]}")
        else:
            warns.append(f"[?] local/not certified: {key}")
    msgs = f"[=] {matched} certified keys checked, {bad} mismatches"
    return bad, msgs


def reverse_check(csv_rows, cert, warns):
    _SUF = re.compile(r"\s*\b(jr\.?|sr\.?)\s*$", re.I)
    keys = set((r[2].lower(), r[3], r[4], r[5].lower()) for r in csv_rows)
    missing = [k for k in cert
               if not any(ck[0] == k[0] and ck[1] == k[1] and ck[2] == k[2]
                          and _SUF.sub("", ck[3]) == _SUF.sub("", k[3])
                          for ck in keys)]
    for k in missing:
        warns.append(f"[MISSING] {k}")
    return missing


def load_certified():
    from parse_primary_pdfs_more import county_certified
    return county_certified(COUNTY)


def main():
    contests, warns = parse_pdf()
    apply_image_fixes(contests)
    prec_rows = finalize(contests, warns)
    cert = load_certified()
    cert_csv = _cert_csv_rows()
    csv_rows = build_csv(prec_rows, cert_csv)
    write_csv(OUT_CSV, csv_rows)
    print(f"{COUNTY}: {len(csv_rows)} rows, "
          f"{len(set(r[1] for r in csv_rows))} precincts -> {OUT_CSV}")
    for ms in warns:
        print(ms)
    bad, msg = crosscheck(csv_rows, cert, warns)
    missing = reverse_check(csv_rows, cert, warns)
    print("  " + msg)
    cov = defaultdict(set)
    for cont in contests:
        if cont.key:
            cov[cont.key].add(cont.precinct)
    print("  contest coverage:")
    for k in sorted(cov):
        print(f"    {k:8s}: {len(cov[k])} precincts"
              + ("" if len(cov[k]) == len(PRECT_INTACT)
                 else f" {sorted(cov[k])}"))
    return 0 if not bad and not missing else 1


if __name__ == "__main__":
    sys.exit(main())
