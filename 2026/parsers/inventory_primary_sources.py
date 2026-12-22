#!/usr/bin/env python3
"""Inventory of 2026 primary sources: which counties still lack a precinct CSV,
which files have text layers vs OCR caches, and a one-line vendor sniff."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_primary_sources import SRC_DIR  # noqa: E402
from paddleocr_convert import cache_name, is_done  # noqa: E402

OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                       "2026", "counties")
OUT_PREFIX = "20260804__mo__primary__"


def county_of(fn):
    m = re.match(r"([A-Za-z ]+?) MO\b", fn) or re.match(r"(KC)\b", fn)
    if not m:
        m = re.match(r"([A-Za-z ]+?)(?: MO)?(?: Primary| MO| \d)", fn)
    return (m.group(1) if m else fn).strip()


def done_counties():
    out = {}
    for fn in os.listdir(OUT_DIR):
        if fn.startswith(OUT_PREFIX):
            slug = fn[len(OUT_PREFIX):].split("__")[0]
            out[slug] = True
    return out


def first_text(path, n=260):
    from pypdf import PdfReader
    try:
        r = PdfReader(path)
        for pg in r.pages[:3]:
            t = (pg.extract_text() or "").strip().replace("\n", " | ")
            if len(t) > 40:
                return t[:n]
    except Exception as e:
        return f"<err {e}>"
    return ""


def first_cache_md(path, n=260):
    cache = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ocr_cache",
                         cache_name(path))
    p = os.path.join(cache, "p001.md")
    if os.path.exists(p):
        return " ".join(open(p).read().split())[:n]
    return ""


def main():
    done = done_counties()
    by_county = {}
    for fn in sorted(os.listdir(SRC_DIR)):
        if fn == "__pycache__" or not fn.lower().endswith((".pdf", ".csv", ".json", ".xlsx")):
            continue
        c = county_of(fn)
        by_county.setdefault(c, []).append(fn)

    for c, fns in sorted(by_county.items()):
        slug = re.sub(r"[\s.]+", "_", c).strip("_").lower()
        if slug == "kc":
            slug = "kansas_city"
        status = "DONE" if slug in done else "MISSING"
        print(f"\n=== {c} [{status}]")
        for fn in fns:
            path = os.path.join(SRC_DIR, fn)
            if fn.endswith(".pdf"):
                from pypdf import PdfReader
                try:
                    n = len(PdfReader(path).pages)
                except Exception:
                    n = "?"
                if is_done(path):
                    extra = f"OCR-cached, {first_cache_md(path)}"
                else:
                    t = first_text(path)
                    extra = ("TEXT: " + t) if len(t) > 40 else "IMAGE-ONLY (no text layer, no cache)"
                print(f"  {fn} [{n}p] {extra}")
            else:
                print(f"  {fn} [non-pdf]")


if __name__ == "__main__":
    main()
