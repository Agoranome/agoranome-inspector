"""A second start of the weekly run in the same week runs nothing (S12, 3 Dec 2026): the Lab's Cloud Scheduler starts
it on time, and GitHub's own schedule, kept as a back-up, often comes hours later."""

import json
from datetime import datetime, timedelta

from agoranome_inspector.cli import main
from test_record import two_weeks


def test_a_market_signed_in_the_last_hours_is_not_run_again(tmp_path, monkeypatch, capsys):
    site, _ = two_weeks(tmp_path, monkeypatch, capsys)
    newest = [json.loads(x) for x in (site / "book.jsonl").read_text().splitlines()
              if json.loads(x)["kind"] == "sheet"][-1]
    signed = datetime.fromisoformat(newest["time"].replace("Z", "+00:00"))
    later = (signed + timedelta(hours=13)).isoformat()
    assert main(["published", str(site), "--market", "x402", "--now", later]) == 0
    assert json.loads(capsys.readouterr().out)["sheet"] == newest["body"]["id"]
    week = (signed + timedelta(days=7)).isoformat()
    assert main(["published", str(site), "--market", "x402", "--now", week]) == 1
    assert main(["published", str(site), "--market", "mpp", "--now", later]) == 1
    assert main(["published", str(tmp_path / "nowhere"), "--market", "x402"]) == 1
