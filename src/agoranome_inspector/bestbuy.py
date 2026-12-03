# Copyright 2026 Kamkar Foundation, LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Best-buy sheets, the rule `best-buy-1`: one list per kind of job, the real price and the delivery signs side by side.

Built only from what the book already signed, so anyone can build it again:

  the newest pick table of each market    the endpoints in the running: what each asked when asked, honest on price
                                          or not, and whether it promises to settle only on delivery (Fair Offer)
  the newest signs file                   real and repeat payers of each x402 seller, read from the chain
  every buyers' report in the book        outcomes reported by wallets that paid, each tied to its payment

A kind of job is the listing's category as its sheet filed it: under cat-2 (categories.py) from the listing's
published words, or under cat-1, the lab's first keyword rules, for sheets that name no rule; `filed_by` names the
rule of each market whose pick table names one. Within a category the
order is pick-1's without a job to match: honest on price first, then a promise to settle only on delivery, then the
lower price, then the address. Signs and reports are shown beside each row and never move it: a rule that ranks by
them will be a new rule with its own name. The page shows the first TOP of each category; the file holds every row,
and the page's charts (bestbuy_charts.py) are counted from all of them.
No seller's words are shown, only its address, host and figures.
"""

from collections import Counter, defaultdict
from decimal import Decimal
from typing import Any, Dict, List, Optional

from agoranome_inspector.reports import OUTCOMES

RULE = "best-buy-1"
KIND = "agoranome.best-buy"
FORMAT = 1
TOP = 10
LABELS = {
    "documents": "PDF and OCR", "media": "Image, audio and video", "ai_models": "AI model access",
    "web_search": "Web search", "page_reading": "Page reading and scraping", "news": "News",
    "market_data": "Stocks and market data", "enrichment": "People and company enrichment",
    "weather_geo": "Weather and location", "chain_data": "On-chain data", "agent_tools": "Agent tools and MCP",
    "other": "Other",
}


def report_counts(entries: List[Dict[str, Any]]) -> Dict[str, Dict[str, int]]:
    """Each resource's reports by outcome, over every reports entry given."""
    out: Dict[str, Counter] = defaultdict(Counter)
    for e in entries:
        if e.get("kind") == "reports":
            for r in e["body"].get("reports") or []:
                out[r["resource"]][r["outcome"]] += 1
    return {k: {o: v[o] for o in OUTCOMES if v[o]} for k, v in out.items()}


def build(tables: List[Dict[str, Any]], signs_file: Optional[Dict[str, Any]], reports: Dict[str, Dict[str, int]],
          sources: Dict[str, Any]) -> Dict[str, Any]:
    """The best-buy file from pick tables, a signs file and report counts; `sources` names the entries read."""
    from agoranome_inspector.signs import by_host

    signs = by_host(signs_file)
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for table in tables:
        for r in table.get("rows") or []:
            row = {"resource": r["resource"], "host": r["host"], "market": r["market"],
                   "price_usd": r["price_usd"], "honest": r["honest"], "fair_offer": r["delivery"] == 0}
            s = signs.get(r["host"]) if r["market"] == "x402" else None
            if s:
                row["signs"] = {"real_payers": s["real_payers"], "repeat_payers": s["repeat_payers"]}
            if reports.get(r["resource"]):
                row["reports"] = reports[r["resource"]]
            groups[r.get("category") or "other"].append(row)
    categories = []
    for key in sorted(groups, key=lambda k: (list(LABELS).index(k) if k in LABELS else len(LABELS), k)):
        rows = sorted(groups[key], key=lambda r: (r["honest"], 0 if r["fair_offer"] else 1,
                                                  Decimal(r["price_usd"]), r["resource"]))
        categories.append({"category": key, "label": LABELS.get(key, key), "listings": len(rows),
                           "with_repeat_payers": sum(1 for r in rows if (r.get("signs") or {}).get("repeat_payers")),
                           "rows": rows})
    out = {"kind": KIND, "format": FORMAT, "rule": RULE, "sources": sources, "categories": categories}
    # The rule that filed each market's rows (categories.py), when its pick table names one: a table made before
    # cat-2 names none, and the files built from it stay as they were.
    filed = {t["market"]: t["categories"] for t in tables if t.get("categories")}
    if filed:
        out["filed_by"] = dict(sorted(filed.items()))
    return out


def inputs(entries: List[Dict[str, Any]], read) -> Optional[Dict[str, Any]]:
    """What the best-buy file is built from, as of the end of `entries`: the newest pick entry of each market, the
    newest signs entry for one of those sheets, and every reports entry. `read(entry)` loads an entry's file."""
    newest: Dict[str, Dict[str, Any]] = {}
    for e in entries:
        if e.get("kind") == "pick":
            newest[e["body"].get("market")] = e
    if not newest:
        return None
    picks = sorted(newest.values(), key=lambda e: e["seq"])
    sheet_ids = {e["body"]["sheet"]["id"] for e in picks}
    signs_entry = next((e for e in reversed(entries) if e.get("kind") == "signs"
                        and (e["body"].get("sheet") or {}).get("id") in sheet_ids), None)
    reported = [e for e in entries if e.get("kind") == "reports"]
    sources = {"picks": [{"seq": e["seq"], "market": e["body"]["market"], "sheet": e["body"]["sheet"]["id"]}
                         for e in picks],
               "signs": {"seq": signs_entry["seq"], "sheet": signs_entry["body"]["sheet"]["id"]}
               if signs_entry else None,
               "reports_through": reported[-1]["seq"] if reported else None}
    return {"tables": [read(e) for e in picks], "signs": read(signs_entry) if signs_entry else None,
            "reports": report_counts(reported), "sources": sources}


def summary(found: Dict[str, Any]) -> Dict[str, Any]:
    return {"categories": len(found["categories"]),
            "listings": sum(c["listings"] for c in found["categories"]),
            "with_repeat_payers": sum(c["with_repeat_payers"] for c in found["categories"])}


HONEST = {0: "asked what it lists", 1: "not judged", 2: "asked more, or another pay-to"}


def page(found: Dict[str, Any], file: str, newest_signs: Optional[Dict[str, Any]] = None) -> str:
    """best-buy/index.html: charts over every kind (bestbuy_charts.py), then each kind's tiles, charts and its first
    TOP rows. `newest_signs` is the book's newest signs entry's body, named when the chain was not read for the
    week's sheet. The page only shows the file: nothing on it is signed, and it never changes the file."""
    import html

    from agoranome_inspector import bestbuy_charts as charts
    from agoranome_inspector import theme
    from agoranome_inspector.charts import SCRIPT

    e = html.escape
    kinds = {k["key"]: k for k in charts.figures(found)}
    groups: Dict[bool, List[str]] = {True: [], False: []}
    for c in found["categories"]:
        k = kinds[c.get("category") or "other"]
        rows = "".join(
            f"<tr><td><code>{e(r['resource'])}</code></td><td>{e(r['market'])}</td><td>${e(r['price_usd'])}</td>"
            f"<td>{e(HONEST[r['honest']])}</td><td>{'yes' if r['fair_offer'] else ''}</td>"
            f"<td>{(r.get('signs') or {}).get('real_payers', '')}</td>"
            f"<td>{(r.get('signs') or {}).get('repeat_payers', '')}</td>"
            f"<td>{e(', '.join(f'{n} {o.replace(chr(95), chr(32))}' for o, n in (r.get('reports') or {}).items()))}"
            f"</td></tr>" for r in c["rows"][:TOP])
        shown = (f"<p class=\"table-head\">The first {min(TOP, len(c['rows'])):,} of {len(c['rows']):,}, in the "
                 f"rule's order</p>")
        groups[k["lab"]].append(
            f"<h3 id=\"{e(k['anchor'])}\">{e(k['label'])}</h3><p>{e(charts.sentence(k))}</p>{charts.panel(k)}"
            f"{shown}<table><tr><th>Endpoint</th><th>Market</th><th>Price</th><th>Price honesty</th>"
            f"<th>Settles only on delivery</th><th>Real payers (30 days)</th><th>Repeat payers</th>"
            f"<th>Buyers' reports</th></tr>{rows}</table>")
    parts = ""
    filed = (found.get("filed_by") or {}).get("x402")
    if groups[True] and filed:
        parts += (f"<h2>Kinds of job by the rule <code>{e(filed)}</code></h2>\n<p>x402 listings are filed into kinds "
                  f"of job by <code>{e(filed)}</code> from each listing's published words, the same rule as the "
                  "sheet's.</p>\n" + "\n".join(groups[True]) + "\n")
    elif groups[True]:
        parts += ("<h2>Kinds of job by the lab's keyword rules</h2>\n<p>x402 listings are sorted into kinds of job by "
                  "the lab's keyword rules, the same as the sheet's.</p>\n" + "\n".join(groups[True]) + "\n")
    if groups[False]:
        parts += ("<h2>Kinds of job as MPP's catalog names them</h2>\n<p>MPP's catalog names each service's kind "
                  "itself, so these keep its names.</p>\n" + "\n".join(groups[False]) + "\n")
    drawn = charts.overview(list(kinds.values()), found)
    signed = (found.get("sources") or {}).get("signs")
    signs_note = (f"The signs are those read for sheet <code>{e(str(signed.get('sheet')))}</code>. "
                  if isinstance(signed, dict) and signed.get("sheet") else "")
    body = f"""<p class="eyebrow">Agoranome inspector</p>
<h1>Best buys, by kind of job</h1>
<p class="lead">For each kind of job, the paid endpoints in the running this week, in the order of the published rule
<code>{e(RULE)}</code>: honest on price first, then those that promise to settle only on delivery, then the lower price.
</p>
<p>Beside each, its delivery signs: real and repeat payers read from the Base chain over 30 days (x402 sellers),
and what paying buyers reported. Signs are shown, never ranked, and no seller can pay for a place. {signs_note}Every
row is built from the signed open book: <a href="../{e(file)}">the full list</a>, <a href="../index.html">the sheet</a>.
</p>
{charts.notice(found, newest_signs)}{drawn}{parts}{SCRIPT if drawn or parts else ""}"""
    return theme.page("Agoranome: best buys by kind of job", body, depth=1, wide=True, current="best-buy")
