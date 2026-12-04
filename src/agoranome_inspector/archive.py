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

"""Older sheet files leave the Pages site for the repository's release assets (S11, 3 Dec 2026).

GitHub Pages serves a site of at most 1 GB, and each week adds about 15 MB of sheets, their tables and pick
tables (45 MB of sheets and 15 MB of pick tables after four weeks, on 3 Dec 2026). The files of the newest twelve
weeks stay on the site. An older one moves to an asset of a release named for its month (archive-2026-11), and
archive.json on the site says where each went.

The book is not touched. It keeps each file's SHA-256, so a reader that follows archive.json checks the bytes it
gets against the book exactly as before: archive.json needs no trust, and a wrong address only fails a check.
The newest file of each kind and market never moves, however old, and a file leaves the site only after its asset
has been read back from the release and matched the book.

  archive-plan   copies the files that are due, grouped by release, and writes plan.json beside them
  (the workflow uploads each group with `gh release upload`)
  archive-apply  reads each asset back, and only then takes the file off the site and names it in archive.json
"""

import json
import re
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from agoranome_inspector.book import Book
from agoranome_inspector.canonical import sha256_hex

MANIFEST = "archive.json"
KIND = "agoranome.inspector.archive"
PLAN = "plan.json"
KEEP_WEEKS = 12
MOVABLE = ("sheets/", "picks/", "restatements/", "samples/")
# Only a release asset of a GitHub repository: the verifier follows no other address archive.json gives.
ASSET_URL = re.compile(
    r"^https://github\.com/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+/releases/download/archive-\d{4}-\d{2}/[A-Za-z0-9._-]+$")
NOTE = ("Files of the open sheet older than twelve weeks, moved from the site to release assets to keep the site "
        "under GitHub Pages' size limit. The book still names each file's SHA-256: check the bytes against it.")


def _time(entry: Dict[str, Any]) -> datetime:
    return datetime.fromisoformat(str(entry.get("time") or "1970-01-01T00:00:00Z").replace("Z", "+00:00"))


def named(entries: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Every movable file the book names: its SHA-256 and the newest entry naming it."""
    out: Dict[str, Dict[str, Any]] = {}
    for e in entries:
        body = e.get("body") or {}
        for ref in (body, body.get("csv") if isinstance(body.get("csv"), dict) else None):
            rel = (ref or {}).get("file")
            if isinstance(rel, str) and rel.startswith(MOVABLE):
                out[rel] = {"sha256": ref.get("sha256"), "entry": e}
    return out


def _kept(entries: List[Dict[str, Any]]) -> set:
    """The files of the newest entry of each kind and market: they never move, however old."""
    newest: Dict[tuple, Dict[str, Any]] = {}
    for e in entries:
        body = e.get("body") or {}
        if isinstance(body.get("file"), str) and body["file"].startswith(MOVABLE):
            market = body.get("market") or str(body.get("id") or body["file"].split("/")[-1]).split("-")[0]
            newest[(e.get("kind"), market)] = e
    out = set()
    for e in newest.values():
        out.add(e["body"]["file"])
        csv = e["body"].get("csv")
        if isinstance(csv, dict) and csv.get("file"):
            out.add(csv["file"])
    return out


def tag_of(entry: Dict[str, Any]) -> str:
    return "archive-" + _time(entry).strftime("%Y-%m")


def asset_of(rel: str) -> str:
    """A release asset's name: one folder level, so the path's slash becomes two underscores."""
    return rel.replace("/", "__")


def moved(site: Path) -> Dict[str, Dict[str, Any]]:
    """What archive.json says has left the site, by path (empty when nothing has)."""
    try:
        found = json.loads((site / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    files = found.get("files") if isinstance(found, dict) else None
    return files if isinstance(files, dict) else {}


def href(moved_files: Dict[str, Dict[str, Any]], rel: str, base: str = "") -> str:
    """Where a reader finds a file: its release asset once moved, else its place on the site."""
    item = moved_files.get(rel)
    return item["url"] if item and ASSET_URL.match(str(item.get("url") or "")) else base + rel


def due(entries: List[Dict[str, Any]], keep_weeks: int = KEEP_WEEKS,
        already: Optional[Dict[str, Dict[str, Any]]] = None, cutoff: Optional[datetime] = None
        ) -> List[Dict[str, Any]]:
    """The files to move: named only by entries older than `keep_weeks` before the newest sheet (or than `cutoff`),
    not the newest of their kind and market, and not moved before."""
    sheets = [e for e in entries if e.get("kind") == "sheet"]
    if not sheets or (keep_weeks <= 0 and cutoff is None):
        return []
    cutoff = cutoff or max(_time(e) for e in sheets) - timedelta(weeks=keep_weeks)
    kept = _kept(entries)
    already = already or {}
    out = []
    for rel, item in sorted(named(entries).items()):
        if rel in kept or rel in already or _time(item["entry"]) >= cutoff:
            continue
        out.append({"file": rel, "sha256": item["sha256"], "tag": tag_of(item["entry"]), "asset": asset_of(rel)})
    return out


def plan(site: Path, out: Path, keep_weeks: int = KEEP_WEEKS, cutoff: Optional[datetime] = None) -> Dict[str, Any]:
    """Copy the files that are due into out/<tag>/<asset>, each checked against the book first, and write
    out/plan.json. A file missing from the site or not matching the book is listed under `skipped`, never moved."""
    entries = Book(str(site / "book.jsonl")).entries()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    files, skipped = [], []
    for item in due(entries, keep_weeks, moved(site), cutoff):
        path = site / item["file"]
        if not path.exists():
            skipped.append({**item, "why": "not on the site"})
            continue
        data = path.read_bytes()
        if sha256_hex(data) != item["sha256"]:
            skipped.append({**item, "why": "does not match the book"})
            continue
        (out / item["tag"]).mkdir(exist_ok=True)
        (out / item["tag"] / item["asset"]).write_bytes(data)
        files.append(item)
    found = {"kind": "agoranome.inspector.archive-plan", "keep_weeks": keep_weeks, "files": files,
             "skipped": skipped, "tags": sorted({x["tag"] for x in files})}
    (out / PLAN).write_text(json.dumps(found, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return found


def apply(site: Path, planned: Dict[str, Any], url_base: str, get: Callable[[str], bytes]) -> Dict[str, Any]:
    """Read each planned asset back from `url_base`/<tag>/<asset>. Only a file whose asset matches the book leaves
    the site and is named in archive.json; any other stays where it is and is listed under `kept`."""
    entries = Book(str(site / "book.jsonl")).entries()
    books = named(entries)
    files = dict(moved(site))
    gone, kept = [], []
    for item in planned.get("files") or []:
        rel = item["file"]
        url = f"{url_base.rstrip('/')}/{item['tag']}/{item['asset']}"
        want = (books.get(rel) or {}).get("sha256")
        if not ASSET_URL.match(url) or not want:
            kept.append({"file": rel, "why": "not an archive asset address" if want else "not in the book"})
            continue
        try:
            data = get(url)
        except Exception as exc:   # noqa: BLE001 - an asset not read back keeps its file on the site
            kept.append({"file": rel, "why": f"not read back ({type(exc).__name__})"})
            continue
        if sha256_hex(data) != want:
            kept.append({"file": rel, "why": "the asset does not match the book"})
            continue
        files[rel] = {"url": url, "sha256": want, "tag": item["tag"]}
        (site / rel).unlink(missing_ok=True)
        gone.append(rel)
    if files:
        body = {"kind": KIND, "note": NOTE, "files": dict(sorted(files.items()))}
        (site / MANIFEST).write_text(json.dumps(body, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return {"moved": len(gone), "kept": kept, "archived": len(files)}


def check(manifest: Any, entries: List[Dict[str, Any]]) -> List[str]:
    """archive.json names only files the book names, with the book's SHA-256 and a release asset's address."""
    if not isinstance(manifest, dict) or manifest.get("kind") != KIND or not isinstance(manifest.get("files"), dict):
        return ["archive.json is not an archive manifest"]
    books = named(entries)
    problems = []
    for rel, item in manifest["files"].items():
        if rel not in books:
            problems.append(f"{rel} is not a file the book names")
        elif not isinstance(item, dict) or item.get("sha256") != books[rel]["sha256"]:
            problems.append(f"{rel}'s SHA-256 is not the book's")
        elif not ASSET_URL.match(str(item.get("url") or "")):
            problems.append(f"{rel} points outside the repository's archive releases")
    return problems


def follow(read: Callable[[str], bytes], get: Callable[[str], bytes]) -> Callable[[str], bytes]:
    """A reader of the site that, for a file no longer there, follows archive.json to its release asset. The
    caller checks the bytes against the book as for any file."""
    state: Dict[str, Optional[Dict[str, Any]]] = {"files": None}

    def files() -> Dict[str, Any]:
        if state["files"] is None:
            try:
                found = json.loads(read(MANIFEST))
                state["files"] = found.get("files") if isinstance(found, dict) and isinstance(
                    found.get("files"), dict) else {}
            except Exception:   # noqa: BLE001 - no manifest: nothing has moved
                state["files"] = {}
        return state["files"] or {}

    def reader(rel: str) -> bytes:
        try:
            return read(rel)
        except OSError:
            if rel == MANIFEST:
                raise
            url = str((files().get(rel) or {}).get("url") or "")
            if not ASSET_URL.match(url):
                raise
            return get(url)

    return reader


def read_site(site: Path, rel: str, get: Optional[Callable[[str], bytes]] = None) -> bytes:
    """One file of a site on disk, from its release asset when it has moved."""
    if get is None:
        from agoranome_inspector.verify import http_get as get
    return follow(lambda r: (site / r).read_bytes(), get)(rel)
