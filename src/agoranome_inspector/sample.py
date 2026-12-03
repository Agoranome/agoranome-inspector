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

"""The week's sample below the bar ("Improving the Inspector's open sheet", S7, 3 Dec 2026).

The x402 sheet asks only listings with 3 or more payers in 30 days: on 30 Nov 2026 that was 3,796 of 91,149. Whether
the listings under the bar behave like those above it was not known. Each x402 run now draws 300 listings at random
from those with 1 or 2 payers (by the SHA-256 of the run's id and each resource, so a seller can't place itself in
the draw) and asks them exactly as the sheet's are asked, under the same rule.

They are signed apart, as a `sample` entry and samples/<id>.json, a sheet in every other way, so the verifier judges
every row again. They are in no figure of the sheet: not its summary, its charts, its pick table, its best buys, its
operators or its change log, and not in index.json's coverage. Only how many were drawn from how many is published,
never a payer count.
"""

from pathlib import Path
from typing import Any, Dict, List, Optional

from agoranome_inspector import sheet as sheet_lib
from agoranome_inspector.book import Book, entries_of
from agoranome_inspector.canonical import sha256_hex

SUFFIX = "-sample"
DIR = "samples"


def build(found: Dict[str, Any], min_payers: int = sheet_lib.REAL_DEMAND_PAYERS) -> Optional[Dict[str, Any]]:
    """The sample sheet from a run file, or None when the run drew none."""
    drawn = found.get("sample")
    if not drawn or not drawn.get("drawn"):
        return None
    index = {k: v for k, v in (found.get("index") or {}).items() if k != "left"}
    built = sheet_lib.build(found["id"] + SUFFIX, drawn["drawn"], drawn["seen"], index=index, probe=drawn["probe"],
                            min_payers=1, categories_rule=found.get("categories"))
    built["selection"] = {**built["selection"], "under_payers_30d": min_payers,
                          "sample": {"seed": drawn["seed"], "pool": drawn["pool"], "drawn": len(drawn["drawn"]),
                                     "how": ("the listings with fewer payers than the bar (1 to "
                                             f"{min_payers - 1} in 30 days), one per resource, ordered by "
                                             "sha256(seed + newline + resource); the first `drawn` are asked")}}
    return built


def publish(site: Path, book: Book, built: Dict[str, Any], of: Dict[str, Any], signer,
            time: Optional[str] = None) -> Dict[str, Any]:
    """Write the sample and its table, and put them into the book, naming the sheet of the same run."""
    if any(e["body"].get("id") == built["id"] for e in entries_of("sample", book.entries())):
        raise RuntimeError(f"sample {built['id']} is already in the book")
    file, csv_file = f"{DIR}/{built['id']}.json", f"{DIR}/{built['id']}.csv"
    (site / DIR).mkdir(parents=True, exist_ok=True)
    data = sheet_lib.to_bytes(built)
    (site / file).write_bytes(data)
    table = sheet_lib.to_csv(built).encode("utf-8")
    (site / csv_file).write_bytes(table)
    s = built["selection"]["sample"]
    return book.append(signer, "sample", {
        "id": built["id"], "market": sheet_lib.market_of(built), "rule": built["rule"], "file": file,
        "sha256": sha256_hex(data), "root": sheet_lib.root(built), "rows": len(built["rows"]),
        "summary": built["summary"], "csv": {"file": csv_file, "sha256": sha256_hex(table)},
        "of": {"seq": of["seq"], "id": of["body"]["id"]}, "pool": s["pool"], "drawn": s["drawn"],
        "under_payers_30d": built["selection"]["under_payers_30d"],
    }, time=time)


def check(entry: Dict[str, Any], built: Dict[str, Any], entries: List[Dict[str, Any]]) -> List[str]:
    """What the sample entry states beyond a sheet's: the sheet it goes with, and the draw as the file states it."""
    b, problems = entry["body"], []
    of = next((e for e in entries if e.get("seq") == (b.get("of") or {}).get("seq")), None)
    if of is None or of.get("kind") != "sheet" or of["body"].get("id") != (b.get("of") or {}).get("id") \
            or b.get("id") != of["body"]["id"] + SUFFIX:
        problems.append("it does not name the sheet of its run")
    s = (built.get("selection") or {}).get("sample") or {}
    if (s.get("pool"), s.get("drawn"), built["selection"].get("under_payers_30d")) != (
            b.get("pool"), b.get("drawn"), b.get("under_payers_30d")) or s.get("drawn") != len(built.get("rows") or []):
        problems.append("the draw it states is not the file's")
    return problems


def line(body: Dict[str, Any]) -> str:
    """The sample in words, from its book entry (the page's section and llms.txt)."""
    s = body["summary"]
    asked = body["rows"] - s.get("answer", {}).get("not_asked", 0)
    payable = s.get("answer", {}).get("payable", 0)
    as_listed = (s.get("matches_listing") or {}).get("true", 0)
    text = (f"{body['drawn']:,} listings drawn at random from the {body['pool']:,} with 1 to "
            f"{body['under_payers_30d'] - 1} payers in 30 days, asked the same way: {asked:,} were asked, "
            f"{payable:,} gave an offer an agent can pay")
    if payable:
        text += f", and {as_listed:,} of those asked what they list ({100 * as_listed / payable:.1f}%)"
    return text + "."
