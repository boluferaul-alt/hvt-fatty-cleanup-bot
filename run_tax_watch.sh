#!/bin/sh
# Render cron entrypoint (Render passes dockerCommand without a shell, so the
# steps live here). Refresh county rolls, then check every lead.
python -u fetch_bulk_rolls.py
exec python -u tax_watch.py --stages hvt,fatty,hot,nurture,ddoffer,second,engaged,web,vaulthvt,vaulthot,inventory --lookback 14
# tax_gaps.py (the researchers' missing-tax-info list) is NOT run here: Raul 11/27/26, "don't send them
# any messages before you run it through me first."
