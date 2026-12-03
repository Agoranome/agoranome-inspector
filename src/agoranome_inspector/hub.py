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

"""A copy of the sheets where data loaders look: a Hugging Face dataset ("Improving the Inspector's open sheet", S10).

Pipelines and agents load datasets from the Hub by name, and the Hub has its own search. `stage` writes a folder the
weekly run uploads when the HF_TOKEN secret is set (and does nothing without it): every sheet's CSV and JSON, the
Croissant file of each, index.json, the book and its head, and a dataset card (README.md) whose configs load each
market's sheets by name. The copy is a mirror: the signed original is the inspector's site, and a file's SHA-256 is
checked against the book there (the card says how). Nothing is uploaded that the site does not already publish.
"""

import json
import shutil
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from agoranome_inspector import machine
from agoranome_inspector.book import entries_of, parse

DATASET = "Agoranome/open-sheet"


def _size(rows: int) -> str:
    """The Hub's size category for a count of rows."""
    for limit, name in ((1_000, "n<1K"), (10_000, "1K<n<10K"), (100_000, "10K<n<100K"), (1_000_000, "100K<n<1M")):
        if rows < limit:
            return name
    return "1M<n<10M"


def card(entries: List[Dict[str, Any]], index: Dict[str, Any]) -> str:
    """The dataset card: the Hub's metadata (licence, tags, one config per market), then what it is and how to check
    a file against the signed original."""
    from agoranome_inspector import sheet as sheet_lib

    # One config per market and rule, since a rule's table has its own columns (sheet-1's and sheet-2's differ),
    # naming its tables one by one (the first sheets' ids name no market). The newest x402 rule loads by default.
    tables: Dict[str, List[str]] = {}
    for e in entries_of("sheet", entries):
        rel = (e["body"].get("csv") or {}).get("file")
        market = sheet_lib.market_of(e["body"])
        if rel and machine.MARKET_NAME.match(market) and machine.MARKET_NAME.match(str(e["body"].get("rule"))):
            tables.setdefault(f"{market}_{e['body']['rule']}", []).append(rel)
    newest = [e for e in entries_of("sheet", entries) if sheet_lib.market_of(e["body"]) == sheet_lib.MARKET]
    default = f"{sheet_lib.MARKET}_{newest[-1]['body']['rule']}" if newest else None
    configs = "".join(f"- config_name: {name}\n" + ("  default: true\n" if name == default else "")
                      + "  data_files:\n  - split: train\n    path:\n" + "".join(f"    - {rel}\n" for rel in files)
                      for name, files in sorted(tables.items()))
    newest_rows = "".join(
        f"| {m} | {item['sheet']['id']} | {item['sheet']['rows']:,} | `{item['sheet']['root']}` |\n"
        for m, item in index["markets"].items())
    kid = index["book"]["first_kid"]
    return f"""---
license: cc-by-4.0
pretty_name: "Agoranome inspector: the open sheet of machine payment offers"
language:
- en
tags:
- x402
- mpp
- ai-agents
- payments
- price-transparency
- croissant
size_categories:
- {_size(sum(int(e["body"].get("rows") or 0) for e in entries_of("sheet", entries)))}
configs:
{configs}---

# The open sheet of machine payment offers

{index['what']}

This is a mirror of [{machine.SITE}]({machine.SITE}), refreshed after each weekly run. The signed original is
there: every file here is named in its open book (`book.jsonl`, Ed25519, hash-chained) with its SHA-256, and each
sheet's rows fold into the Merkle root the book signs. One row per listing, with what it lists (`listed_*`), what
its endpoint asked when asked without paying (`asked_*`), and the verdict under the sheet's rule. Each config is one
market under one rule (`x402_sheet-2`, say), since a rule's table has its own columns.

## The newest sheets

| Market | Sheet | Rows | Merkle root |
|---|---|---|---|
{newest_rows}
## Check a file against the book

```
pip install "git+{machine.REPO}"
agoranome-inspector verify {machine.SITE} --all --key={kid}
```

The book's first key is `{kid}`. A file's SHA-256 here must be the one its book entry names; the verifier also
judges every row again under its sheet's rule. Each sheet is described as a Croissant 1.0 dataset in `croissant/`.

## Terms

Free under CC BY 4.0: cite "Agoranome inspector, sheet <id>, {machine.SITE}". Nothing here is for sale, and no
seller can pay to change a row.
"""


def stage(site: Path, out: Path, get: Optional[Callable[[str], bytes]] = None) -> Dict[str, Any]:
    """The folder to upload, from a site whose machine files are written (publish.write_index). A sheet file that
    has moved to a release asset (archive.py) is read from there; each file is checked against the book."""
    from agoranome_inspector import archive
    from agoranome_inspector.canonical import sha256_hex

    entries = parse((site / "book.jsonl").read_text(encoding="utf-8"))
    index = json.loads((site / machine.INDEX).read_text(encoding="utf-8"))
    if out.exists():
        shutil.rmtree(out)
    (out / "sheets").mkdir(parents=True)
    files = 0
    for e in entries_of("sheet", entries):
        for ref in (e["body"], e["body"].get("csv") or {}):
            rel = ref.get("file")
            if not rel:
                continue
            try:
                data = archive.read_site(site, rel, get)
            except (OSError, ValueError):
                continue
            if sha256_hex(data) == ref.get("sha256"):
                (out / rel).write_bytes(data)
                files += 1
    if (site / machine.CROISSANT_DIR).exists():
        shutil.copytree(site / machine.CROISSANT_DIR, out / machine.CROISSANT_DIR)
    for rel in ("book.jsonl", "head.json", machine.INDEX):
        shutil.copyfile(site / rel, out / rel)
    (out / "README.md").write_text(card(entries, index), encoding="utf-8")
    return {"files": files, "markets": sorted(index["markets"])}
