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

"""One run of the measurer: read the index, choose the listings with real demand, ask each one unpaid.

A listing whose first answer differs from its listing in a way that counts against the seller (a higher price,
a missing option, another pay-to address) is asked again a few seconds later, and the rule holds a difference
against the seller only when both answers give it. When the price was higher and the offer gives an example input,
the second ask sends that example: an endpoint priced by its input quotes its ceiling to an empty request.

Politeness: one request at a time to any host, a pause between a host's listings, at most `per_host` listings
of a host (its busiest first), hosts in order of demand, and a time budget for the whole run. A listing the run
did not reach is kept as not asked, never dropped, so the sheet says how much of the market it covers.

The run file this writes is private: it holds the index's demand counts, which the published sheet leaves out
unless told otherwise (see bazaar.py).
"""

import hashlib
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from agoranome_inspector.bazaar import IndexReader, REAL_DEMAND_PAYERS, select
from agoranome_inspector.fetch import SafeFetcher
from agoranome_inspector.probe import ask, ask_with, probe
from agoranome_inspector.rule2 import judge, needs_confirmation, wants_example

logger = logging.getLogger("inspector.measure")

RUN_KIND = "agoranome.x402-run"


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


SAMPLE = 300                     # listings under the bar drawn and asked each x402 run (S7)


@dataclass
class Settings:
    concurrency: int = 16          # hosts asked at the same time
    per_host: int = 100            # listings of one host asked in one run, busiest first
    host_pause: float = 0.5        # seconds between two requests to the same host
    budget_seconds: float = 3 * 3600
    retry_pause: float = 2.0
    confirm_pause: float = 5.0     # before asking again an endpoint whose offer differs from its listing
    min_payers: int = REAL_DEMAND_PAYERS
    # None: a host's busiest `per_host` listings every run (x402, where the index states demand). A number: the run's
    # turn, and a host with more listings than `per_host` is asked a window of them that moves on by `per_host` each
    # turn (MPP, whose catalog states no demand: on 30 Nov 2026 the same first 100 of mpp.orthogonal.com's 580 were
    # asked every week and 480 never were).
    rotate: Optional[int] = None
    # Listings under the bar (1 or 2 payers in 30 days) drawn at random each x402 run and asked the same way, signed
    # apart as the week's sample and in no figure of the sheet (S7, 3 Dec 2026). 0 draws none.
    sample: int = SAMPLE
    sample_budget_seconds: float = 1800.0


def window(listings: int, per_host: int, rotate: Optional[int]) -> Optional[int]:
    """Where a host's window of `per_host` listings starts this turn, or None when every listing fits (or the run
    does not rotate). The window wraps past the end, so every listing is asked within ceil(listings / per_host)
    turns."""
    if rotate is None or per_host <= 0 or listings <= per_host:
        return None
    return (rotate * per_host) % listings


def take(mine: List[Dict[str, Any]], per_host: int, rotate: Optional[int]) -> List[Dict[str, Any]]:
    start = window(len(mine), per_host, rotate)
    if start is None:
        return mine[:max(per_host, 0)]
    return (mine + mine)[start:start + per_host]


Asker = Callable[[Dict[str, Any]], Dict[str, Any]]
ExampleAsker = Callable[[Dict[str, Any], Dict[str, Any]], Dict[str, Any]]


def ask_all(listings: List[Dict[str, Any]], fetcher: SafeFetcher, settings: Settings,
            sleep: Callable[[float], None] = time.sleep, monotonic: Callable[[], float] = time.monotonic,
            clock: Callable[[], str] = _now, *, asker: Optional[Asker] = None, again: Optional[Asker] = None,
            again_with: Optional[ExampleAsker] = None,
            judge_fn: Callable[[List[Dict[str, Any]], Optional[Dict[str, Any]]], Dict[str, Any]] = judge
            ) -> Dict[str, Dict[str, Any]]:
    """Ask every listing it can within the budget; returns what each answered, keyed by resource. `asker` asks a
    listing (with its retry), `again` asks it once more to confirm, `again_with` asks it once more with the
    example request its offer gave (an answer from `asker` carries it under "_example", which is taken out here),
    `judge_fn` is the market's rule; the defaults are x402's."""
    asker = asker or (lambda listing: probe(fetcher, listing["resource"], retry_pause=settings.retry_pause,
                                            sleep=sleep, clock=clock, keep_example=True))
    again = again or (lambda listing: ask(fetcher, listing["resource"]))
    again_with = again_with or (lambda listing, example: ask_with(fetcher, listing["resource"], example))
    by_host: Dict[str, List[Dict[str, Any]]] = {}
    for listing in listings:
        by_host.setdefault(listing["host"], []).append(listing)
    order = sorted(by_host, key=lambda h: (-sum(x.get("payers_30d", 0) for x in by_host[h]), h))
    deadline = monotonic() + settings.budget_seconds
    seen: Dict[str, Dict[str, Any]] = {}

    def one_host(host: str) -> None:
        mine = sorted(by_host[host], key=lambda x: (-x.get("payers_30d", 0), -x.get("calls_30d", 0), x["resource"]))
        for i, listing in enumerate(take(mine, settings.per_host, settings.rotate)):
            if monotonic() >= deadline:
                return
            if i:
                sleep(settings.host_pause)
            try:
                found = asker(listing)
                example = found.pop("_example", None)
                verdict = judge_fn(listing["listed"], found)
                if needs_confirmation(verdict):
                    sleep(settings.confirm_pause)
                    second = again_with(listing, example) if example and wants_example(verdict) else again(listing)
                    found["again"] = {"at": clock(), **second}
                seen[listing["resource"]] = found
            except Exception as e:   # one listing lost must not stop the host's others
                logger.warning(f"probe of {listing['resource']} failed: {type(e).__name__}")

    with ThreadPoolExecutor(max_workers=max(1, settings.concurrency)) as pool:
        list(pool.map(one_host, order))
    return seen


def left_since(previous: Optional[Dict[str, Any]], chosen: List[Dict[str, Any]], listings: List[Dict[str, Any]],
               min_payers: int) -> Optional[Dict[str, Any]]:
    """Where the listings on the sheet before that are not chosen now went, in two totals: no longer in the index,
    or still listed but under the bar of payers. Never a reason per listing: the payer counts stay private."""
    if not previous or not previous.get("rows"):
        return None
    before = {r["resource"] for r in previous["rows"]}
    gone = before - {x["resource"] for x in chosen}
    listed = {x["resource"] for x in listings if x.get("resource")}
    return {"since": previous.get("id"), "left": len(gone), "not_in_index": len(gone - listed),
            "under_bar": len(gone & listed), "min_payers_30d": min_payers}


def under_bar(listings: List[Dict[str, Any]], chosen: List[Dict[str, Any]], min_payers: int
              ) -> List[Dict[str, Any]]:
    """The listings with at least one payer but fewer than the bar, one per resource (the busiest copy), leaving out
    any resource the sheet already has."""
    taken = {x["resource"] for x in chosen}
    best: Dict[str, Dict[str, Any]] = {}
    for x in listings:
        r = x.get("resource")
        if not r or r in taken or not 1 <= int(x.get("payers_30d") or 0) < min_payers:
            continue
        kept = best.get(r)
        if kept is None or (x["payers_30d"], x.get("calls_30d", 0)) > (kept["payers_30d"], kept.get("calls_30d", 0)):
            best[r] = x
    return sorted(best.values(), key=lambda x: x["resource"])


def draw(pool: List[Dict[str, Any]], n: int, seed: str) -> List[Dict[str, Any]]:
    """`n` listings drawn from the pool by the SHA-256 of the seed and each resource: random to any seller, the
    same for anyone who draws again from the same pool and seed."""
    if n <= 0:
        return []
    key = lambda x: hashlib.sha256(f"{seed}\n{x['resource']}".encode("utf-8")).hexdigest()   # noqa: E731
    return sorted(sorted(pool, key=key)[:n], key=lambda x: x["resource"])


def run(run_id: Optional[str] = None, *, reader: Optional[IndexReader] = None,
        fetcher: Optional[SafeFetcher] = None, settings: Optional[Settings] = None,
        clock: Callable[[], str] = _now, previous: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Read the index, choose, ask. The result is the private run file. With the market's sheet before, the run
    also counts where the listings that left it went (`index.left`)."""
    settings = settings or Settings()
    reader = reader or IndexReader()
    fetcher = fetcher or SafeFetcher()
    read_at = clock()
    index = reader.read()
    chosen = select(index["listings"], settings.min_payers)
    started = clock()
    seen = ask_all(chosen, fetcher, settings, clock=clock)
    ended = clock()
    left = left_since(previous, chosen, index["listings"], settings.min_payers)
    sample = None
    if settings.sample > 0:
        pool = under_bar(index["listings"], chosen, settings.min_payers)
        seed = run_id or f"x402-{started[:10]}"
        drawn = draw(pool, settings.sample, seed)
        sample_started = clock()
        sample_seen = ask_all(drawn, fetcher, replace(settings, budget_seconds=min(
            settings.budget_seconds, settings.sample_budget_seconds)), clock=clock)
        sample = {"seed": seed, "pool": len(pool), "drawn": drawn, "seen": sample_seen,
                  "probe": {"started": sample_started, "ended": clock(), "asked": len(sample_seen),
                            "chosen": len(drawn)}}
    from agoranome_inspector import categories

    return {
        "kind": RUN_KIND,
        "id": run_id or f"x402-{started[:10]}",
        "categories": categories.RULE,
        "index": {"url": index["url"], "read_at": read_at, "total_reported": index["total_reported"],
                  "complete": index["complete"], "digest": index["digest"], "listings": len(index["listings"]),
                  **({"left": left} if left else {})},
        "probe": {"started": started, "ended": ended, "user_agent": fetcher.user_agent,
                  "per_host": settings.per_host, "budget_seconds": int(settings.budget_seconds),
                  "asked": len(seen), "chosen": len(chosen)},
        "listings": chosen,
        "seen": seen,
        **({"sample": sample} if sample is not None else {}),
    }
