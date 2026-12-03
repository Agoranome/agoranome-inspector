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

"""Charts on the best-buy page (Shariar, 3 Dec 2026: "Add advanced visualization to Best Buy kind of job").

Drawn only from the best-buy file the book signs (bestbuy.py), from every row in it, not only the ten the page lists
for each kind. Nothing here moves a row or ranks a seller: the order stays the rule's, and the charts count.

  ranges   what a call costs in each kind of job, on one log scale: the middle 80% of its prices as a line, the
           middle half as a bar and the middle price as a dot (kinds with at least charts.MIN_GROUP endpoints, the
           open sheet's rule, so no spread is drawn from a handful)
  glance   every kind in one table, each with a thin bar for price honesty and one for delivery signs, and a link to
           its own part of the page
  and for each kind of job:
  tiles    the middle price, its sellers, how many asked what they list, its sellers with repeat payers, and how
           many promise to settle only on delivery
  prices   how many endpoints ask each price: a column per band, on the same scale as `ranges`, the middle marked
  payers   price against paying buyers, seller by seller: a cell for each price band and band of real payers,
           brighter where more sellers sit (x402 sellers read on the chain, when the chain was read for the sheet)

Delivery signs are a seller's, read from the chain per host (signs.py), so every endpoint of a host carries the same
counts. Here they are counted by seller, once in each kind: a seller had a buyer come back (repeat payers), had real
payers but none came back, had no real payers, or was not read (a pay-to address shared with other hosts, a busy one,
past the hosts read, or no read of the chain for that week's sheet). MPP sellers are not read on the chain at all, and
the page says so rather than showing a zero. A seller's price in the `payers` chart is the lowest any of its endpoints
in the kind asks.

A kind with fewer than MIN_KIND endpoints gets its tiles and table but no picture. Every chart says in one sentence
what it shows and keeps its figures in a table under it, so nothing is read from color or hover alone; everything is
plain HTML sized in percent, so it fits a phone, and the hover script is the open sheet's (charts.SCRIPT).

Colors (theme.CSS) keep the open sheet's: x402 is slot 1, MPP slot 2, s0 the context grey. Price honesty uses s1,
s0 and s2 (asked what it lists, not judged, asked more). Delivery signs use a teal ramp t1 to t3, dim to bright as the
sign grows, with s0 for "not read"; the payers cells a baby-blue ramp b1 to b5. Checked with the data-viz method's
validator on the page's surface (#0f1a26): each set's neighbors stay apart under normal vision (OKLab delta E at
least 15.1) and the common colour-blind simulations (at least 13.0), every mark has at least 3:1 contrast but the
blue ramp's dim end (2.4:1, passing the ramp's 2:1 floor), and both ramps pass as ordered ramps. Like the open
sheet's tones, they are lighter and greyer than the method's default band: the softness Shariar asked for.
"""

import html
import math
import re
from collections import Counter
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple

from agoranome_inspector.bestbuy import LABELS
from agoranome_inspector.charts import MARKET_NAMES, MARKET_SLOT, MIN_GROUP, _figure, _legend, _mark, _pct

MIN_KIND = 20
# The price scale, in powers of ten of a dollar ($0.0001 to $10, as on the open sheet), and its bands: two to a
# decade, at round prices. A price under the first edge counts in the first band, one past the last in the last.
AXIS = (-4, 1)
EDGES = [Decimal(x) for x in ("0.0001", "0.0003", "0.001", "0.003", "0.01", "0.03", "0.1", "0.3", "1", "3", "10")]
TICKS = [("$0.0001", 0), ("$0.001", 20), ("$0.01", 40), ("$0.10", 60), ("$1", 80), ("$10", 100)]
# Real payers in 30 days, most first: (the least a seller in the band had, its name).
PAYER_BANDS: List[Tuple[int, str]] = [(100, "100 or more"), (20, "20 to 99"), (5, "5 to 19"), (2, "2 to 4"),
                                      (1, "1"), (0, "none")]
# How the payers cells are shaded: the share of the kind's sellers read that sit in the cell, from (at least) each.
SHADES: List[Tuple[float, str]] = [(0.0, "under 2% of sellers"), (0.02, "2 to 5%"), (0.05, "5 to 10%"),
                                   (0.10, "10 to 20%"), (0.20, "20% or more")]
HONESTY = [(0, "s1", "asked what it lists"), (1, "s0", "not judged"), (2, "s2", "asked more, or another pay-to")]
SIGNS = [("repeat", "t3", "a buyer came back"), ("real", "t2", "real payers, none came back"),
         ("none", "t1", "no real payers"), ("unread", "s0", "not read")]
NAMES = {"ai": "AI", "api": "API", "llm": "LLM", "mcp": "MCP", "nft": "NFT", "ocr": "OCR", "pdf": "PDF"}

e = html.escape


# --- Figures ----------------------------------------------------------------------------------------------------

def _usd(value: Decimal) -> str:
    """A price as the page writes it: $0.001, $0.10, $1,000.00."""
    if value >= 1:
        return f"${value:,.2f}"
    text = f"{value.normalize():f}"
    return f"${text}0" if "." in text and len(text.split(".")[1]) == 1 else f"${text}"


def label(category: Dict[str, Any]) -> str:
    """A kind's name on the page: the lab's own for its kinds, else the market's word made readable ("ai" is AI).
    The file keeps the word as it was."""
    key = str(category.get("category") or "other")
    if key in LABELS:
        return LABELS[key]
    words = re.split(r"[-_ ]+", key.strip()) or [key]
    words = [NAMES.get(w.lower(), w) for w in words if w] or [key]
    first = words[0]
    return " ".join([first if first in NAMES.values() else first[:1].upper() + first[1:]] + words[1:])


def anchor(key: str) -> str:
    return "kind-" + re.sub(r"[^a-z0-9_-]", "-", str(key).lower())


def quantile(values: Sequence[Decimal], q: float) -> Optional[Decimal]:
    """The nearest-rank quantile: the least price that at least a share q of the values do not pass."""
    if not values:
        return None
    return values[max(0, math.ceil(q * len(values)) - 1)]


def band_of(price: Decimal) -> int:
    """The price band (0 to 9) a price falls in."""
    return max(0, min(len(EDGES) - 2, sum(1 for edge in EDGES[1:-1] if price >= edge)))


def band_name(i: int) -> str:
    if i == 0:
        return f"under {_usd(EDGES[1])}"
    if i == len(EDGES) - 2:
        return f"{_usd(EDGES[-2])} or more"
    return f"{_usd(EDGES[i])} to {_usd(EDGES[i + 1])}"


def at(price: Decimal) -> float:
    """Where a price sits on the scale, in percent of its width."""
    low, high = AXIS
    power = float(price.log10()) if price > 0 else low
    return 100 * (min(max(power, low), high) - low) / (high - low)


def payer_band(real: int) -> int:
    return next(i for i, (least, _) in enumerate(PAYER_BANDS) if real >= least)


def figures(found: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Each kind of job's figures, in the file's order."""
    read = bool((found.get("sources") or {}).get("signs"))
    out = []
    for c in found.get("categories") or []:
        rows = c.get("rows") or []
        prices = sorted(Decimal(str(r["price_usd"])) for r in rows)
        hosts: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            h = hosts.setdefault(r["host"], {"market": r["market"], "price": None, "signs": None})
            price = Decimal(str(r["price_usd"]))
            h["price"] = price if h["price"] is None else min(h["price"], price)
            if r["market"] == "x402" and r.get("signs"):
                h["signs"] = r["signs"]
        signs: Counter = Counter()
        sellers_read = []
        for h in hosts.values():
            if h["market"] != "x402":
                continue
            s = h["signs"]
            if not s:
                signs["unread"] += 1
                continue
            signs["repeat" if s["repeat_payers"] else "real" if s["real_payers"] else "none"] += 1
            sellers_read.append((h["price"], int(s["real_payers"]), int(s["repeat_payers"])))
        honest = Counter(int(r["honest"]) for r in rows)
        out.append({
            "priced": sorted((Decimal(str(r["price_usd"])), r["market"]) for r in rows),
            "key": c.get("category") or "other", "label": label(c), "lab": (c.get("category") or "other") in LABELS,
            "anchor": anchor(c.get("category") or "other"), "listings": int(c.get("listings") or len(rows)),
            "n": len(rows), "sellers": len(hosts), "markets": Counter(r["market"] for r in rows), "prices": prices,
            "honest": [honest[0], honest[1], honest[2]], "fair_offer": sum(1 for r in rows if r.get("fair_offer")),
            "with_repeat_payers": int(c.get("with_repeat_payers") or 0), "read": read,
            "x402_sellers": sum(1 for h in hosts.values() if h["market"] == "x402"),
            "signs": [signs[k] for k, _, _ in SIGNS], "sellers_read": sellers_read,
        })
    return out


def _markets(k: Dict[str, Any]) -> str:
    return " and ".join(MARKET_NAMES.get(m, m) for m in sorted(k["markets"], key=lambda m: MARKET_SLOT.get(m, 9)))


def _main_market(k: Dict[str, Any]) -> str:
    """A kind's market, the larger one's if it has two."""
    return max(sorted(k["markets"]), key=lambda m: k["markets"][m]) if k["markets"] else "x402"


def _slot(k: Dict[str, Any]) -> int:
    """The color of a kind's own marks: its market's."""
    return MARKET_SLOT.get(_main_market(k), 3)


def _plural(n: int, one: str, many: str) -> str:
    return f"{n:,} {one if n == 1 else many}"


def _read_count(k: Dict[str, Any]) -> int:
    return sum(k["signs"][:3])


def signs_said(k: Dict[str, Any]) -> str:
    """The kind's delivery signs in a few words, as the glance table and the tiles put them."""
    if not k["x402_sellers"]:
        return "MPP sellers are not read on the chain"
    if not k["read"]:
        return "not read from the chain this week"
    read = _read_count(k)
    if not read:
        return "none of its sellers could be read on the chain"
    return f"{k['signs'][0]:,} of {read:,} sellers read had a buyer come back"


# --- Pieces -----------------------------------------------------------------------------------------------------

def _thin_bar(parts: Sequence[Tuple[str, str, int]], whole: int, what: str) -> str:
    """A thin segmented bar: a part per (class, name, count) with a count, widths in proportion. It names every
    part to a screen reader; the text beside it carries the figures, hover repeats them."""
    said = "; ".join(f"{name}: {n:,}" for _, name, n in parts if n)
    inner = "".join(f'<i class="{cls}" style="flex:{n} 1 0" data-v="{n:,} · {e(_pct(n, whole))}" '
                    f'data-l="{e(what)}, {e(name)}"></i>' for cls, name, n in parts if n)
    return f'<span class="seg" role="img" aria-label="{e(what)}: {e(said)}">{inner}</span>'


def _ticks(cls: str) -> str:
    return (f'<span class="{cls}">' + "".join(f'<b style="left:{x}%">{e(t)}</b>' for t, x in TICKS) + "</span>")


# --- Every kind together --------------------------------------------------------------------------------------

def ranges_chart(kinds: Sequence[Dict[str, Any]]) -> str:
    """What a call costs in each kind of job with at least MIN_GROUP endpoints, cheapest middle price first."""
    drawn = [k for k in kinds if k["n"] >= MIN_GROUP]
    left_out = [k for k in kinds if 0 < k["n"] < MIN_GROUP]
    if len(drawn) < 2:
        return ""
    drawn.sort(key=lambda k: (quantile(k["prices"], 0.5), k["label"]))
    rows, table, slots = [], [], []
    for k in drawn:
        p = k["prices"]
        q = {name: quantile(p, share) for name, share in (("p10", .1), ("p25", .25), ("p50", .5), ("p75", .75),
                                                           ("p90", .9))}
        slot = _slot(k)
        slots.append((slot, MARKET_NAMES.get(_main_market(k), _main_market(k))))
        said = (f"middle {_usd(q['p50'])}; middle half {_usd(q['p25'])} to {_usd(q['p75'])}; middle 80% "
                f"{_usd(q['p10'])} to {_usd(q['p90'])}")
        rows.append(
            f'<div class="rng-row"><a class="rng-name" href="#{k["anchor"]}">{e(k["label"])}</a>'
            f'<span class="rng-track"><i class="rng-whisker s{slot}" style="left:{at(q["p10"]):.2f}%;'
            f'width:{at(q["p90"]) - at(q["p10"]):.2f}%"></i><i class="rng-box s{slot}" style="left:'
            f'{at(q["p25"]):.2f}%;width:{at(q["p75"]) - at(q["p25"]):.2f}%"></i>'
            + _mark("span", f"pin s{slot}", f"left:{at(q['p50']):.2f}%", said,
                    f"{k['label']}, {k['n']:,} endpoints")
            + f'<span class="rng-val" style="left:{at(q["p90"]):.2f}%">{e(_usd(q["p50"]))}</span></span></div>')
        table.append([k["label"], _markets(k), f"{k['n']:,}"] + [_usd(q[x]) for x in ("p10", "p25", "p50", "p75",
                                                                                      "p90")])
    axis = (f'<div class="rng-row rng-axis"><span class="rng-name"></span>{_ticks("rng-ticks")}</div>')
    lo, hi = drawn[0], drawn[-1]
    sentence = (f"The middle price runs from {_usd(quantile(lo['prices'], .5))} a call ({lo['label']}) to "
                f"{_usd(quantile(hi['prices'], .5))} ({hi['label']}).")
    legend = sorted(set(slots))
    note = ("The line is the middle 80% of a kind's prices, the bar the middle half, the dot the middle price "
            "(named at the right). A log scale: each step is ten times the one before. Endpoints in the running, "
            "priced as the fair pick prices them.")
    if left_out:
        note += (f" Kinds with fewer than {MIN_GROUP} endpoints are not drawn here; their figures are in the table "
                 f"below and in their own part: {', '.join(k['label'] for k in left_out)}.")
    return _figure("What a call costs, by kind of job", sentence,
                   f'<div class="rng">{"".join(rows)}{axis}</div>',
                   _legend([(f"s{s}", name) for s, name in legend]) if len(legend) > 1 else "",
                   ["Kind of job", "Market", "Endpoints", "10th percentile", "25th", "Middle", "75th",
                    "90th percentile"], table, note=note)


def glance_table(kinds: Sequence[Dict[str, Any]], found: Dict[str, Any]) -> str:
    """Every kind in one table: its size, its middle price, and a thin bar each for price honesty and delivery
    signs, its name linking to its part of the page."""
    if not kinds:
        return ""
    rows = []
    for k in kinds:
        n = k["n"]
        honesty = _thin_bar([(cls, name, k["honest"][i]) for i, cls, name in HONESTY], n,
                            f"{k['label']}, price honesty")
        if k["x402_sellers"] and k["read"] and _read_count(k):
            sellers = k["x402_sellers"]
            signs = (_thin_bar([(cls, name, k["signs"][i]) for i, (_, cls, name) in enumerate(SIGNS)], sellers,
                               f"{k['label']}, delivery signs of its sellers") + f'<span>{e(signs_said(k))}</span>')
        else:
            signs = f'<span class="muted">{e(signs_said(k)[:1].upper() + signs_said(k)[1:])}</span>'
        middle = quantile(k["prices"], .5)
        rows.append(f'<tr><td><a href="#{k["anchor"]}">{e(k["label"])}</a></td><td>{e(_markets(k))}</td>'
                    f'<td>{n:,}</td><td>{k["sellers"]:,}</td><td>{e(_usd(middle)) if middle is not None else ""}</td>'
                    f'<td class="seg-cell">{honesty}<span>{e(_pct(k["honest"][0], n, 0))} asked what it lists'
                    f'</span></td><td class="seg-cell">{signs}</td></tr>')
    endpoints = sum(k["n"] for k in kinds)
    every_host = {r["host"] for c in found.get("categories") or [] for r in c.get("rows") or []}
    honest = sum(k["honest"][0] for k in kinds)
    sentence = (f"{endpoints:,} endpoints from {len(every_host):,} sellers in {len(kinds):,} kinds of job; "
                f"{_pct(honest, endpoints)} asked what they list.")
    read = _read_hosts(found)
    if read is not None:
        sentence += f" Of the x402 sellers read on the chain, {read[0]:,} of {read[1]:,} had a buyer come back."
    legend = ('<div class="legends">' + _legend([(cls, name) for _, cls, name in HONESTY])
              + _legend([(cls, name) for _, cls, name in SIGNS]) + "</div>")
    table = ('<table class="glance"><tr><th>Kind of job</th><th>Market</th><th>Endpoints</th><th>Sellers</th>'
             '<th>Middle price</th><th>Price honesty (endpoints)</th><th>Delivery signs (sellers)</th></tr>'
             + "".join(rows) + "</table>")
    return (f'<figure class="chart"><figcaption><span class="chart-title">Each kind\'s size, price honesty and '
            f'delivery signs</span>'
            f'<span class="chart-sub">{e(sentence)}</span></figcaption>{legend}{table}'
            f'<p class="chart-note">Price honesty is each endpoint\'s, under the sheet\'s rule. Delivery signs are '
            f'each seller\'s (its host\'s), read from the Base chain over 30 days: a seller counts once in each kind. '
            f'A seller is not read when its pay-to address is shared with other hosts, is a busy one, or falls past '
            f'the hosts read.</p></figure>\n')


def _read_hosts(found: Dict[str, Any]) -> Optional[Tuple[int, int]]:
    """(x402 sellers with repeat payers, x402 sellers read) over every kind, each seller once; None when the chain
    was not read for the week's sheet."""
    if not (found.get("sources") or {}).get("signs"):
        return None
    seen: Dict[str, Dict[str, Any]] = {}
    for c in found.get("categories") or []:
        for r in c.get("rows") or []:
            if r["market"] == "x402" and r.get("signs"):
                seen[r["host"]] = r["signs"]
    return sum(1 for s in seen.values() if s["repeat_payers"]), len(seen)


def overview(kinds: Sequence[Dict[str, Any]], found: Dict[str, Any]) -> str:
    parts = ranges_chart(kinds) + glance_table(kinds, found)
    if not parts:
        return ""
    return ("<h2>Every kind of job at a glance</h2>\n<p>Drawn from every row of the signed best-buy file, not only the "
            "ten listed under each kind. Each chart's figures are in the table under it.</p>\n" + parts)


# --- One kind of job --------------------------------------------------------------------------------------------

def tiles(k: Dict[str, Any]) -> str:
    n = k["n"]
    middle = quantile(k["prices"], .5)
    if not k["x402_sellers"]:
        signs = ("Not read", "MPP sellers are not read on the chain")
    elif not k["read"]:
        signs = ("Not read", "the chain was not read for this week's sheet")
    elif not _read_count(k):
        signs = ("None read", "none of its sellers could be read on the chain")
    else:
        signs = (f"{k['signs'][0]:,} of {_read_count(k):,}", "sellers read on the chain had a buyer come back")
    found = [(_usd(middle) if middle is not None else "", "half its endpoints cost at most this a call"),
             (f"{k['sellers']:,}", f"sellers, behind {_plural(n, 'endpoint', 'endpoints')}"),
             (_pct(k["honest"][0], n, 0), f"asked what it lists: {k['honest'][0]:,} of {n:,}"),
             signs,
             (f"{k['fair_offer']:,}", ("endpoint promises" if k["fair_offer"] == 1 else "endpoints promise")
              + " to settle only on delivery")]
    return ('<div class="tiles">' + "".join(f'<div class="tile"><b>{e(big)}</b><span>{e(small)}</span></div>'
                                            for big, small in found) + "</div>")


def prices_chart(k: Dict[str, Any]) -> str:
    """How many of the kind's endpoints ask each price: a column per band, split by market when it has two."""
    if k["n"] < MIN_KIND:
        return ""
    markets = sorted(k["markets"], key=lambda m: MARKET_SLOT.get(m, 9))
    counts = {m: [0] * (len(EDGES) - 1) for m in markets}
    for price, market in k["priced"]:
        counts[market][band_of(price)] += 1
    totals = [sum(counts[m][i] for m in markets) for i in range(len(EDGES) - 1)]
    top = max(totals)
    cols = []
    for i, total in enumerate(totals):
        if not total:
            cols.append('<span class="hist-col"></span>')
            continue
        segs = "".join(f'<i class="s{MARKET_SLOT.get(m, 3)}" style="flex:{counts[m][i]} 1 0"></i>'
                       for m in markets if counts[m][i])
        cols.append('<span class="hist-col">'
                    + _mark("span", "hist-bar", f"height:{100 * total / top:.2f}%",
                            f"{total:,} endpoints · {_pct(total, k['n'])}", f"{k['label']}, {band_name(i)}",
                            inner=segs)
                    + "</span>")
    middle = quantile(k["prices"], .5)
    low, high = quantile(k["prices"], .1), quantile(k["prices"], .9)
    mark = (f'<span class="hist-mid" style="left:{at(middle):.2f}%"><span>middle {e(_usd(middle))}</span></span>')
    chart = (f'<div class="hist-wrap"><div class="hist">{"".join(cols)}{mark}</div>{_ticks("hist-axis")}</div>')
    sentence = (f"Half of its {k['n']:,} endpoints cost at most {_usd(middle)} a call; the middle 80% ask "
                f"{_usd(low)} to {_usd(high)}." if low != high else
                f"Half of its {k['n']:,} endpoints cost at most {_usd(middle)} a call; most ask {_usd(low)}.")
    head = ["Price of one call"] + ([MARKET_NAMES.get(m, m) for m in markets] if len(markets) > 1 else []) + \
        ["Endpoints", "Share"]
    table = [[band_name(i)] + ([f"{counts[m][i]:,}" for m in markets] if len(markets) > 1 else [])
             + [f"{t:,}", _pct(t, k["n"])] for i, t in enumerate(totals) if t]
    legend = _legend([(f"s{MARKET_SLOT.get(m, 3)}", MARKET_NAMES.get(m, m)) for m in markets]) \
        if len(markets) > 1 else ""
    return _figure("What a call costs", sentence, chart, legend, head, table,
                   note="A column for each band of price, two to every tenfold step, on the same scale as the chart "
                        "of every kind; the dashed line is the middle price.")


def payers_chart(k: Dict[str, Any]) -> str:
    """Price against real payers, seller by seller: a cell for each price band and band of real payers, shaded by
    the share of the kind's sellers read that sit in it."""
    found = k["sellers_read"]
    if not k["read"] or len(found) < MIN_KIND:
        return ""
    n = len(found)
    cells: Dict[Tuple[int, int], List[int]] = {}
    for price, real, repeat in found:
        cell = cells.setdefault((payer_band(real), band_of(price)), [0, 0])
        cell[0] += 1
        cell[1] += 1 if repeat else 0
    grid = []
    for row, (_, row_name) in enumerate(PAYER_BANDS):
        grid.append(f'<span class="heat-name">{e(row_name)}</span>')
        for col in range(len(EDGES) - 1):
            sellers, repeat = cells.get((row, col), (0, 0))
            if not sellers:
                grid.append('<i class="heat-empty"></i>')
                continue
            shade = 1 + max(i for i, (least, _) in enumerate(SHADES) if sellers / n >= least)
            grid.append(f'<i class="b{shade}" data-v="{_plural(sellers, "seller", "sellers")} · {repeat:,} with '
                        f'repeat payers" data-l="{e(band_name(col))}, {e(row_name)} real '
                        f'{"payer" if row_name == "1" else "payers"}"></i>')
    paid = sum(1 for _, real, _ in found if real)
    came_back = sorted(p for p, _, repeat in found if repeat)
    others = sorted(p for p, _, repeat in found if not repeat)
    sentence = (f"Of {n:,} sellers read on the chain, {paid:,} had real payers in 30 days and {len(came_back):,} had "
                f"a buyer come back.")
    if came_back and others:
        sentence += (f" At the middle, sellers whose buyers came back ask {_usd(quantile(came_back, .5))} a call; the "
                     f"others, {_usd(quantile(others, .5))}.")
    chart = (f'<div class="heat" role="img" aria-label="{e(k["label"])}: sellers by price and real payers; the '
             f'figures are in the table below">{"".join(grid)}<span class="heat-name"></span>'
             f'{_ticks("heat-axis")}</div><p class="heat-x">Price of one call (the seller\'s lowest in this kind) '
             f'across, real payers in 30 days down</p>')
    table = [[band_name(col), name, f"{cells[(row, col)][0]:,}", f"{cells[(row, col)][1]:,}"]
             for row, (_, name) in enumerate(PAYER_BANDS) for col in range(len(EDGES) - 1) if (row, col) in cells]
    unread = k["signs"][3]
    note = ("Each cell is the sellers at that price with that many real payers (payers less sweeps and self payers, "
            "rule signs-1); brighter means more of them. Shown, never ranked.")
    if unread:
        note += f" {_plural(unread, 'seller', 'sellers')} not read on the chain are left out."
    return _figure("Price and paying buyers, seller by seller", sentence, chart,
                   _legend([(f"b{i}", name) for i, (_, name) in enumerate(SHADES, start=1)]),
                   ["Price of one call", "Real payers", "Sellers", "With repeat payers"], table, note=note)


def panel(k: Dict[str, Any]) -> str:
    """The tiles and charts at the head of one kind's part of the page."""
    drawn = prices_chart(k) + payers_chart(k)
    return (f'<div class="kind-panel">{tiles(k)}'
            + (f'<div class="kind-charts">{drawn}</div>' if drawn else "") + "</div>")


def sentence(k: Dict[str, Any]) -> str:
    """The line under a kind's name."""
    head = (f"{_plural(k['listings'], 'endpoint', 'endpoints')} from {_plural(k['sellers'], 'seller', 'sellers')} in "
            f"the running")
    if not k["x402_sellers"]:
        return head + "; MPP sellers are not read on the chain."
    if not k["read"]:
        return head + "; delivery signs were not read from the chain this week."
    return head + f", {k['with_repeat_payers']:,} of them from sellers with repeat payers on the chain."


def notice(found: Dict[str, Any], newest_signs: Optional[Dict[str, Any]] = None) -> str:
    """A line at the top when the chain was not read for the week's x402 sheet: the payer columns are then empty
    because nothing was read, not because no one paid."""
    has_x402 = any(r["market"] == "x402" for c in found.get("categories") or [] for r in c.get("rows") or [])
    if not has_x402 or (found.get("sources") or {}).get("signs"):
        return ""
    sheet = next((p["sheet"] for p in (found.get("sources") or {}).get("picks") or [] if p.get("market") == "x402"),
                 None)
    out = ("<p class=\"notice\">The delivery signs were not read from the chain for this week's x402 sheet"
           + (f" (<code>{e(sheet)}</code>)" if sheet else "")
           + ", so the payer columns below are empty: not read, not zero.")
    if newest_signs and newest_signs.get("file"):
        signed = (newest_signs.get("sheet") or {}).get("id") or ""
        out += (f" The newest signs in the book are for the sheet <code>{e(signed)}</code>: "
                f"<a href=\"../{e(newest_signs['file'])}\">{e(newest_signs['file'])}</a>.")
    return out + " They are read again with the next weekly sheet.</p>\n"
