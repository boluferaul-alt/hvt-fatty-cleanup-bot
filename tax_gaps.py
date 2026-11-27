"""tax_gaps - the Saturday list of leads still missing tax info, for Faisal and Tanzir.

Raul 11/27/26: "every lead always have that information updated in real time every Saturday, all
the time, forever, without any exceptions." Full tax info is taxes owed (from a live check), years
behind, and the last payment with who paid. Whatever the tax watch could not fill (a county that
blocks the bot, one with no reader yet, a lead with no county) goes to the researchers in
#family-tree-and-title-reports, each count a link to its leads. Their note in the template below
fills the lead (CRM tax_notes.apply_balance), and the next Saturday's list drops it.

Runs after tax_watch.py on Render (run_tax_watch.sh). CRM only, never Lofty.
"""
from __future__ import annotations

import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from urllib.parse import quote

from crm_client import CrmClient

STAGES = ["HVT", "FATTY", "HOT Occupied/Alive", "Second Voice", "Engaged", "Nurture", "DD Offer"]
CHANNEL = "family-tree-and-title-reports"
RESEARCHERS = ("U08RW6W243B", "U09MXNZFEPM")        # Faisal Kabir, Tanzir Rahman Tushar
CRM = os.getenv("CRM_URL", "https://dirty-deed-db.onrender.com").rstrip("/")
STALE_DAYS = 10                                     # older than last Saturday's check = not live


def gaps(p: dict, today: date) -> list[str]:
    """What this lead is missing, in the words the Slack list uses."""
    out = []
    checked = p.get("latest_tax_update")
    try:
        fresh = checked and (today - date.fromisoformat(str(checked)[:10])) <= timedelta(days=STALE_DAYS)
    except ValueError:
        fresh = False
    if p.get("latest_tax_balance") is None or not fresh:
        out.append("owed")
    if p.get("years") in (None, ""):
        out.append("years")
    tl = p.get("tax_line") or {}
    if not tl.get("last_paid") and not str(p.get("tax_paid_12mo") or "").upper().startswith("NO"):
        out.append("payment")
    return out


def leads_link(ids: list[int], title: str) -> str:
    return f"{CRM}/api/crm/leads-list?ids={','.join(map(str, ids))}&t={quote(title)}"


def main() -> int:
    c = CrmClient()
    ids = []
    for stage in STAGES:
        off = 0
        while True:
            j = c._get("/api/bot/tax-watch/leads", stages=stage, limit=1000, offset=off)
            ids += [l["leadId"] for l in j["leads"]]
            off += len(j["leads"])
            if not j["leads"] or off >= j["total"]:
                break
    today = datetime.now().date()

    def one(pid):
        try:
            return pid, gaps(c._get(f"/api/crm/bot/research/lead/{pid}"), today)
        except Exception:  # noqa: BLE001 - a lead the API could not read is listed, never skipped
            return pid, ["owed", "years", "payment"]

    with ThreadPoolExecutor(6) as ex:
        found = [(pid, g) for pid, g in ex.map(one, ids) if g]
    if not found:
        print(f"tax gaps: none across {len(ids)} leads")
        return 0
    d = f"{today.month}/{today.day}/{str(today.year)[2:]}"
    groups = [("owed", "no live tax balance (county site blocks the bot, or no county on the lead)"),
              ("years", "no years behind"),
              ("payment", "no last payment on file")]
    lines = [f"{' '.join(f'<@{u}>' for u in RESEARCHERS)} *Tax info missing on {len(found)} leads ({d})*. "
             f"Please fill each one this week:"]
    for key, label in groups:
        hit = [pid for pid, g in found if key in g]
        if hit:
            lines.append(f"• <{leads_link(hit, f'Tax info missing: {label[:30]} {d}')}|{len(hit)}> {label}")
    lines.append("How to fill: open the lead, look it up on the county tax site, and add a note exactly like this:")
    lines.append(f"`TAX UPDATE {d} - Balance owed: $0.00. Years behind: 0. Last payment on file: $0.00 on "
                 f"M/D/YY by PAYER NAME. Source: <county> tax site, checked by <your name>.`")
    lines.append("If the county shows no payment at all, write `Last 12 months: no payments.` in place of the "
                 "Last payment part. Never guess a number: if the county does not show it, say so in the note.")
    text = "\n".join(lines)
    if "--dry-run" in sys.argv:
        print(text)
        return 0
    r = c.s.post(f"{CRM}/api/crm/bot/slack/post", json={"text": text, "channel": CHANNEL}, timeout=60)
    ok = r.status_code == 200 and r.json().get("ok")
    print(f"tax gaps: {len(found)} of {len(ids)} leads missing info; slack {'posted' if ok else 'FAILED'} "
          f"({r.json().get('where') if r.status_code == 200 else r.status_code})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
