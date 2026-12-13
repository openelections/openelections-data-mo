import os, sys
from pypdf import PdfReader

SRC = os.path.expanduser("~/code/openelections-sources-mo/2026/general")

for fn in sorted(os.listdir(SRC)):
    p = os.path.join(SRC, fn)
    if not fn.lower().endswith(".pdf"):
        print(f"{fn}  << non-pdf")
        continue
    try:
        r = PdfReader(p)
        n = len(r.pages)
        # sample first few pages for text
        chars = 0
        for i in range(min(3, n)):
            try:
                chars += len((r.pages[i].extract_text() or "").strip())
            except Exception:
                pass
        tag = "TEXT" if chars > 100 else "SCAN"
        print(f"{fn}  pages={n}  textchars(first3)={chars}  {tag}")
    except Exception as e:
        print(f"{fn}  ERROR {e}")
