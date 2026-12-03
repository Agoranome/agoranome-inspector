"""The week's sample below the bar (sample.py, S7): drawn at random from the listings with 1 or 2 payers, asked the
same way, signed apart, and in no figure of the sheet."""

import json

from agoranome_inspector import measure, sample
from agoranome_inspector.cli import main
from test_pick import published_site


def entries_of_site(site):
    return [json.loads(line) for line in (site / "book.jsonl").read_text().splitlines()]


def test_the_draw_is_random_to_a_seller_and_the_same_for_anyone():
    pool = [{"resource": f"https://s{i}.example/x", "host": f"s{i}.example", "payers_30d": 1 + i % 2}
            for i in range(50)]
    first = measure.draw(pool, 10, "x402-2026-12-07")
    assert len(first) == 10 and first == measure.draw(list(reversed(pool)), 10, "x402-2026-12-07")
    assert first != measure.draw(pool, 10, "x402-2026-12-14")      # a new draw each week
    assert measure.draw(pool, 0, "x") == [] and len(measure.draw(pool, 99, "x")) == 50
    listings = [{"resource": "a", "payers_30d": 2, "calls_30d": 1}, {"resource": "a", "payers_30d": 1},
                {"resource": "b", "payers_30d": 0}, {"resource": "c", "payers_30d": 3},
                {"resource": "d", "payers_30d": 1}]
    under = measure.under_bar(listings, [{"resource": "d"}], 3)
    assert [x["resource"] for x in under] == ["a"] and under[0]["payers_30d"] == 2


def test_the_sample_is_signed_apart_and_in_no_figure_of_the_sheet(tmp_path, monkeypatch, capsys):
    site, kid = published_site(tmp_path, monkeypatch, capsys)
    entries = entries_of_site(site)
    sheet_entry = [e for e in entries if e["kind"] == "sheet"][-1]
    found = [e for e in entries if e["kind"] == "sample"]
    assert len(found) == 1
    b = found[0]["body"]
    assert b["id"] == sheet_entry["body"]["id"] + sample.SUFFIX and b["of"]["seq"] == sheet_entry["seq"]
    assert (b["pool"], b["drawn"], b["under_payers_30d"]) == (1, 1, 3)
    drawn = json.loads((site / b["file"]).read_text())
    assert [r["host"] for r in drawn["rows"]] == ["quiet.example"]
    assert drawn["rows"][0]["verdict"]["answer"] == "payable"
    # Not on the sheet, nor in its summary, pick table or index.json's coverage; payer counts nowhere.
    sheet = json.loads((site / sheet_entry["body"]["file"]).read_text())
    assert "quiet.example" not in {r["host"] for r in sheet["rows"]}
    assert sheet_entry["body"]["summary"]["rows"] == len(sheet["rows"])
    pick = [e for e in entries if e["kind"] == "pick"][-1]
    assert "quiet.example" not in (site / pick["body"]["file"]).read_text()
    assert "payers_30d\": 2" not in (site / b["file"]).read_text() and "l30Days" not in (site / b["file"]).read_text()
    index = json.loads((site / "index.json").read_text())
    assert index["markets"]["x402"]["coverage"]["rows"] == len(sheet["rows"])
    assert index["markets"]["x402"]["sample"]["drawn"] == 1
    assert "In no figure of the sheet" in index["markets"]["x402"]["sample"]["words"]
    page = (site / "index.html").read_text()
    assert "Below the bar: a sample" in page and "1 listings drawn at random from the 1 with 1 to 2 payers" in page
    assert main(["verify", str(site), f"--key={kid}", "--json"]) == 0
    checks = {c["check"]: c for c in json.loads(capsys.readouterr().out)["checks"]}
    assert checks[f"sample {b['id']}"]["ok"] and checks[f"sheet {b['id']} verdicts"]["ok"]
    # A changed verdict, or a draw the file does not state, fails.
    drawn["selection"]["sample"]["pool"] = 99
    (site / b["file"]).write_bytes(json.dumps(drawn).encode())
    assert main(["verify", str(site), f"--key={kid}"]) == 1
    capsys.readouterr()


def test_no_sample_when_asked_for_none(tmp_path, monkeypatch, capsys):
    from agoranome_inspector import measure as m
    from fakes import standard_market

    market = standard_market()
    monkeypatch.setattr(m, "IndexReader", lambda: market.reader())
    monkeypatch.setattr(m, "SafeFetcher", lambda: market.fetcher())
    key = tmp_path / "key.pem"
    main(["keygen", "--out", str(key)])
    site = tmp_path / "site"
    assert main(["run", str(site), "--private", str(tmp_path / "p"), "--key-file", str(key), "--id", "2026-11-16",
                 "--sample", "0"]) == 0
    capsys.readouterr()
    assert not [e for e in entries_of_site(site) if e["kind"] == "sample"]
    assert "Below the bar" not in (site / "index.html").read_text()
