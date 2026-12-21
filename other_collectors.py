"""Taxing units that bill on their own, outside the county tax office.

Raul 12/21/26, lead 380 (9100 FM 1960 Rd W, Humble): the CRM and the title report both had
$11,372.23, the Harris County Tax Office bill. HCAD lists eight taxing units on the account and
HCTO collects seven of them. Aldine ISD collects its own taxes and was owed another $9,089.03.
"This could have cost us $9,000 if we didn't know."

How this works for Harris:
  * HCAD's public bulk file (download.hcad.org, Real_jur_exempt.zip, jur_value.txt) lists every
    taxing unit on every account. The file is sorted by account, so a lookup is a binary search
    on disk rather than 1.6M accounts held in memory.
  * The HCTO tax statement prints a row per unit it collects, each with its tax rate. A unit on
    HCAD's list whose rate is not on the statement is billed by somebody else.
  * Those units go on the note as OTHER TAXES NOT CHECKED. None of the separate collectors seen
    so far (Aldine ISD, Spring ISD, Goose Creek CISD) can be read without getting past a
    Cloudflare bot check, which the bot never does, so it says so instead of leaving them out.
"""
from __future__ import annotations

import io
import os
import re
import threading
import time
import zipfile
from pathlib import Path

import requests

HCAD_ZIP_URL = "https://download.hcad.org/data/CAMA/{year}/Real_jur_exempt.zip"
STATE = Path(__file__).with_name("state")
MAX_AGE_SEC = 6 * 24 * 3600      # refresh weekly; HCAD reposts the file through the year

_lock = threading.Lock()
_names: dict[str, str] = {}
_rates: dict[str, float] = {}
_value_path: Path | None = None


def _download(dest: Path) -> bool:
    year = time.gmtime().tm_year
    for y in (year, year - 1):
        try:
            r = requests.get(HCAD_ZIP_URL.format(year=y), timeout=600, stream=True,
                             headers={"User-Agent": "Mozilla/5.0"})
        except requests.RequestException:
            continue
        if r.status_code != 200:
            continue
        tmp = dest.with_suffix(".part")
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
        tmp.replace(dest)
        return True
    return False


def load(state: Path = STATE) -> bool:
    """Make sure HCAD's unit list is on disk and the district names and rates are loaded."""
    global _value_path
    with _lock:
        if _value_path and _value_path.exists():
            return True
        state.mkdir(parents=True, exist_ok=True)
        zpath, vpath = state / "hcad_jur.zip", state / "hcad_jur_value.txt"
        fresh = zpath.exists() and time.time() - zpath.stat().st_mtime < MAX_AGE_SEC
        if not fresh and not _download(zpath) and not zpath.exists():
            return False
        with zipfile.ZipFile(zpath) as z:
            for line in io.TextIOWrapper(z.open("jur_tax_dist_exempt_value_rate.txt"),
                                         encoding="latin-1"):
                p = line.rstrip("\n").split("\t")
                if len(p) > 5 and p[0] == "Real":
                    _names[p[1]] = p[2].strip()
                    try:
                        _rates[p[1]] = round(float(p[5]), 6)
                    except ValueError:
                        pass
            if not vpath.exists() or vpath.stat().st_mtime < zpath.stat().st_mtime:
                with z.open("jur_value.txt") as src, open(vpath, "wb") as out:
                    while chunk := src.read(1 << 20):
                        out.write(chunk)
        _value_path = vpath
        return True


def _seek_line(f, pos: int) -> bytes:
    f.seek(pos)
    if pos:
        f.readline()
    return f.readline()


def units_for(account: str, value_path: Path | None = None) -> list[str]:
    """HCAD taxing-unit codes on a 13-digit account (binary search; jur_value.txt is sorted)."""
    path = value_path or _value_path
    acct = re.sub(r"\D", "", str(account or "")).zfill(13).encode()
    if not path or len(acct) != 13:
        return []
    with open(path, "rb") as f:
        lo, hi = 0, os.path.getsize(path)
        while lo < hi:                      # first line whose account >= acct
            mid = (lo + hi) // 2
            line = _seek_line(f, mid)
            if not line or (line[:13].isdigit() and line[:13] >= acct):
                hi = mid
            else:
                lo = mid + 1
        f.seek(lo)
        if lo:
            f.readline()
        out = []
        for line in f:
            if not line[:13].isdigit():
                continue                     # the header row
            if line[:13] != acct:
                if line[:13] > acct:
                    break
                continue
            out.append(line.split(b"\t")[1].decode())
        return out


def pretty(name: str) -> str:
    """ALDINE ISD -> Aldine ISD, POST WOOD MUD -> Post Wood MUD, HC MUD 106 stays readable."""
    keep = {"ISD", "CISD", "MUD", "WCID", "PUD", "UD", "FWSD", "ESD", "MMD", "LID", "TIRZ", "HC"}
    small = {"OF", "THE", "AND"}
    words = name.split()
    return " ".join(w if w in keep or any(ch.isdigit() for ch in w)
                    else w.lower() if w in small and i else w.capitalize()
                    for i, w in enumerate(words))


def separate_units(account: str, collected_rates: set[float]) -> list[str]:
    """Names of units HCAD lists on the account that the county statement does not bill.
    Empty when the statement had no rate table to compare against (nothing is guessed)."""
    if not collected_rates:
        return []
    out = []
    for code in units_for(account):
        rate = _rates.get(code)
        if not rate or rate <= 0:
            continue                         # a zero-rate unit (TIRZ etc.) owes nothing
        if rate in collected_rates:
            continue
        out.append(pretty(_names.get(code, f"district {code}")))
    return out
