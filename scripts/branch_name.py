#!/usr/bin/env python3
"""branch_name.py <prefix> <jira key> <summary> -> <prefix>/<KEY>-<summary-slug>

The name Jira suggests for a branch: the key in upper case, then the summary in lower
case, without accents, with every run of other characters turned into one hyphen.
  branch_name.py feature oeo-574 "[API] Mejoras formato y datos CSV"
  -> feature/OEO-574-api-mejoras-formato-y-datos-csv"""
import re, sys, unicodedata

if len(sys.argv) != 4:
    sys.exit(__doc__)
prefix, key, summary = sys.argv[1:]
ascii_text = unicodedata.normalize("NFKD", summary).encode("ascii", "ignore").decode()
slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
print(f"{prefix}/{key.upper()}-{slug}" if slug else f"{prefix}/{key.upper()}")
