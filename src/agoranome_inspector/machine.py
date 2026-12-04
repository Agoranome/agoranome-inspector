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

"""What the site gives programs: a front door, one seller's rows with their proofs, and where the live checks are.

The open sheet's readers that matter are programs: buyer agents, guards, indexes and dataset crawlers. Until 3 Dec
2026 none of them could find the newest sheet without reading the whole book, and checking one seller meant
fetching a 5.8 MB sheet ("Improving the Inspector's open sheet", S3, S4, S5 and S6). Every file here is rebuilt
from the book and the files it signs each time the page is, byte for byte the same when nothing changed:

  index.json            per market, the newest sheet's files, SHA-256, Merkle root, rule, rows and book entry, its
                        coverage of the index, and the newest pick table, change log, operators, signs and best
                        buys. Every file and hash it names is one the book signed (the verifier checks).
  llms.txt              the same in words, for a model reading the site.
  robots.txt            every reader welcome, and where the sitemap is.
  sitemap.xml           the pages and every sheet.
  croissant/<id>.json   each sheet as a Croissant 1.0 dataset (mlcommons.org/croissant), its files and columns.
  rows/<market>/<host>.json
                        one host's rows on its market's newest sheet, each with its Merkle proof, and the signed
                        entries that prove them: a record (record.py) that `agoranome-inspector verify-record` checks
                        alone. Rewritten when a newer sheet comes, never between two: the free row is the week's.
  rows/<market>/index.json
                        the hosts that have a file, and the sheet entry they were made from.

`elsewhere`, in index.json and in each row file, names paid answers the Agoranome Lab sells that the sheet does not
give: a live, signed re-read of one seller, the fair pick by API, and which offers deliver. It is outside every
signed file, no verdict, order or row depends on it, and the inspector sells nothing.
"""

import html
import json
import re
import shutil
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from agoranome_inspector.book import entries_of

SITE = "https://inspector.agoranome.com/"
REPO = "https://github.com/Agoranome/agoranome-inspector"
INDEX = "index.json"
LLMS = "llms.txt"
ROBOTS = "robots.txt"
SITEMAP = "sitemap.xml"
CROISSANT_DIR = "croissant"
ROWS_DIR = "rows"
KIND = "agoranome.inspector.index"
FORMAT = 1
CC_BY_URL = "https://creativecommons.org/licenses/by/4.0/"
CROISSANT = "http://mlcommons.org/croissant/1.0"
CROISSANT_CONTEXT: Dict[str, Any] = {
    "@language": "en", "@vocab": "https://schema.org/", "citeAs": "cr:citeAs", "column": "cr:column",
    "conformsTo": "dct:conformsTo", "cr": "http://mlcommons.org/croissant/", "rai": "http://mlcommons.org/croissant/RAI/",
    "data": {"@id": "cr:data", "@type": "@json"}, "dataType": {"@id": "cr:dataType", "@type": "@vocab"},
    "dct": "http://purl.org/dc/terms/", "examples": {"@id": "cr:examples", "@type": "@json"}, "extract": "cr:extract",
    "field": "cr:field", "fileProperty": "cr:fileProperty", "fileObject": "cr:fileObject", "fileSet": "cr:fileSet",
    "format": "cr:format", "includes": "cr:includes", "isLiveDataset": "cr:isLiveDataset", "jsonPath": "cr:jsonPath",
    "key": "cr:key", "md5": "cr:md5", "parentField": "cr:parentField", "path": "cr:path", "recordSet": "cr:recordSet",
    "references": "cr:references", "regex": "cr:regex", "repeated": "cr:repeated", "replace": "cr:replace",
    "sc": "https://schema.org/", "separator": "cr:separator", "source": "cr:source", "subField": "cr:subField",
    "transform": "cr:transform"}
MARKET_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
HOST = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$")

# Sold by the Agoranome Lab (api.agoranome.com), not by the inspector. Routes only: each names its price in its own
# 402 offer and in the Lab's catalog, so no price here can go stale.
LAB = "https://api.agoranome.com"
ELSEWHERE_NOTE = ("Sold by the Agoranome Lab, not by the inspector. These are answers the sheet does not give: a "
                  "live re-read, a ranked pick, delivery odds. No verdict, order or row on this site depends on them; "
                  "the sheet is free and stays free.")
ELSEWHERE_ITEMS = {
    "live_status": {"what": ("A live re-read of a seller's offer against its listing under the same comparison as "
                             "the sheet (status-2), signed and valid 24 hours: fresher than this week's row."),
                    "method": "POST", "url": LAB + "/v1/status/1", "pay": "x402", "markets": ["x402"]},
    "fair_pick": {"what": ("The fair pick for a job and a budget, ranked by pick-2 from these tables, as one paid "
                           "call (the same answer is free at https://agoranome.com/pick)."),
                  "method": "GET", "url": LAB + "/v1/pick", "pay": "x402", "markets": ["x402", "mpp"]},
    "which_delivers": {"what": ("The five offers in a kind of job most likely to deliver at their listed terms, by "
                                "odds from the Lab's own paid calls, signed."),
                       "method": "GET", "url": LAB + "/v1/facts/delivers", "pay": "x402", "markets": ["x402"]},
}


def elsewhere(market: Optional[str] = None) -> Dict[str, Any]:
    items = {k: {x: v for x, v in item.items() if x != "markets"} for k, item in ELSEWHERE_ITEMS.items()
             if market is None or market in item["markets"]}
    return {"note": ELSEWHERE_NOTE, "prices": LAB + "/v1/catalog", **items}


# --- Coverage (S6) -----------------------------------------------------------------------------------------------

def coverage(body: Dict[str, Any], sheet: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """How much of its index a sheet covers, from figures the sheet itself states. None for a market whose
    catalog states no demand (MPP: every paid endpoint is on its sheet)."""
    selection = (sheet or {}).get("selection") or {}
    listed = selection.get("index_listings")
    if not isinstance(listed, int) or listed <= 0 or selection.get("min_payers_30d") is None:
        return None
    rows = int(body.get("rows") or len((sheet or {}).get("rows") or []))
    out = {"index": selection.get("index"), "index_listings": listed, "rows": rows,
           "share": f"{100 * rows / listed:.1f}%", "min_payers_30d": selection["min_payers_30d"]}
    left = selection.get("left")
    if isinstance(left, dict):
        out["left"] = left
    return out


def coverage_line(cover: Optional[Dict[str, Any]]) -> str:
    if not cover:
        return ""
    line = (f"{cover['rows']:,} of the {cover['index_listings']:,} listings in the index ({cover['share']}) had "
            f"{cover['min_payers_30d']} or more payers in 30 days and are on this sheet.")
    return line


def left_words(left: Optional[Dict[str, Any]]) -> str:
    """The listings that left a sheet since the one before, split in two totals (never a reason per listing)."""
    if not isinstance(left, dict) or not isinstance(left.get("not_in_index"), int):
        return ""
    return (f"{left['not_in_index']:,} no longer in the index, {left['under_bar']:,} still listed but under the bar "
            f"of {left.get('min_payers_30d', 3)} payers")


# --- The front door (S3) ------------------------------------------------------------------------------------------

def _pointer(entry: Optional[Dict[str, Any]], **more: Any) -> Optional[Dict[str, Any]]:
    if entry is None or not entry["body"].get("file"):
        return None
    return {"file": entry["body"]["file"], "sha256": entry["body"].get("sha256"), "seq": entry["seq"],
            "hash": entry["hash"], **more}


def index_body(entries: List[Dict[str, Any]], read_sheet: Callable[[Dict[str, Any]], Optional[Dict[str, Any]]]
               ) -> Optional[Dict[str, Any]]:
    """index.json from the book: only files and hashes the book signed, and figures the signed sheets state."""
    from agoranome_inspector import sheet as sheet_lib

    sheets = entries_of("sheet", entries)
    if not sheets:
        return None
    markets: Dict[str, Any] = {}
    for market in sorted({sheet_lib.market_of(e["body"]) for e in sheets}):
        entry = [e for e in sheets if sheet_lib.market_of(e["body"]) == market][-1]
        b = entry["body"]
        sheet = read_sheet(entry)
        changes = next((e for e in reversed(entries_of("changes", entries)) if e["body"].get("to") == b["id"]), None)
        links = next((e for e in reversed(entries_of("links", entries)) if b["id"] in (e["body"].get("from") or [])),
                     None)
        pick = next((e for e in reversed(entries_of("pick", entries)) if e["body"].get("market") == market), None)
        signs = next((e for e in reversed(entries_of("signs", entries))
                      if (e["body"].get("market") or sheet_lib.MARKET) == market), None)
        drawn = next((e for e in reversed(entries_of("sample", entries))
                      if (e["body"].get("of") or {}).get("id") == b["id"]), None)
        restated = next((e for e in reversed(entries_of("restatement", entries))
                         if (e["body"].get("sheet") or {}).get("seq") == entry["seq"]), None)
        probe = (sheet or {}).get("probe") or {}
        item: Dict[str, Any] = {
            "sheet": {"id": b["id"], "rule": b["rule"], "rows": b["rows"], "root": b["root"], "file": b["file"],
                      "sha256": b["sha256"], "csv": b.get("csv"), "seq": entry["seq"], "hash": entry["hash"],
                      "signed_at": entry.get("time"), "asked_from": probe.get("started"),
                      "asked_to": probe.get("ended"), "croissant": f"{CROISSANT_DIR}/{b['id']}.json"},
            "summary": b.get("summary"),
            "rows_by_host": {"folder": f"{ROWS_DIR}/{market}/", "index": f"{ROWS_DIR}/{market}/index.json",
                             "file": f"{ROWS_DIR}/{market}/<host>.json",
                             "check": "agoranome-inspector verify-record FILE --key KID"},
            "changes": _pointer(changes, since=(changes or {}).get("body", {}).get("from")),
            "operators": _pointer(links),
            "pick": _pointer(pick, rule=(pick or {}).get("body", {}).get("rule"),
                             for_sheet=((pick or {}).get("body", {}).get("sheet") or {}).get("id")),
            "signs": _pointer(signs, complete=(signs or {}).get("body", {}).get("complete"),
                              for_sheet=((signs or {}).get("body", {}).get("sheet") or {}).get("id")),
            "elsewhere": elsewhere(market),
        }
        if drawn is not None:
            from agoranome_inspector import sample as sample_lib

            item["sample"] = _pointer(drawn, id=drawn["body"]["id"], csv=drawn["body"].get("csv"),
                                      pool=drawn["body"].get("pool"), drawn=drawn["body"].get("drawn"),
                                      words=sample_lib.line(drawn["body"]) + " In no figure of the sheet.")
        cover = coverage(b, sheet)
        if cover:
            item["coverage"] = cover
        if restated is not None:
            item["sheet"]["restated"] = _pointer(restated, rule=restated["body"].get("rule"))
        markets[market] = {k: v for k, v in item.items() if v is not None}
    best = entries_of("bestbuy", entries)
    keys = entries_of("key", entries)
    first_kid = ((keys[0]["body"].get("key") or {}).get("kid")) if keys else None
    return {
        "kind": KIND, "format": FORMAT, "site": SITE, "licence": "CC BY 4.0", "licence_url": CC_BY_URL,
        "what": ("A free, signed weekly record of paid endpoints that machines buy from: what each listing states "
                 "(listed), what its endpoint asked when asked without paying (seen), and the verdict under a "
                 "published rule (verdict). Nothing is paid and nothing here is for sale."),
        "book": {"file": "book.jsonl", "head": "head.json", "first_kid": first_kid,
                 "verify": f"agoranome-inspector verify {SITE} --all --key={first_kid}" if first_kid else None,
                 "install": f'pip install "git+{REPO}"'},
        "markets": markets,
        "best_buy": _pointer(best[-1] if best else None, rule=(best[-1]["body"].get("rule") if best else None)),
        "how_to_read_a_row": {
            "listed": "what the index or catalog states for the listing: network, asset, amount, pay-to",
            "seen": "what the endpoint answered when asked without paying (and again, when it differed)",
            "verdict.matches_listing": ("true: asked no more than listed and paid where listed; false: asked more, "
                                        "dropped the listed option or named another pay-to; null: not judged"),
            "verdict.answer": "payable, gone, http_4xx, http_5xx, unreachable, not_asked, wants_input, ...",
            "rules": "every sheet states its rule's full text in its `method`",
        },
        "pages": {"sheet": "index.html", "best_buys": "best-buy/index.html", "llms": LLMS, "sitemap": SITEMAP},
        "elsewhere": elsewhere(),
    }


def check_index(found: Dict[str, Any], entries: List[Dict[str, Any]]) -> List[str]:
    """Everything index.json names must be what the book signed: each pointer's file and hash at its entry."""
    problems = []
    by_seq = {e["seq"]: e for e in entries}

    def pointer(where: str, p: Any) -> None:
        if not isinstance(p, dict) or "seq" not in p:
            return
        e = by_seq.get(p.get("seq"))
        if e is None or e["hash"] != p.get("hash") or e["body"].get("file") != p.get("file") \
                or e["body"].get("sha256") != p.get("sha256"):
            problems.append(f"index.json {where}: names {p.get('file')} as entry {p.get('seq')} did not sign it")

    if found.get("kind") != KIND:
        return ["index.json is not the inspector's index"]
    from agoranome_inspector import sheet as sheet_lib

    newest = {sheet_lib.market_of(e["body"]): e for e in entries_of("sheet", entries)}
    named = found.get("markets") or {}
    for market, entry in newest.items():
        if (named.get(market) or {}).get("sheet", {}).get("seq") != entry["seq"]:
            problems.append(f"index.json does not name {entry['body']['id']}, the newest {market} sheet")
    for market, item in named.items():
        sheet = item.get("sheet") or {}
        e = by_seq.get(sheet.get("seq"))
        if e is None or e.get("kind") != "sheet" or e["hash"] != sheet.get("hash") or any(
                e["body"].get(k) != sheet.get(k) for k in ("id", "file", "sha256", "root", "rows", "rule")):
            problems.append(f"index.json {market} sheet: not the sheet entry it names")
        for name in ("changes", "operators", "pick", "signs", "sample"):
            pointer(f"{market} {name}", item.get(name))
        pointer(f"{market} restated", sheet.get("restated"))
    pointer("best_buy", found.get("best_buy"))
    return problems


def robots() -> str:
    return f"User-agent: *\nAllow: /\n\nSitemap: {SITE}{SITEMAP}\n"


def sitemap(entries: List[Dict[str, Any]], best_buys: bool, gone: Optional[Dict[str, Any]] = None) -> str:
    """The site's addresses; a file moved to a release asset (archive.py) is no longer one of them."""
    gone = gone or {}
    sheets = entries_of("sheet", entries)
    newest = (sheets[-1].get("time") or "")[:10] if sheets else ""
    urls: List[Tuple[str, str]] = [("", newest), (INDEX, newest), (LLMS, newest)]
    if best_buys:
        urls.append(("best-buy/index.html", newest))
    for e in reversed(sheets):
        day = (e.get("time") or "")[:10]
        urls += [(e["body"]["file"], day), ((e["body"].get("csv") or {}).get("file") or "", day),
                 (f"{CROISSANT_DIR}/{e['body']['id']}.json", day)]
    lines = "".join(f"<url><loc>{html.escape(SITE + path)}</loc>" + (f"<lastmod>{day}</lastmod>" if day else "")
                    + "</url>\n" for path, day in urls
                    if path is not None and (path or path == "") and path not in gone)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + lines + "</urlset>\n")


def llms_txt(index: Dict[str, Any]) -> str:
    """The front door in words, for a model reading the site (llmstxt.org's layout: a title, a summary, links)."""
    lines = ["# Agoranome inspector: the open sheet", "",
             "> " + index["what"] + " Free under CC BY 4.0; every figure is signed in an open book.", "",
             f"Start at [index.json]({SITE}{INDEX}): the newest sheet of each market, its files, hashes, Merkle "
             "root and book entry, and where everything else is.", "", "## Sheets", ""]
    for market, item in index["markets"].items():
        s = item["sheet"]
        lines.append(f"- [{s['id']}]({SITE}{s['file']}) ({market}, rule {s['rule']}, {s['rows']:,} rows; "
                     f"[CSV]({SITE}{(s.get('csv') or {}).get('file', '')})): one row per listing, with `listed`, "
                     "`seen` and `verdict`.")
        cover = item.get("coverage")
        if cover:
            lines.append(f"  {coverage_line(cover)}")
        if item.get("sample"):
            lines.append(f"  [A sample below the bar]({SITE}{item['sample']['file']}): {item['sample']['words']}")
        lines.append(f"  One seller's rows, with Merkle proofs: {SITE}{item['rows_by_host']['file']} (the hosts "
                     f"are listed in {SITE}{item['rows_by_host']['index']}).")
        for name, words in (("pick", "pick table (the fair pick ranks it)"), ("changes", "change log"),
                            ("operators", "operators (hosts that ask payment to one address)"),
                            ("signs", "delivery signs from the chain")):
            if item.get(name):
                lines.append(f"  [{words}]({SITE}{item[name]['file']})")
    if index.get("best_buy"):
        lines += ["", f"- [Best buys by kind of job]({SITE}{index['best_buy']['file']})"]
    book = index["book"]
    lines += ["", "## Check it", "",
              f"- The book: [book.jsonl]({SITE}book.jsonl), each entry hash-chained and signed (Ed25519); its first "
              f"key's kid is {book['first_kid']}.",
              f"- `{book['install']}`, then `{book['verify']}`.",
              "- Each sheet states its rule's whole text in its `method`; the verifier judges every row again.",
              "", "## Elsewhere (sold by the Agoranome Lab, not by the inspector)", "",
              index["elsewhere"]["note"]]
    for key, item in index["elsewhere"].items():
        if isinstance(item, dict):
            lines.append(f"- {key}: {item['method']} {item['url']} ({item['pay']}). {item['what']}")
    lines.append(f"- Prices: {index['elsewhere']['prices']}")
    return "\n".join(lines) + "\n"


def dataset_jsonld(index: Optional[Dict[str, Any]]) -> str:
    """Schema.org Dataset markup for the page's head, from index.json."""
    if not index:
        return ""
    dist = []
    for market, item in index["markets"].items():
        s = item["sheet"]
        dist.append({"@type": "DataDownload", "name": f"{s['id']} (JSON)", "encodingFormat": "application/json",
                     "contentUrl": SITE + s["file"], "sha256": s["sha256"]})
        if s.get("csv"):
            dist.append({"@type": "DataDownload", "name": f"{s['id']} (CSV)", "encodingFormat": "text/csv",
                         "contentUrl": SITE + s["csv"]["file"], "sha256": s["csv"].get("sha256")})
    modified = max((item["sheet"].get("signed_at") or "")[:10] for item in index["markets"].values())
    node = {"@context": "https://schema.org", "@type": "Dataset",
            "name": "Agoranome inspector: the open sheet of machine payment offers",
            "description": index["what"], "url": SITE, "license": CC_BY_URL, "isAccessibleForFree": True,
            "creator": {"@type": "Organization", "name": "Agoranome", "url": "https://agoranome.com/"},
            "keywords": ["x402", "MPP", "machine payments", "AI agents", "paid APIs", "price transparency"],
            "dateModified": modified, "distribution": dist,
            "subjectOf": {"@type": "CreativeWork", "url": SITE + INDEX, "encodingFormat": "application/json"}}
    text = json.dumps(node, sort_keys=True, separators=(",", ":")).replace("</", "<\\/")
    return f'<script type="application/ld+json">{text}</script>'


def croissant(entry: Dict[str, Any], columns: List[str],
              url: Callable[[str], str] = lambda rel: SITE + rel) -> Dict[str, Any]:
    """One sheet as a Croissant 1.0 dataset: its JSON and CSV files with their hashes, and the CSV's columns. `url`
    gives a file's address: its release asset once it has left the site (archive.py)."""
    b = entry["body"]
    files: List[Dict[str, Any]] = [{"@type": "cr:FileObject", "@id": "json", "name": f"{b['id']}.json",
                                    "contentUrl": url(b["file"]), "encodingFormat": "application/json",
                                    "sha256": str(b["sha256"]).removeprefix("0x")}]
    out: Dict[str, Any] = {
        "@context": CROISSANT_CONTEXT, "@type": "sc:Dataset", "conformsTo": CROISSANT,
        "name": f"agoranome-inspector-{b['id']}",
        "description": (f"The Agoranome inspector's {b.get('market') or 'x402'} sheet {b['id']}: {b['rows']:,} "
                        f"listings, each asked for its offer without paying and judged by the rule {b['rule']}. "
                        f"Signed in the open book as entry {entry['seq']}; Merkle root {b['root']}."),
        "url": SITE, "license": CC_BY_URL, "datePublished": (entry.get("time") or "")[:10],
        "creator": {"@type": "sc:Organization", "name": "Agoranome", "url": "https://agoranome.com/"},
        "citeAs": f"Agoranome inspector, sheet {b['id']}, {SITE}", "isLiveDataset": False,
        "distribution": files,
    }
    csv = b.get("csv") or {}
    if csv.get("file"):
        files.append({"@type": "cr:FileObject", "@id": "csv", "name": f"{b['id']}.csv",
                      "contentUrl": url(csv["file"]), "encodingFormat": "text/csv",
                      "sha256": str(csv.get("sha256") or "").removeprefix("0x")})
        if columns:
            out["recordSet"] = [{"@type": "cr:RecordSet", "@id": "rows", "name": "rows",
                                 "field": [{"@type": "cr:Field", "@id": f"rows/{c}", "name": c,
                                            "dataType": "sc:Text",
                                            "source": {"fileObject": {"@id": "csv"}, "extract": {"column": c}}}
                                           for c in columns]}]
    return out


# --- One seller's rows (S4) ---------------------------------------------------------------------------------------

def _host_ok(host: str) -> bool:
    return bool(HOST.match(host)) and len(host) <= 253


def host_records(entry: Dict[str, Any], sheet: Dict[str, Any], entries: List[Dict[str, Any]],
                 market: str) -> Dict[str, Dict[str, Any]]:
    """Each host's record on one sheet: its rows, each with its Merkle proof, and the entries that prove them, in
    record.py's form so `verify-record` checks a file alone."""
    from agoranome_inspector import record
    from agoranome_inspector import sheet as sheet_lib
    from agoranome_inspector.merkle import merkle_proof

    leaves = sheet_lib.leaves(sheet)
    # One proof per leaf, from one tree, instead of a tree per row.
    by_host: Dict[str, List[Tuple[Dict[str, Any], str]]] = {}
    for r, leaf in zip(sheet["rows"], leaves):
        host = str(r.get("host") or "").lower()
        if _host_ok(host):
            by_host.setdefault(host, []).append((r, leaf))
    keys = [e for e in entries_of("key", entries) if e["seq"] < entry["seq"]] or entries_of("key", entries)[:1]
    sheets_before = sum(1 for e in entries_of("sheet", entries) if e["seq"] <= entry["seq"])
    proofs = _all_proofs(leaves) if leaves else {}
    out = {}
    for host, rows in sorted(by_host.items()):
        week = {"sheet": sheet["id"], "market": market, "entry": entry,
                "summary": {"rows": len(rows),
                            "answers": dict(sorted(_count(r["verdict"].get("answer") for r, _ in rows).items())),
                            "payable_as_listed": sum(1 for r, _ in rows if r["verdict"].get("answer") == "payable"
                                                     and r["verdict"].get("matches_listing") is True),
                            "payable_not_as_listed": sum(1 for r, _ in rows if r["verdict"].get("answer") ==
                                                         "payable" and r["verdict"].get("matches_listing") is False)},
                "rows": [{"row": r, "leaf": leaf, "proof": proofs.get(leaf) or merkle_proof(leaves, leaf)}
                         for r, leaf in rows]}
        out[host] = {"kind": record.KIND, "format": record.FORMAT, "host": host, "made_at": entry.get("time"),
                     "book": {"site": SITE, "head": {"seq": entry["seq"], "hash": entry["hash"]},
                              "sheets": sheets_before},
                     "keys": keys, "weeks": [week],
                     "how": ("This week's rows only, free. Check it with `agoranome-inspector verify-record FILE "
                             "--key KID`: each entry's hash and Ed25519 signature by the key in force, and each row's "
                             "Merkle proof against its sheet's signed root. Every week of a host: "
                             "`agoranome-inspector record SITE HOST`."),
                     "elsewhere": elsewhere(market)}
    return out


def _count(values) -> Dict[str, int]:
    found: Dict[str, int] = {}
    for v in values:
        found[str(v)] = found.get(str(v), 0) + 1
    return found


def _all_proofs(leaves: List[str]) -> Dict[str, List[str]]:
    """Every leaf's proof from one pass over the tree (merkle.py's construction: sorted leaves, sorted pairs, an odd
    node promoted)."""
    from agoranome_inspector.merkle import _levels

    levels = _levels(leaves)
    out: Dict[str, List[str]] = {}
    for start, raw in enumerate(levels[0]):
        index, proof = start, []
        for level in levels[:-1]:
            sibling = index ^ 1
            if sibling < len(level):
                proof.append("0x" + level[sibling].hex())
            index //= 2
        out["0x" + raw.hex()] = proof
    return out


def write_rows(site: Path, entries: List[Dict[str, Any]], read_sheet: Callable[[Dict[str, Any]], Optional[Dict]]
               ) -> Dict[str, int]:
    """rows/<market>/<host>.json for each market's newest sheet, rewritten only when that sheet changes."""
    from agoranome_inspector import sheet as sheet_lib
    from agoranome_inspector.canonical import canonical

    written = {}
    sheets = entries_of("sheet", entries)
    for market in sorted({sheet_lib.market_of(e["body"]) for e in sheets}):
        if not MARKET_NAME.match(market):
            continue
        entry = [e for e in sheets if sheet_lib.market_of(e["body"]) == market][-1]
        folder = site / ROWS_DIR / market
        marker = folder / "index.json"
        if marker.exists():
            try:
                held = json.loads(marker.read_text())
                if held.get("sheet", {}).get("hash") == entry["hash"]:
                    continue
            except (OSError, ValueError):
                pass
        sheet = read_sheet(entry)
        if sheet is None:
            continue
        records = host_records(entry, sheet, entries, market)
        if folder.exists():
            shutil.rmtree(folder)
        folder.mkdir(parents=True)
        for host, rec in records.items():
            (folder / f"{host}.json").write_bytes(canonical(rec) + b"\n")
        marker.write_bytes(canonical({
            "kind": "agoranome.inspector.rows", "format": 1, "market": market,
            "sheet": {"id": entry["body"]["id"], "seq": entry["seq"], "hash": entry["hash"],
                      "root": entry["body"]["root"]},
            "hosts": sorted(records), "file": f"{ROWS_DIR}/{market}/<host>.json"}) + b"\n")
        written[market] = len(records)
    return written


def check_rows(read: Callable[[str], bytes], entries: List[Dict[str, Any]],
               load_sheet: Callable[[Dict[str, Any]], Optional[Dict[str, Any]]], *, every_host: bool = True,
               pinned_kid: Optional[str] = None) -> List[Tuple[str, bool, str]]:
    """For each market's newest sheet whose rows folder exists: the folder names that sheet, every row is in its
    host's file, and every file checks as a record. Returns (name, ok, detail) per market."""
    from agoranome_inspector import record
    from agoranome_inspector import sheet as sheet_lib

    out = []
    sheets = entries_of("sheet", entries)
    for market in sorted({sheet_lib.market_of(e["body"]) for e in sheets}):
        if not MARKET_NAME.match(market):
            continue
        entry = [e for e in sheets if sheet_lib.market_of(e["body"]) == market][-1]
        name = f"rows {market}"
        try:
            held = json.loads(read(f"{ROWS_DIR}/{market}/index.json"))
        except Exception:   # noqa: BLE001 - a site made before 3 Dec 2026 has none
            continue
        if (held.get("sheet") or {}).get("hash") != entry["hash"]:
            out.append((name, False, f"rows/{market}/ was made from another sheet than the newest, "
                                     f"{entry['body']['id']}"))
            continue
        sheet = load_sheet(entry)
        if sheet is None:
            out.append((name, False, "the sheet could not be read"))
            continue
        expected: Dict[str, int] = {}
        for r in sheet["rows"]:
            host = str(r.get("host") or "").lower()
            if _host_ok(host):
                expected[host] = expected.get(host, 0) + 1
        if sorted(expected) != held.get("hosts"):
            out.append((name, False, "the hosts listed are not the sheet's"))
            continue
        names = sorted(expected)
        hosts = names if every_host else names[::max(1, len(names) // 20)][:20]
        problems: List[str] = []
        for host in hosts:
            try:
                rec = json.loads(read(f"{ROWS_DIR}/{market}/{host}.json"))
            except Exception as e:   # noqa: BLE001
                problems.append(f"{host}: not read ({type(e).__name__})")
                continue
            found = record.check(rec, pinned_kid)
            weeks = rec.get("weeks") or []
            if found:
                problems.append(f"{host}: {found[0]}")
            elif rec.get("host") != host or len(weeks) != 1 or weeks[0].get("entry", {}).get("hash") != entry["hash"] \
                    or len(weeks[0].get("rows") or []) != expected[host]:
                problems.append(f"{host}: not every row of the host on {entry['body']['id']}")
            if len(problems) >= 5:
                break
        detail = (f"{len(hosts):,} of {len(expected):,} host files of {entry['body']['id']} checked as records, "
                  f"every row in its host's file") if not problems else "; ".join(problems)
        out.append((name, not problems, detail))
    return out


# --- Writing them all ---------------------------------------------------------------------------------------------

def write_all(site: Path, entries: List[Dict[str, Any]], read_sheet: Callable[[Dict[str, Any]], Optional[Dict]],
              best_buys: bool) -> Optional[Dict[str, Any]]:
    """Every machine file, from the book. Returns index.json's content (None before the first sheet)."""
    from agoranome_inspector.canonical import canonical

    cache: Dict[int, Optional[Dict[str, Any]]] = {}

    def read(entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if entry["seq"] not in cache:
            try:
                cache[entry["seq"]] = read_sheet(entry)
            except (OSError, ValueError, RuntimeError):
                cache[entry["seq"]] = None
        return cache[entry["seq"]]

    index = index_body(entries, read)
    if index is None:
        return None
    (site / INDEX).write_bytes(json.dumps(index, indent=1, sort_keys=True).encode("utf-8") + b"\n")
    (site / LLMS).write_text(llms_txt(index), encoding="utf-8")
    (site / ROBOTS).write_text(robots(), encoding="utf-8")
    from agoranome_inspector import archive

    gone = archive.moved(site)
    (site / SITEMAP).write_text(sitemap(entries, best_buys, gone), encoding="utf-8")
    folder = site / CROISSANT_DIR
    folder.mkdir(exist_ok=True)
    for entry in entries_of("sheet", entries):
        path = folder / f"{entry['body']['id']}.json"
        csv_file = (entry["body"].get("csv") or {}).get("file")
        columns: List[str] = []
        if csv_file and (site / csv_file).exists():
            with (site / csv_file).open(encoding="utf-8") as f:
                columns = f.readline().strip().split(",")
        elif path.exists():     # the CSV has moved to a release asset: its columns are the ones already described
            try:
                held = json.loads(path.read_text(encoding="utf-8"))
                columns = [f["name"] for f in (held.get("recordSet") or [{}])[0].get("field") or []]
            except (OSError, ValueError, KeyError, IndexError, TypeError):
                columns = []
        path.write_bytes(canonical(croissant(entry, columns, lambda rel: archive.href(gone, rel, SITE))) + b"\n")
    write_rows(site, entries, read)
    return index
