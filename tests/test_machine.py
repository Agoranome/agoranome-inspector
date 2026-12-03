"""What the site gives programs (machine.py): the front door, one seller's rows with their proofs, the Lab's answers
kept apart, and how much of the index a sheet covers ("Improving the Inspector's open sheet", S3 to S6)."""

import json
import os

from agoranome_inspector import machine, measure, record
from agoranome_inspector.cli import main
from test_record import two_weeks


def entries_of_site(site):
    return [json.loads(line) for line in (site / "book.jsonl").read_text().splitlines()]


def test_the_front_door_names_only_what_the_book_signed(tmp_path, monkeypatch, capsys):
    site, kid = two_weeks(tmp_path, monkeypatch, capsys)
    entries = entries_of_site(site)
    found = json.loads((site / "index.json").read_text())
    assert found["kind"] == machine.KIND and found["book"]["first_kid"] == kid
    newest = [e for e in entries if e["kind"] == "sheet"][-1]
    x402 = found["markets"]["x402"]
    assert x402["sheet"]["id"] == "2026-11-23" and x402["sheet"]["seq"] == newest["seq"]
    assert x402["sheet"]["sha256"] == newest["body"]["sha256"] and x402["sheet"]["root"] == newest["body"]["root"]
    assert x402["pick"]["for_sheet"] == "2026-11-23" and x402["changes"]["since"] == "2026-11-16"
    assert machine.check_index(found, entries) == []
    # Coverage from the figures the sheet itself states.
    sheet = json.loads((site / newest["body"]["file"]).read_text())
    assert x402["coverage"]["index_listings"] == sheet["selection"]["index_listings"]
    assert x402["coverage"]["rows"] == newest["body"]["rows"]
    # The Lab's answers are named apart, as sold by the Lab and not by the inspector, and in no signed file.
    assert found["elsewhere"]["note"].startswith("Sold by the Agoranome Lab, not by the inspector")
    assert x402["elsewhere"]["live_status"]["url"].startswith("https://api.agoranome.com/")
    for e in entries:
        assert "api.agoranome.com" not in json.dumps(e["body"])
    assert "api.agoranome.com" not in (site / newest["body"]["file"]).read_text()
    # The same, in words; and robots, the sitemap and a Croissant file per sheet.
    words = (site / "llms.txt").read_text()
    assert "index.json" in words and "2026-11-23" in words and "not by the inspector" in words
    assert "Allow: /" in (site / "robots.txt").read_text()
    assert "sheets/2026-11-16.json" in (site / "sitemap.xml").read_text()
    croissant = json.loads((site / "croissant" / "2026-11-23.json").read_text())
    assert croissant["conformsTo"] == machine.CROISSANT
    assert croissant["distribution"][0]["sha256"] == newest["body"]["sha256"].removeprefix("0x")
    assert {f["name"] for f in croissant["recordSet"][0]["field"]} >= {"resource", "host", "answer"}
    page = (site / "index.html").read_text()
    assert '<script type="application/ld+json">' in page and 'rel="alternate" type="application/json"' in page
    assert "For programs" in page
    # A pointer the book did not sign fails the verifier.
    assert main(["verify", str(site), f"--key={kid}", "--json"]) == 0
    checks = {c["check"]: c for c in json.loads(capsys.readouterr().out)["checks"]}
    assert checks["index.json"]["ok"] and checks["rows x402"]["ok"]
    stale = json.loads(json.dumps(found))
    stale["markets"]["x402"]["sheet"] = {**stale["markets"]["x402"]["sheet"], "seq": 0}
    assert "does not name 2026-11-23, the newest x402 sheet" in machine.check_index(stale, entries)[0]
    found["markets"]["x402"]["pick"]["sha256"] = "0x" + "00" * 32
    (site / "index.json").write_text(json.dumps(found))
    assert main(["verify", str(site), f"--key={kid}"]) == 1
    assert "did not sign it" in capsys.readouterr().out


def test_each_sellers_rows_check_alone_and_hold_every_row(tmp_path, monkeypatch, capsys):
    site, kid = two_weeks(tmp_path, monkeypatch, capsys)
    entries = entries_of_site(site)
    newest = [e for e in entries if e["kind"] == "sheet"][-1]
    sheet = json.loads((site / newest["body"]["file"]).read_text())
    held = json.loads((site / "rows" / "x402" / "index.json").read_text())
    assert held["sheet"]["hash"] == newest["hash"]
    assert held["hosts"] == sorted({r["host"] for r in sheet["rows"]})
    path = site / "rows" / "x402" / "honest.example.json"
    found = json.loads(path.read_text())
    assert record.check(found, pinned_kid=kid) == []
    assert record.check_against(found, entries) == []
    assert len(found["weeks"][0]["rows"]) == sum(1 for r in sheet["rows"] if r["host"] == "honest.example")
    assert found["elsewhere"]["note"].startswith("Sold by the Agoranome Lab")
    assert main(["verify-record", str(path), f"--key={kid}", "--against", str(site)]) == 0
    capsys.readouterr()
    # Byte for byte the same when the page is made again, and not rewritten while the sheet is the same.
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in (site / "rows" / "x402").iterdir()}
    index_before = (site / "index.json").read_bytes()
    os.utime(path, ns=(1, 1))
    assert main(["pages", str(site)]) == 0
    capsys.readouterr()
    assert (site / "index.json").read_bytes() == index_before
    assert path.stat().st_mtime_ns == 1
    assert {p.name: p.read_bytes() for p in (site / "rows" / "x402").iterdir()} == {k: v[0] for k, v in
                                                                                   before.items()}
    # A dropped row, or a folder made from an older sheet, fails the verifier.
    found["weeks"][0]["rows"] = found["weeks"][0]["rows"][:-1]
    path.write_text(json.dumps(found))
    assert main(["verify", str(site), f"--key={kid}", "--all"]) == 1
    assert "not every row" in capsys.readouterr().out
    held["sheet"]["hash"] = "0x" + "00" * 32
    (site / "rows" / "x402" / "index.json").write_text(json.dumps(held))
    assert main(["verify", str(site), f"--key={kid}"]) == 1
    assert "made from another sheet" in capsys.readouterr().out
    # A host name that is not one cannot become a path.
    assert not machine._host_ok("../book") and not machine._host_ok("a/b") and machine._host_ok("api.example.com")


def test_where_the_listings_that_left_went(tmp_path):
    previous = {"id": "x402-2026-11-23", "rows": [{"resource": r} for r in ("a", "b", "c", "d")]}
    chosen = [{"resource": "a"}]
    listings = [{"resource": r} for r in ("a", "b", "c", "z")]
    left = measure.left_since(previous, chosen, listings, 3)
    assert left == {"since": "x402-2026-11-23", "left": 3, "not_in_index": 1, "under_bar": 2, "min_payers_30d": 3}
    assert measure.left_since(None, chosen, listings, 3) is None
    assert machine.left_words(left) == "1 no longer in the index, 2 still listed but under the bar of 3 payers"
    from agoranome_inspector import publish
    line = publish._coverage_line({"index": "https://api.cdp.coinbase.com/x", "index_listings": 91149, "rows": 3796,
                                   "share": "4.2%", "min_payers_30d": 3, "left": left})
    assert "<strong>3,796</strong> of the 91,149 listings in Coinbase&#x27;s index (4.2%)" in line
    assert "Of the 3 that left the sheet since x402-2026-11-23: 1 no longer in the index, 2 still" in line


def test_a_run_states_where_the_listings_that_left_went(tmp_path, monkeypatch, capsys):
    site, kid = two_weeks(tmp_path, monkeypatch, capsys)
    entries = entries_of_site(site)
    newest = [e for e in entries if e["kind"] == "sheet"][-1]
    sheet = json.loads((site / newest["body"]["file"]).read_text())
    left = sheet["selection"]["left"]
    assert left["since"] == "2026-11-16" and left["left"] == left["not_in_index"] + left["under_bar"]


def test_the_hub_copy_holds_the_signed_files_and_a_card(tmp_path, monkeypatch, capsys):
    """S10: the folder the weekly run uploads to the Hugging Face dataset, only with the HF_TOKEN secret."""
    import hashlib

    site, kid = two_weeks(tmp_path, monkeypatch, capsys)
    out = tmp_path / "hub"
    assert main(["hub-stage", str(site), "--out", str(out)]) == 0
    said = json.loads(capsys.readouterr().out)
    assert said["markets"] == ["x402"] and said["files"] == 4
    entries = entries_of_site(site)
    for e in [x for x in entries if x["kind"] == "sheet"]:
        data = (out / e["body"]["file"]).read_bytes()
        assert "0x" + hashlib.sha256(data).hexdigest() == e["body"]["sha256"]
    assert (out / "book.jsonl").read_bytes() == (site / "book.jsonl").read_bytes()
    readme = (out / "README.md").read_text()
    assert readme.startswith("---\nlicense: cc-by-4.0") and "config_name: x402_sheet-2\n  default: true" in readme
    assert f"--key={kid}" in readme and "mirror" in readme
    assert (out / "croissant" / "2026-11-23.json").exists()
    # Each market's config names its tables one by one, so a sheet whose id names no market is loaded all the same.
    assert "    - sheets/2026-11-16.csv\n    - sheets/2026-11-23.csv\n" in readme
