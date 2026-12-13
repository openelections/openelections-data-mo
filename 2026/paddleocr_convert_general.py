import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paddleocr_convert import convert, has_text_layer, is_done, _token

SRC = os.path.expanduser("~/code/openelections-sources-mo/2026/general")
filters = [a.lower() for a in sys.argv[1:] if not a.startswith("-")]
names = sorted(os.listdir(SRC))
todo, scanned = [], []
for fn in names:
    if not fn.lower().endswith(".pdf"):
        continue
    if filters and not any(x in fn.lower() for x in filters):
        continue
    path = os.path.join(SRC, fn)
    if is_done(path):
        continue
    todo.append(path)
print(f"{len(todo)} unprocessed general PDFs; checking text layers ...")
for path in todo:
    if has_text_layer(path):
        print(f"  text layer, skip: {os.path.basename(path)}")
    else:
        scanned.append(path)
print(f"{len(scanned)} image-only PDF(s) to OCR:")
for p in scanned:
    print("  -", os.path.basename(p))
token = _token()
failed = []
for p in scanned:
    try:
        convert(p, token)
    except Exception as e:
        print(f"  FAILED {os.path.basename(p)}: {e}", flush=True)
        failed.append(os.path.basename(p))
if failed:
    print(f"\n{len(failed)} failed: {failed}")
    sys.exit(1)
