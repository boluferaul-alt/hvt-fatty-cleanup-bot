"""Taxing units billed outside the county tax office (Raul 12/21/26, lead 380, Aldine ISD
$9,089.03 missed). Run: python test_other_collectors.py  (exit code 0 = pass)."""
import sys
import tempfile
from pathlib import Path

import county_adapters as ca
import other_collectors as oc
import tax_watch as tw

fails = []


def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond:
        fails.append(name)


# HCAD's jur_value.txt layout: sorted by account, one row per unit.
rows = ["acct\ttax_district\ttp_cd\tpct_district\tappraised_val\ttaxable_val",
        "0620540020008\t001\tI\t1.0000\t1\t1",
        "1032090000001\t009\tI\t1.0000\t157220\t157220",
        "1032090000001\t040\tT\t1.0000\t157220\t157220",
        "1032090000001\t061\tC\t1.0000\t157220\t157220",
        "1032090000001\t799\tZ\t1.0000\t157220\t157220",
        "1097810000008\t044\tT\t1.0000\t1\t1"]
tmp = Path(tempfile.mkdtemp()) / "jur_value.txt"
tmp.write_text("\n".join(rows) + "\n")
check("binary search finds every unit on the account",
      oc.units_for("1032090000001", tmp) == ["009", "040", "061", "799"])
check("first and last accounts in the file are found",
      oc.units_for("0620540020008", tmp) == ["001"] and oc.units_for("1097810000008", tmp) == ["044"])
check("an account not in the file has no units", oc.units_for("1000000000000", tmp) == [])

oc._value_path = tmp
oc._names.update({"009": "ALDINE ISD", "040": "HARRIS COUNTY", "061": "CITY OF HOUSTON", "799": "TIRZ 99"})
oc._rates.update({"009": 1.0144, "040": 0.4175, "061": 0.51919, "799": 0.0})
check("a unit whose rate is not on the county statement is named; zero-rate units are not",
      oc.separate_units("1032090000001", {0.4175, 0.51919}) == ["Aldine ISD"])
check("no statement rate table means nothing is claimed", oc.separate_units("1032090000001", set()) == [])
check("names read cleanly", oc.pretty("CITY OF BAYTOWN") == "City of Baytown"
      and oc.pretty("HARRIS CO MUD 106") == "Harris Co MUD 106")

# The HCTO statement as the adapter flattens it ("|" between cells).
stmt = ("|Taxing Jurisdiction|Exemption|Taxable Value|Tax Rate|Taxes|Harris County|0|157,220|0.417500|$656.39|"
        "City of Houston|0|157,220|0.519190|$816.27|Total 2026 Taxes Due by January 31, 2027|$1,472.66|")
check("statement rates are read", ca.HarrisTaxAdapter.collected_rates(stmt) == {0.4175, 0.51919})

st = ca.TaxStatus(county="HARRIS", account="1032090000001", total_due=11372.23, verified=True,
                  payments_available=False)
st.other_units = ["Aldine ISD"]
note = tw.build_note(st, [], "12/26/26")
check("the note names the unit the bot could not check",
      "OTHER TAXES NOT CHECKED: Aldine ISD." in tw.other_units_line(st)
      and "OTHER TAXES NOT CHECKED: Aldine ISD." in note)
st.other_units = None
check("not checked (None) adds nothing", tw.other_units_line(st) == "")

# Lead 26530: the lead is 2323 Garapan (Harris), its first report is 16626 Alice Foster (Fort Bend).
def other(report_addr, report_county, addr="2323 GARAPAN ST", county="Harris"):
    p = tw.ParsedSummary(found=True)
    p.property_address, p.county = report_addr, report_county
    return tw.report_for_another_property(p, {"leadPropertyList": [{"streetAddress": addr, "county": county}]})


check("a report for another house in another county is not used", other("16626 Alice Foster ST", "FORT BEND"))
check("same house, or same county, or no house number: the report stands",
      not other("2323 Garapan St", "FORT BEND") and not other("100 Main St", "HARRIS")
      and not other("0 Main St", "FORT BEND") and not other("100 Main St", "FORT BEND", addr="GARAPAN ST")
      and not other("", ""))

# --stuck: only leads with no check since last Saturday.
from datetime import date
sat = tw.last_saturday(date(2026, 12, 29))
check("last Saturday, and a Saturday is its own", sat == date(2026, 12, 26) == tw.last_saturday(sat)
      and tw.last_saturday(date(2027, 1, 1)) == sat)
check("a check from Saturday on counts, an older one or none does not",
      tw.checked_since([{"content": "TAX UPDATE 12/26/26 - TAXES"}], sat)
      and tw.checked_since([{"content": "TAX UPDATE 1/1/27 - TAXES"}], sat)
      and not tw.checked_since([{"content": "TAX UPDATE 12/19/26 - TAXES"}], sat)
      and not tw.checked_since([{"content": "called about TAX UPDATE 12/27/26"}], sat)
      and not tw.checked_since([], sat))
check("a site that is down is told apart from a lead that cannot be matched",
      all(tw.SITE_DOWN.search(x) for x in ("live county check failed: Bell tax page HTTP 202", "county site 403"))
      and not any(tw.SITE_DOWN.search(x) for x in ("no account found on the county portal",
                  "ambiguous_owner_2_matches", "no live adapter for COLLIN",
                  "live county check failed: no account record for '266347'",
                  "live county check failed: property id 176370 matched 0 El Paso tax accounts")))

# A dropped connection is waited out; a real answer (even an error) is not repeated.
import crm_client, requests
class Net:
    def __init__(self, fail): self.fail, self.n = fail, 0
    def get(self, *a, **k):
        self.n += 1
        if self.n <= self.fail: raise requests.ConnectionError("reset")
        r = requests.Response(); r.status_code = 200; r._content = b'{"ok": 1}'; return r
real_sleep, crm_client.time.sleep = crm_client.time.sleep, lambda s: None
cl = crm_client.CrmClient(key="test"); cl.s = Net(2)
check("two dropped connections, then the answer", cl._get("/x") == {"ok": 1} and cl.s.n == 3)
cl.s = Net(99)
try: cl._get("/x"); gave_up = False
except requests.ConnectionError: gave_up = cl.s.n == 4
check("gives up after four", gave_up)
crm_client.time.sleep = real_sleep

sys.exit(1 if fails else 0)
