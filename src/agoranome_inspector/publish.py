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

"""Publishing: write a sheet and its change log as plain files and put both into the open book.

The published site is a directory any static host can serve:

  book.jsonl            the open book
  head.json             the newest entry's seq, hash and time, for anyone who wants to keep it
  sheets/<id>.json      a sheet, canonical JSON
  sheets/<id>.csv       the same rows as a table
  changes/<id>.json     what changed since the sheet before
  links/<id>.json       operators linked across hosts and markets
  picks/<id>.json       the sheet's pick table: what the fair pick ranks (pick.py)
  pledge.json           the 15% pledge as the lab's ledger states it, from the newest pledge entry
  shelves.json          the shelf report card, from the newest shelf entry
  index.html            the page for people, in agoranome.com's theme: the newest summary, every sheet, how to
                        verify (style.css and mark.svg beside it, from theme.py)

Nothing published holds a secret or the index's demand counts (unless the sheet was built to show them).
"""

import html
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from agoranome_inspector import archive
from agoranome_inspector import changes as changes_lib
from agoranome_inspector import charts
from agoranome_inspector import links as links_lib
from agoranome_inspector import machine
from agoranome_inspector import pick as pick_lib
from agoranome_inspector import restate as restate_lib
from agoranome_inspector import sheet as sheet_lib
from agoranome_inspector import theme
from agoranome_inspector.book import Book, entries_of
from agoranome_inspector.canonical import canonical, sha256_hex
from agoranome_inspector.keys import Signer
from agoranome_inspector.sheet import LICENCE

BOOK = "book.jsonl"
HEAD = "head.json"
PLEDGE = "pledge.json"
SHELVES = "shelves.json"
ACCOUNTS = "accounts.json"
DISPUTES = "disputes.json"
GATES = "gates.json"


def _write(path: Path, data: bytes) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return sha256_hex(data)


def write_head(site: Path, book: Book) -> Dict[str, Any]:
    last = book.entries()[-1]
    head = {"seq": last["seq"], "hash": last["hash"], "time": last["time"], "kid": last["sig"]["kid"]}
    (site / HEAD).write_text(json.dumps(head, indent=2) + "\n", encoding="utf-8")
    return head


def load_sheet(site: Path, entry: Dict[str, Any]) -> Dict[str, Any]:
    """A sheet the book already holds, read from the site (or its release asset, once moved: archive.py) after its
    hash is checked against the book."""
    data = archive.read_site(site, entry["body"]["file"])
    if sha256_hex(data) != entry["body"]["sha256"]:
        raise RuntimeError(f"{entry['body']['file']} on disk does not match the book")
    return json.loads(data)


def previous_sheet(site_dir: str, market: str) -> Optional[Dict[str, Any]]:
    """The last sheet of a market the site's book holds, read and checked against the book; None if there is none."""
    site = Path(site_dir)
    if not (site / BOOK).exists():
        return None
    same = [e for e in entries_of("sheet", Book(str(site / BOOK)).entries())
            if sheet_lib.market_of(e["body"]) == market]
    return load_sheet(site, same[-1]) if same else None


def publish(site_dir: str, sheet: Dict[str, Any], signer: Signer, time: Optional[str] = None,
            words: Optional[Dict[str, List[str]]] = None) -> Dict[str, Any]:
    """Write the sheet, its table and its change log, and put them into the book. A sheet id is published once.
    With the words each listing had the same day (from the run), the sheet's pick table goes in too."""
    site = Path(site_dir)
    book = Book(str(site / BOOK))
    if not book.entries():
        book.open(signer, time=time)
    sheets = entries_of("sheet", book.entries())
    market = sheet_lib.market_of(sheet)
    if any(e["body"]["id"] == sheet["id"] for e in sheets):
        raise RuntimeError(f"sheet {sheet['id']} is already in the book; publish a correction under a new id")
    sheet_file = f"sheets/{sheet['id']}.json"
    csv_file = f"sheets/{sheet['id']}.csv"
    sheet_sha = _write(site / sheet_file, sheet_lib.to_bytes(sheet))
    csv_sha = _write(site / csv_file, sheet_lib.to_csv(sheet).encode("utf-8"))
    entry = book.append(signer, "sheet", {
        "id": sheet["id"],
        "market": market,
        "rule": sheet["rule"],
        "file": sheet_file,
        "sha256": sheet_sha,
        "root": sheet_lib.root(sheet),
        "rows": len(sheet["rows"]),
        "summary": sheet["summary"],
        "csv": {"file": csv_file, "sha256": csv_sha},
    }, time=time)
    out = {"sheet": entry}
    same_market = [e for e in sheets if sheet_lib.market_of(e["body"]) == market]
    if same_market:
        before = load_sheet(site, same_market[-1])
        log = changes_lib.diff(before, sheet)
        log_file = f"changes/{sheet['id']}.json"
        log_sha = _write(site / log_file, canonical(log) + b"\n")
        out["changes"] = book.append(signer, "changes", {
            "market": market, "from": log["from"], "to": log["to"], "file": log_file, "sha256": log_sha, "counts": log["counts"],
        }, time=time)
    newest: Dict[str, Dict[str, Any]] = {}
    for e in entries_of("sheet", book.entries()):
        newest[sheet_lib.market_of(e["body"])] = e
    sheets_now = [sheet if e["body"]["id"] == sheet["id"] else load_sheet(site, e)
                  for e in sorted(newest.values(), key=lambda e: e["seq"])]
    found = links_lib.build(sheets_now, sheet["id"])
    links_file = f"links/{sheet['id']}.json"
    links_sha = _write(site / links_file, canonical(found) + b"\n")
    out["links"] = book.append(signer, "links", {
        "from": found["from"], "file": links_file, "sha256": links_sha, "counts": found["counts"],
    }, time=time)
    if words is not None:
        out["pick"] = publish_pick(site, book, out["sheet"], sheet, words, signer, time=time)
    out["head"] = write_head(site, book)
    write_index(site, book)
    return out


def restate(site_dir: str, sheet_id: str, rule: str, signer: Signer, time: Optional[str] = None) -> Dict[str, Any]:
    """Judge a published sheet again under a newer rule and put the restatement into the book beside it. The sheet
    itself is not touched. A sheet is restated under a rule once."""
    site = Path(site_dir)
    book = Book(str(site / BOOK))
    entries = book.entries()
    sheet_entry = next((e for e in entries_of("sheet", entries) if e["body"]["id"] == sheet_id), None)
    if sheet_entry is None:
        raise RuntimeError(f"the book holds no sheet {sheet_id}")
    if any(e["body"]["sheet"]["id"] == sheet_id and e["body"]["rule"]["to"] == rule
           for e in entries_of("restatement", entries)):
        raise RuntimeError(f"sheet {sheet_id} is already restated under {rule}")
    sheet = load_sheet(site, sheet_entry)
    found = restate_lib.build(sheet, rule)
    file = restate_lib.file_for(sheet_id, rule)
    sha = _write(site / file, restate_lib.to_bytes(found))
    entry = book.append(signer, "restatement", {
        "sheet": {"seq": sheet_entry["seq"], "id": sheet_id},
        "market": found["market"],
        "rule": found["rule"],
        "file": file,
        "sha256": sha,
        "headline": found["headline"],
        "summary": found["summary"]["after"],
        "changed": len(found["changed"]),
    }, time=time)
    write_head(site, book)
    write_index(site, book)
    return entry


def restate_pick(site_dir: str, sheet_id: str, rule: str, signer: Signer,
                 time: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The pick table of a restated sheet, built again from the restated verdicts with the words of the sheet's own
    table, and signed beside it (picks/<id>.<rule>.json). Only for its market's newest sheet: every reader ranks by
    the market's newest pick entry, so a restated table for an older sheet would replace a newer one. None when
    there is nothing to do: the sheet has no pick table, is not its market's newest, or its table is restated
    already."""
    site = Path(site_dir)
    book = Book(str(site / BOOK))
    entries = book.entries()
    restatement = next((e for e in reversed(entries_of("restatement", entries))
                        if e["body"]["sheet"]["id"] == sheet_id and e["body"]["rule"]["to"] == rule), None)
    if restatement is None:
        raise RuntimeError(f"sheet {sheet_id} is not restated under {rule}")
    picks = [e for e in entries_of("pick", entries) if (e["body"].get("sheet") or {}).get("id") == sheet_id]
    own = next((e for e in picks if not e["body"].get("restatement")), None)
    if own is None or any((e["body"].get("restatement") or {}).get("rule") == rule for e in picks):
        return None
    sheet_entry = next(e for e in entries_of("sheet", entries) if e["body"]["id"] == sheet_id)
    newest = [e for e in entries_of("sheet", entries)
              if sheet_lib.market_of(e["body"]) == sheet_lib.market_of(sheet_entry["body"])][-1]
    if newest["seq"] != sheet_entry["seq"]:
        return None
    data = (site / own["body"]["file"]).read_bytes()
    if sha256_hex(data) != own["body"]["sha256"]:
        raise RuntimeError(f"{own['body']['file']} does not match the book")
    words = {r["resource"]: r["words"] for r in json.loads(data)["rows"]}
    again = restate_lib.judged(load_sheet(site, sheet_entry), rule)
    found = pick_lib.table(again, words, {"rule": rule, "file": restatement["body"]["file"]})
    pick_file = restate_lib.pick_file_for(sheet_id, rule)
    pick_sha = _write(site / pick_file, canonical(found) + b"\n")
    entry = book.append(signer, "pick", {
        "rule": found["rule"], "market": found["market"], "sheet": {"seq": sheet_entry["seq"], "id": sheet_id},
        "file": pick_file, "sha256": pick_sha, "rows": len(found["rows"]), "left_out": found["left_out"],
        "restatement": {"seq": restatement["seq"], "rule": rule, "replaces": own["body"]["file"]},
    }, time=time)
    write_head(site, book)
    write_index(site, book)
    return entry


def restated_view(entries: List[Dict[str, Any]], sheet_entry: Dict[str, Any]) -> Dict[str, Any]:
    """A sheet entry as the page shows it: with the counts of its newest restatement, when it has one (the sheet
    and its own entry are unchanged; the page says it is restated and links both)."""
    found = [e for e in entries_of("restatement", entries)
             if (e["body"].get("sheet") or {}).get("seq") == sheet_entry["seq"]]
    if not found:
        return sheet_entry
    r = found[-1]["body"]
    return {**sheet_entry, "body": {**sheet_entry["body"], "summary": r["summary"], "rule": r["rule"]["to"],
                                    "restated": {**r, "published_summary": sheet_entry["body"]["summary"],
                                                 "time": found[-1]["time"]}}}


def publish_pick(site: Path, book: Book, sheet_entry: Dict[str, Any], sheet: Dict[str, Any],
                 words: Dict[str, List[str]], signer: Signer, time: Optional[str] = None) -> Dict[str, Any]:
    """The sheet's pick table (pick.py), written to the site and put into the book."""
    found = pick_lib.table(sheet, words)
    pick_file = f"picks/{sheet['id']}.json"
    pick_sha = _write(site / pick_file, canonical(found) + b"\n")
    return book.append(signer, "pick", {
        "rule": found["rule"], "market": found["market"], "sheet": {"seq": sheet_entry["seq"], "id": sheet["id"]},
        "file": pick_file, "sha256": pick_sha, "rows": len(found["rows"]), "left_out": found["left_out"],
    }, time=time)


ANSWER_WORDS = {
    "payable": "gave an offer an agent can pay", "unreadable_offer": "answered 402 with no usable offer",
    "no_payment_asked": "answered without asking for payment", "gone": "gone (404 or 410)",
    "http_4xx": "refused the request", "http_5xx": "failed with a server error", "unreachable": "unreachable",
    "declined": "not asked (not public https)", "not_asked": "not reached in this run", "other": "other",
    "wants_input": "wanted a valid request before quoting a price (not judged)",
}


MARKET_WORDS = {
    "x402": ("x402", "Every listing in Coinbase's x402 Bazaar with 3 or more payers in 30 days"),
    "mpp": ("MPP", "Every paid endpoint in the public MPP catalog at mpp.dev (the catalog states no demand), each "
                   "asked with the example request its own OpenAPI document gives, when it gives one"),
}


CHANGE_WORDS = (
    ("joined", "joined the sheet"), ("left", "left it"), ("price_raised", "raised the price asked"),
    ("price_cut", "cut it"), ("listed_price_changed", "changed the price their listing states"),
    ("pay_to_changed", "changed the address they ask payment to"), ("went_dark", "stopped giving a payable offer"),
    ("came_back", "came back"), ("verdict_changed", "changed verdict"),
)


def _changes_line(entries: List[Dict[str, Any]], body: Dict[str, Any]) -> str:
    """What changed since the market's sheet before, from the change log the book signed for this sheet."""
    e = html.escape
    log = next((x for x in reversed(entries_of("changes", entries)) if x["body"].get("to") == body["id"]), None)
    if log is None:
        return ""
    counts = log["body"].get("counts") or {}
    said = [f"{counts[k]:,} {words}" for k, words in CHANGE_WORDS if counts.get(k)]
    if not said:
        return (f"<p><strong>What changed since {e(log['body']['from'])}:</strong> nothing the change log counts. "
                f"<a href=\"{e(log['body']['file'])}\">The change log</a>.</p>\n")
    return (f"<p><strong>What changed since {e(log['body']['from'])}:</strong> {e('; '.join(said))}. "
            f"<a href=\"{e(log['body']['file'])}\">Every change, listing by listing</a>.</p>\n")


def _coverage_line(cover: Optional[Dict[str, Any]]) -> str:
    """How much of its index a sheet covers, and where the listings that left it went (S6, 3 Dec 2026)."""
    if not cover:
        return ""
    e = html.escape
    where = "Coinbase's index" if "coinbase" in str(cover.get("index") or "") else "the index"
    text = (f"<strong>{cover['rows']:,}</strong> of the {cover['index_listings']:,} listings in {e(where)} "
            f"({e(cover['share'])}) had {cover['min_payers_30d']} or more payers in 30 days. Only they are on the "
            "sheet.")
    left = cover.get("left") or {}
    if left.get("left"):
        text += (f" Of the {left['left']:,} that left the sheet since {e(str(left.get('since')))}: "
                 f"{e(machine.left_words(left))}.")
    return f"<p>{text}</p>\n"


def _sample_section(entries: List[Dict[str, Any]]) -> str:
    """The newest sample below the bar (sample.py, S7): its own section, never in a figure above it."""
    from agoranome_inspector import sample as sample_lib

    found = entries_of("sample", entries)
    if not found:
        return ""
    e = html.escape
    b = found[-1]["body"]
    return (f"<h2>Below the bar: a sample</h2>\n<p>With sheet {e(b['of']['id'])}: "
            f"{e(sample_lib.line(b))} They are signed apart, in <a href=\"{e(b['file'])}\">{e(b['file'])}</a> "
            f"(<a href=\"{e(b['csv']['file'])}\">CSV</a>), and are in no figure, chart, pick table or best buy on "
            "this page. The draw is by the SHA-256 of the run's id and each listing, so no seller can place itself "
            "in it.</p>\n")


def _programs_section(index: Optional[Dict[str, Any]]) -> str:
    """Where a program starts: the front door, and one seller's rows with their proofs."""
    if not index:
        return ""
    e = html.escape
    folders = ", ".join(f"<code>{e(item['rows_by_host']['file'])}</code>" for item in index["markets"].values())
    return ("<h2>For programs</h2>\n<p><a href=\"index.json\">index.json</a> names the newest sheet of each market "
            "with its files, hashes, Merkle root and book entry, and where every other file is; "
            "<a href=\"llms.txt\">llms.txt</a> says the same in words. One seller's rows on the newest sheet, each "
            f"with its Merkle proof and the signed entries that prove it, are at {folders}: a record that "
            "<code>agoranome-inspector verify-record</code> checks alone. Each sheet is also described as a "
            "<a href=\"https://mlcommons.org/croissant/\">Croissant</a> dataset in <code>croissant/</code>.</p>\n")


def _market_section(body: Dict[str, Any], changes: str = "") -> str:
    e = html.escape
    s = body["summary"]
    name, who = MARKET_WORDS.get(sheet_lib.market_of(body), (sheet_lib.market_of(body), "Every listing"))
    answers = "".join(f"<li>{n:,} {e(ANSWER_WORDS.get(k, k))}</li>" for k, n in sorted(
        s.get("answer", {}).items(), key=lambda kv: -kv[1]))
    payable = s.get("answer", {}).get("payable", 0)
    price = s.get("price", {})
    pay_to = s.get("pay_to", {})
    restated = body.get("restated")
    note = ""
    if restated:
        head = restated["headline"]
        rules = restated["rule"]
        why = restate_lib.WHY.get((rules["from"], rules["to"]), "")
        note = (f"<p class=\"note\"><strong>Restated.</strong> Published under rule <code>{e(rules['from'])}"
                f"</code>, this sheet counted {head['before']['differ']:,} of {head['rows']:,} listings "
                f"({e(head['before']['share'])}) as differing from their listing. Judged again under "
                f"<code>{e(rules['to'])}</code> on {e(restated['time'][:10])}, {head['after']['differ']:,} "
                f"({e(head['after']['share'])}) do, and the figures below are those. {e(why)} "
                f"<a href=\"{e(restated['file'])}\">The restatement and every row it changed</a>.</p>\n")
    if sheet_lib.market_of(body) == "mpp":
        detail = f"""<p>Of the {payable:,} payable challenges, {price.get('as_listed', 0) + price.get('below_listed', 0):,}
asked no more than the catalog's price and {price.get('above_listed', 0):,} asked more;
{price.get('not_listed', 0):,} are priced by the request (dynamic) and not judged on price;
{price.get('varies', 0):,} varied between two asks and are not held against anyone. The catalog names no recipient,
so the recipient each challenge names is recorded, not judged.</p>
"""
    elif "floating" in s:
        floating = s.get("floating") or {}
        detail = f"""<p>Price is judged in dollars (USDC). Of the {payable:,} payable offers,
{price.get('as_listed', 0) + price.get('below_listed', 0):,} asked no more than their listed dollar price and
{price.get('above_listed', 0):,} asked more; {price.get('listed_option_missing', 0):,} no longer offered the dollar
option their listing names; {pay_to.get('different', 0):,} named a pay-to address other than the listed one;
{price.get('input_priced', 0):,} quoted more only to an empty request and their listed price to their own example
request (priced by input, not judged); {price.get('varies', 0) + pay_to.get('varies', 0):,} verdicts varied between
two asks and are not held against anyone. In other tokens, whose dollar value moves, {floating.get('above_listed', 0):,}
asked more than listed in the token's own units: reported, never judged. A difference from the listing can mean the
listing is out of date. {s.get('fair_offer', 0):,} carried a Fair Offer block.</p>
"""
    else:
        detail = f"""<p>Of the {payable:,} payable offers, {price.get('as_listed', 0) + price.get('below_listed', 0):,} asked no more than
their listed price and {price.get('above_listed', 0):,} asked more; {pay_to.get('different', 0):,} named a pay-to
address other than the listed one; {price.get('varies', 0) + pay_to.get('varies', 0):,} verdicts varied between two
asks and are not held against anyone. A difference from the listing can mean the listing is out of date.
{s.get('fair_offer', 0):,} carried a Fair Offer block.</p>
"""
    asked_line = ""
    not_asked = s.get("answer", {}).get("not_asked", 0)
    if not_asked:
        asked = s.get("rows", 0) - not_asked
        rotation = ((body.get("probe") or {}).get("rotation") or {}).get("hosts") or {}
        turn = (f" A host with more than {body['probe']['per_host']:,} listings is asked a different "
                f"{body['probe']['per_host']:,} of them each week, so every listing is asked in turn "
                f"({len(rotation):,} such {'host' if len(rotation) == 1 else 'hosts'} this run)."
                if rotation else "")
        asked_line = (f"<p>Of the {asked:,} listings asked in this run, {payable:,} "
                      f"({_share(payable, asked)}) gave an offer an agent can pay; {not_asked:,} were not reached."
                      f"{turn}</p>\n")
    return f"""<h2>{e(name)}: sheet {e(body['id'])}</h2>
<p>{e(who)}, asked without paying (twice when an answer differs from the listing) and judged by the published rule
<code>{e(body['rule'])}</code>. {s.get("rows", 0):,} listings from {s.get("hosts", 0):,} sellers. What they answered:</p>
{note}<ul>{answers}</ul>
{asked_line}{detail}{changes}"""


def _share(part: int, whole: int) -> str:
    return f"{100 * part / whole:.1f}%" if whole else "0%"


def _dated(path: Path) -> str:
    found = re.search(r"\d{4}-\d{2}-\d{2}", path.name)
    return found.group(0) if found else ""


def _beside_section(site: Path) -> str:
    """Links to what is published beside the book, never in it: the week's note, the buyer test of Agoranome's own
    listings and the verdict studies. Each was on the site and linked from nowhere until 3 Dec 2026."""
    e = html.escape
    links = []
    notes = sorted(site.glob("notes/*.md"), key=lambda p: (_dated(p), p.name))
    if notes:
        links.append(f"<a href=\"notes/{e(notes[-1].name)}\">the note on the week of {e(_dated(notes[-1]))}</a>, "
                     f"written by a model from the signed counts, every number in it checked by code against them")
    tests = sorted(site.glob("buyer-test/*.json"), key=lambda p: (_dated(p), p.name))
    if tests:
        links.append(f"<a href=\"buyer-test/{e(tests[-1].name)}\">the buyer test of {e(_dated(tests[-1]))}</a>, a "
                     f"buying model's read of Agoranome's own listings, with the fair pick run on its jobs")
    studies = sorted(site.glob("studies/*.json"), key=lambda p: (_dated(p), p.name))
    if studies:
        named = ", ".join(f"<a href=\"studies/{e(p.name)}\">{e(_dated(p) or p.stem)}</a>" for p in studies)
        links.append(f"the verdict {'study' if len(studies) == 1 else 'studies'} ({named}): whether a verdict on "
                     f"the sheet moves a buying model")
    if not links:
        return ""
    return (f"<h2>Beside the book</h2><p>Published here but never signed into the book, and never part of a "
            f"verdict: {'; '.join(links)}.</p>\n")


def _own_books_section(inner: str) -> str:
    """The pledge, the accounts and the gates under one heading, after the market: Agoranome's own figures, kept in
    the same book so anyone can check them, and no part of any seller's row."""
    if not inner:
        return ""
    return ("<h2>Agoranome's own books</h2><p>What Agoranome itself earned, owes its pledge and stands at against "
            "its plan, kept in the same signed book as the sheets so anyone can check them. None of it is part of "
            "any seller's row.</p>\n" + inner.replace("<h2>", "<h3>").replace("</h2>", "</h3>"))


def write_pledge(site: Path, book: Book) -> Optional[Dict[str, Any]]:
    """pledge.json: the newest pledge entry's figures, with where it sits in the book."""
    pledges = entries_of("pledge", book.entries())
    if not pledges:
        return None
    entry = pledges[-1]
    data = {"book_entry": {"seq": entry["seq"], "hash": entry["hash"]}, **entry["body"]}
    _write(site / PLEDGE, canonical(data) + b"\n")
    return data


def write_accounts(site: Path, book: Book) -> Optional[Dict[str, Any]]:
    """accounts.json: every statement and every month's close (accounts.py), once the book holds one."""
    from agoranome_inspector import accounts as accounts_lib

    entries = book.entries()
    if not any(x.get("kind") in ("statement", "close") for x in entries):
        return None
    data = accounts_lib.summary(entries)
    _write(site / ACCOUNTS, canonical(data) + b"\n")
    return data


def write_disputes(site: Path, book: Book) -> Optional[Dict[str, Any]]:
    """disputes.json: every seller's dispute with its answer (disputes.py), once the book holds one."""
    from agoranome_inspector import disputes as disputes_lib

    entries = book.entries()
    if not any(x.get("kind") == "dispute" for x in entries):
        return None
    data = disputes_lib.summary(entries)
    _write(site / DISPUTES, canonical(data) + b"\n")
    return data


def write_gates(site: Path, book: Book) -> Optional[Dict[str, Any]]:
    """gates.json: the newest reading of the grand concept's gates, completed from the accounts (gates.py)."""
    from agoranome_inspector import gates as gates_lib

    data = gates_lib.summary(book.entries())
    if data is None:
        return None
    _write(site / GATES, canonical(data) + b"\n")
    return data


def write_shelves(site: Path, book: Book) -> Optional[Dict[str, Any]]:
    """shelves.json: the newest shelf report card, with where it sits in the book."""
    found = entries_of("shelf", book.entries())
    if not found:
        return None
    entry = found[-1]
    data = {"book_entry": {"seq": entry["seq"], "hash": entry["hash"]}, **entry["body"]}
    _write(site / SHELVES, canonical(data) + b"\n")
    return data


def _shelf_section(entries) -> str:
    found = entries_of("shelf", entries)
    if not found:
        return ""
    e = html.escape
    body = found[-1]["body"]
    words = {"open": "Open to read", "rank": "Ranking rule published", "matches": "Listings match the live offer",
             "delivery": "Shows delivery", "dispute": "A buyer can dispute"}
    head = "".join(f"<th>{e(words[q])}</th>" for q in words)
    rows = "".join(
        f"<tr><td>{e(c['name'])}</td><td><b>{e(c['grade'])}</b> ({c['points']}/{c['of']})</td>"
        + "".join(f"<td title=\"{e(str(c['answers'][q].get('says') or ''))}\">{e(c['answers'][q]['answer'])}</td>"
                  for q in words) + "</tr>" for c in body["shelves"])
    return (f"<h2>The shelves</h2><p>Where buying agents find paid endpoints, graded by the published rule "
            f"<code>{e(body['rule'])}</code>: yes is 2 points, partly 1; A at 8 of 10, B at 6, C at 4. Four answers "
            f"are facts from each shelf's own documents, with the source and the day read; whether listings match "
            f"the live offer is measured from the newest sheet. A shelf that finds a fact wrong can point to its "
            f"documents, and the correction goes in the book: <a href=\"{SHELVES}\">the card and its facts</a>.</p>"
            f"<table><tr><th>Shelf</th><th>Grade</th>{head}</tr>{rows}</table>\n")


def _pick_section(entries) -> str:
    newest: Dict[str, Dict[str, Any]] = {}
    for x in entries_of("pick", entries):
        newest[x["body"].get("market")] = x
    if not newest:
        return ""
    e = html.escape
    counts = ", ".join(f"{x['body']['rows']:,} {e(MARKET_WORDS.get(m, (m,))[0])} endpoints"
                       for m, x in sorted(newest.items()))
    files = " · ".join(f"<a href=\"{e(x['body']['file'])}\">{e(x['body']['sheet']['id'])}</a>"
                       + (f" (its verdicts restated under <code>{e(x['body']['restatement']['rule'])}</code>; "
                          f"<a href=\"{e(x['body']['restatement']['replaces'])}\">the table first published</a>)"
                          if x["body"].get("restatement") else "")
                       for _, x in sorted(newest.items()))
    return (f"<h2>The fair pick</h2><p>For a job and a budget, the endpoints that fit, ranked by the published rule "
            f"<code>{e(pick_lib.RULE2)}</code>: those that asked what they list first, then those that promise to "
            f"settle only on delivery, then the closer fit, then the lower price, with at most two places for one "
            f"seller. No seller can pay for a place. Its first rule, <code>{e(pick_lib.RULE)}</code>, put price "
            f"before fit and still answers with <code>--rule {e(pick_lib.RULE)}</code>; both read the same tables. "
            f"In the running this week: {counts}. The tables it ranks: {files}. Anyone gets the same order:</p>"
            f"<pre>agoranome-inspector pick &lt;this site's URL&gt; \"weather forecast for a city\" --budget 0.01\n"
            f"agoranome-inspector mcp      # the same as MCP tools, fair_pick and seller_row</pre>\n")


def _pledge_section(entries) -> str:
    from agoranome_inspector import pledge as pledge_lib

    pledges = entries_of("pledge", entries)
    if not pledges:
        return ""
    e = html.escape
    body = pledges[-1]["body"]
    t = body["totals"]
    usd = pledge_lib.usd
    cause = (f"to the cause's address <code>{e(body['recipient'])}</code>" if body.get("recipient") else
             "to a cause not named yet; what is owed is kept, shown here and paid once one is named")
    from agoranome_inspector import accounts as accounts_lib

    closed = accounts_lib.owed_by_period(entries)
    standing = {r["period"]: r for r in pledge_lib.standing(body["months"], owed_by_period=closed)}
    words = {"kept": "kept", "carried": "carried (under $1, paid by the quarter's end)", "owed": "owed"}
    rows = "".join(
        f"<tr><td>{e(m['period'])}</td><td>{usd(m['counted_atomic'])}</td>"
        f"<td>{usd(standing[m['period']]['owed_atomic'])}{' (closed)' if m['period'] in closed else ''}</td>"
        f"<td>{usd(m['given_atomic'])}</td><td>{e(words[standing[m['period']]['standing']])}</td><td>"
        + ", ".join(f"<code>{e(x['tx_hash'][:12])}…</code>" for x in m.get("transfers") or []) + "</td></tr>"
        for m in body["months"])
    return (f"<h2>The {int(body['pledge_bps']) / 100:g}% pledge</h2>"
            f"<p>Agoranome pledges {int(body['pledge_bps']) / 100:g}% of what it earns, sent once a month in USDC on "
            f"Base {cause}. As the lab's ledger stated it on {e(body['read_at'])}: {usd(t['counted'])} earned that "
            f"owes the pledge, {usd(t['owed'])} owed, {usd(t['given'])} given, {usd(body['outstanding_atomic'])} "
            f"outstanding. The verifier checks the arithmetic, and with <code>--chain</code> each transfer on Base: "
            f"<a href=\"{PLEDGE}\">the figures</a>. A month that owes under $1 carries over and shows as owed; "
            f"nothing is carried past the end of a quarter (rule <code>{pledge_lib.CARRY_RULE}</code>). A closed month "
            f"owes {int(body['pledge_bps']) / 100:g}% of every source, not only x402: "
            f"<a href=\"{ACCOUNTS}\">the accounts</a>.</p>"
            f"<table><tr><th>Month</th><th>Earned on x402</th><th>Owed</th><th>Given</th><th>Standing</th>"
            f"<th>Transfers</th></tr>{rows}</table>\n")


def _newest_x402_sheet_id(entries) -> Optional[str]:
    found = [x for x in entries_of("sheet", entries) if sheet_lib.market_of(x["body"]) == "x402"]
    return str(found[-1]["body"]["id"]) if found else None


def _bestbuy_section(entries) -> str:
    found = entries_of("bestbuy", entries)
    if not found:
        return ""
    s = found[-1]["body"]["summary"]
    signs = entries_of("signs", entries)
    signed = ""
    # Name the sheet the signs were read for, never "this week": on 30 Nov 2026 the chain could not be read, and the
    # page went on calling 23 Nov's signs this week's while every best-buy list said none had been read.
    newest = _newest_x402_sheet_id(entries)
    if signs:
        t = signs[-1]["body"]["totals"]
        for_sheet = str((signs[-1]["body"].get("sheet") or {}).get("id") or "")
        signed = (f" Delivery signs from the chain, read for sheet {html.escape(for_sheet)}: {t['counted']:,} x402 "
                  f"sellers counted, {t['with_repeat_payers']:,} with buyers who came back (rule "
                  f"<code>signs-1</code>).")
        if newest and for_sheet != newest:
            signed += (f" None were read for the newest sheet, {html.escape(newest)}, so its best buys show no "
                       f"signs.")
    return (f"<h2>Best buys</h2><p>One list per kind of job, {s['listings']:,} endpoints in {s['categories']} kinds, "
            f"with the real price and the delivery signs side by side.{signed} "
            f"<a href=\"best-buy/index.html\">The best-buy sheets</a>.</p>\n")


def _trigger_section(entries) -> str:
    """The market count that reopens the wider build (trigger.py)."""
    found = entries_of("trigger", entries)
    if not found:
        return ""
    e = html.escape
    b = found[-1]["body"]
    first = b.get("first_met")
    standing = (f"<strong>met</strong>, first in the signs for sheet {e(str(first.get('sheet')))}" if first and b["met"]
                else f"met in the signs for sheet {e(str(first.get('sheet')))}, under the bar this week" if first
                else "<strong>not met</strong>")
    floor = "" if b.get("complete") else " Not every seller could be read, so the count is a floor."
    signs_sheet = str((b.get("signs") or {}).get("sheet") or "")
    when = f"In the signs read for sheet {e(signs_sheet)}" if signs_sheet else "In the newest signs"
    return (f"<h2>The market count</h2><p>{e(b['text'])} {when}: <strong>{b['hosts']:,}</strong> of "
            f"{b['hosts_needed']:,} hosts ({b['sellers']:,} sellers), out of {b['counted']:,} counted. The bar is "
            f"{standing}.{floor} Rule <code>{e(b['rule'])}</code>, decided {e(b['decided'])}; anyone can count it "
            f"again from <a href=\"{e(b['signs']['file'])}\">the signs file</a>.</p>\n")


def _disputes_section(entries) -> str:
    from agoranome_inspector import disputes as disputes_lib

    if not any(x.get("kind") == "dispute" for x in entries):
        return ""
    s = disputes_lib.summary(entries)
    return (f"<h2>Disputes</h2><p>A seller can dispute its row, signing with the address the row asks payment to; "
            f"the dispute and the answer both go in the book. So far {s['count']:,} dispute(s): {s['upheld']:,} "
            f"upheld, {s['open']:,} waiting for an answer. <a href=\"{DISPUTES}\">Every dispute and answer</a>. "
            f"To file one: <code>POST https://api.agoranome.com/disputes</code>.</p>\n")


def _gates_section(entries) -> str:
    from agoranome_inspector import gates as gates_lib
    from agoranome_inspector import pledge as pledge_lib

    s = gates_lib.summary(entries)
    if s is None:
        return ""
    e = html.escape
    names = {"outside_use": "Outside use", "data_goods": "Data goods", "earned": "Earned money (the lab's receipts)",
             "ask_test": "Ask test"}
    # The money line is completed from the accounts as they stand now, not as they stood when the lab's page last
    # changed: a month closed by the accounts workflow shows the day it closes (on 3 Dec 2026 the page still named
    # October, closed in the gates entry of 16 Nov, though November had closed on 2 Dec). Both come from signed
    # entries, so anyone gets the same line from the book.
    month = gates_lib.earned_month(entries) or s.get("earned_month")
    money_now = gates_lib.money_status(s["gates"]["earned"]["status"], month) if month else s["money"]
    rows = "".join(f"<tr><td>{names[i]}</td><td>{e(g['status'])}</td><td>{e(g['by'] or '')}</td></tr>"
                   for i, g in s["gates"].items())
    money = (f" The newest closed month, {e(month['period'])}, earned {pledge_lib.usd(month['earned_atomic'])} from "
             f"every source counted as earned, against a bar of {pledge_lib.usd(month['bar_atomic'])}."
             if month else "")
    return (f"<h2>Gates</h2><p>The plan's stop rules as the lab's page of {e(str(s.get('as_of') or ''))} states "
            f"them, completed from the accounts. The money gate stands at <strong>{e(money_now)}</strong>.{money} "
            f"A grant never passes it. <a href=\"{GATES}\">The reading</a>.</p>"
            f"<table><thead><tr><th>Gate</th><th>Status</th><th>By</th></tr></thead><tbody>{rows}</tbody></table>\n")


def _accounts_section(entries) -> str:
    from agoranome_inspector import accounts as accounts_lib
    from agoranome_inspector import pledge as pledge_lib

    data = accounts_lib.summary(entries)
    if not data["statements"] and not data["closes"]:
        return ""
    e = html.escape
    usd = pledge_lib.usd
    rows = "".join(
        f"<tr><td>{e(c['period'])}</td><td>"
        + "; ".join(f"{e(s['source'])}{' from ' + e(s['from']) if s.get('from') else ''} {usd(s['usd_atomic'])}"
                    f"{'' if s['earned'] else ' (not earned)'}" for s in c["sources"])
        + f"</td><td>{usd(c['earned_atomic'])}</td><td>{usd(c['owed_atomic'])}</td></tr>" for c in data["closes"])
    named = []
    if data["licensees"]:
        named.append("licensees: " + ", ".join(e(x) for x in data["licensees"]))
    if data["funders"]:
        named.append("funders: " + ", ".join(e(x) for x in data["funders"]))
    return (f"<h2>The accounts</h2><p>What Agoranome earned, month by month and source by source: receipts on the "
            f"chain, and statements for money that came another way (a merchant's payout, a licence, a grant), each "
            f"with the hash of its document. No sponsor's money is taken. {'; '.join(named) + '. ' if named else ''}"
            f"<a href=\"{ACCOUNTS}\">Every statement and close</a> (rules <code>{accounts_lib.RULE}</code> and "
            f"<code>{accounts_lib.CLOSE_RULE}</code>).</p>"
            + (f"<table><tr><th>Month</th><th>Sources</th><th>Earned</th><th>Owed the cause</th></tr>{rows}</table>\n"
               if rows else ""))


def _charts(site: Path, sheets: List[Dict[str, Any]], newest: Dict[str, Dict[str, Any]]) -> str:
    """The charts (charts.py), from the book's counts and from each market's newest sheet, read only if its hash
    matches the book. A sheet that can't be read loses its row charts; a chart that fails is left out with a line on
    stderr naming only the error's kind, so a chart never stops the page."""
    from agoranome_inspector.rules import RULES

    loaded = {}
    for market, entry in newest.items():
        try:
            loaded[market] = load_sheet(site, entry)
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"charts: the {market} sheet's rows were not read ({type(exc).__name__})", file=sys.stderr)
            continue
        rule = entry["body"]["rule"]
        if entry["body"].get("restated") and rule in RULES:     # drawn as restated, like the counts beside them
            judge = RULES[rule]
            loaded[market] = {**loaded[market], "rule": rule, "rows": [
                {**r, "verdict": judge(r.get("listed") or [], r.get("seen"))} for r in loaded[market]["rows"]]}
    try:
        return charts.section(sheets, loaded)
    except Exception as exc:  # noqa: BLE001 - a chart is never worth the page
        print(f"charts: left out ({type(exc).__name__})", file=sys.stderr)
        return ""


def write_index(site: Path, book: Book) -> None:
    """The page a person lands on. Every figure on it is in a sheet's book entry."""
    entries = book.entries()
    sheets = entries_of("sheet", entries)
    if not sheets:
        return
    e = html.escape
    sheets = [restated_view(entries, x) for x in sheets]
    newest: Dict[str, Dict[str, Any]] = {}
    for x in sheets:
        newest[sheet_lib.market_of(x["body"])] = x
    best_buys = bool(entries_of("bestbuy", entries))
    # The files programs read (machine.py): index.json, llms.txt, robots.txt, sitemap.xml, croissant/ and rows/.
    index = machine.write_all(site, entries, lambda x: load_sheet(site, x), best_buys)
    cover = {m: item.get("coverage") for m, item in ((index or {}).get("markets") or {}).items()}
    sections = "".join(_market_section(x["body"], _coverage_line(cover.get(sheet_lib.market_of(x["body"])))
                                       + _changes_line(entries, x["body"]))
                       for x in sorted(newest.values(), key=lambda x: -x["seq"]))
    glance = _charts(site, sheets, newest)
    link_entries = entries_of("links", entries)
    if link_entries:
        c = link_entries[-1]["body"]["counts"]
        sections += (f"<h2>Operators</h2><p>{c['linked_hosts']:,} hosts are linked into {c['operators']:,} operators "
                     f"because their offers ask payment to the same address; {c['same_host']:,} hosts sell in more "
                     f"than one market; {c['platform_addresses']:,} addresses that more than "
                     f"{links_lib.PLATFORM_HOSTS} hosts share are a platform's and link nobody. A link is a fact "
                     f"beside the rows, never a verdict: <a href=\"{e(link_entries[-1]['body']['file'])}\">the "
                     f"links and their evidence</a>.</p>\n")
    sections += _sample_section(entries)
    sections += (_pick_section(entries) + _bestbuy_section(entries) + _trigger_section(entries)
                 + _shelf_section(entries) + _disputes_section(entries) + _beside_section(site))
    own = _own_books_section(_pledge_section(entries) + _accounts_section(entries) + _gates_section(entries))
    gone = archive.moved(site)      # files older than twelve weeks, now release assets (archive.py)
    at = lambda rel: archive.href(gone, rel)   # noqa: E731
    rows = "".join(
        f"<tr><td>{e(sheet_lib.market_of(x['body']))}</td><td>{e(x['body']['id'])}</td><td>{x['body']['rows']:,}</td>"
        f"<td><a href=\"{e(at(x['body']['file']))}\">JSON</a> · <a href=\"{e(at(x['body']['csv']['file']))}\">CSV</a>"
        + (f" · <a href=\"{e(at(x['body']['restated']['file']))}\">restated under "
           f"{e(x['body']['restated']['rule']['to'])}</a>" if x['body'].get('restated') else "") + "</td>"
        f"<td><code>{e(x['body']['root'] or '')}</code></td></tr>" for x in reversed(sheets))
    body = f"""<p class="eyebrow">Agoranome inspector</p>
<h1>The open sheet</h1>
<p class="lead">Paid endpoints that machines buy from, asked for their offer without paying and judged by a published
rule. Free, under {e(LICENCE)}. Every figure here is signed in the open book.</p>
{glance}{sections}<h2>Every sheet</h2>
<table><tr><th>Market</th><th>Sheet</th><th>Rows</th><th>Files</th><th>Merkle root</th></tr>{rows}</table>
{_programs_section(index)}{own}<h2>The open book</h2>
<p>Every figure above is an entry in <a href="book.jsonl">the book</a> ({len(entries):,} entries), signed with the key
<code>{e(entries[0]['body']['key']['kid'])}</code>. The newest entry is
<code>{e(str(entries[-1]['seq']))}:{e(entries[-1]['hash'])}</code>.</p>"""
    # agoranome.com's theme around the same content (Shariar 2026-11-11: "this should be theme, to match rest of the
    # website"); style.css and mark.svg are written beside the page.
    theme.write_assets(site)
    head = (machine.dataset_jsonld(index) + "\n"
            '<link rel="alternate" type="application/json" href="index.json" title="The open sheet for programs">\n'
            if index else "")
    page = theme.page("Agoranome: the open sheet of machine payment offers", body, best_buys=best_buys, head=head)
    (site / "index.html").write_text(page, encoding="utf-8")


def note(site_dir: str, signer: Signer, text: str, refs: Optional[Dict[str, Any]] = None,
         time: Optional[str] = None) -> Dict[str, Any]:
    """A note in the book: a correction, a seller's dispute and its answer, or a change of method."""
    site = Path(site_dir)
    book = Book(str(site / BOOK))
    entry = book.append(signer, "note", {"text": text, **({"refs": refs} if refs else {})}, time=time)
    write_head(site, book)
    return entry
