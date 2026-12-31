#!/usr/bin/env python3
"""Pakuje chrome-extension/ do dist/mpwik-chrome-extension.zip (powtarzalnie)."""

from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "dist" / "mpwik-chrome-extension.zip"

OUT.parent.mkdir(exist_ok=True)
with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
    for plik in sorted((ROOT / "chrome-extension").iterdir()):
        info = zipfile.ZipInfo(f"mpwik-chrome-extension/{plik.name}", (2026, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o644 << 16
        z.writestr(info, plik.read_bytes())
print(OUT)
