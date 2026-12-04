"""Older sheet files move to release assets and every reader follows them (archive.py, S11 of "Improving the
Inspector's open sheet", 3 Dec 2026)."""

import json
from datetime import datetime, timezone

import pytest

from agoranome_inspector import archive, hub, verify
from agoranome_inspector.cli import main
from test_record import two_weeks

BASE = "https://github.com/Agoranome/agoranome-inspector/releases/download"
LATER = datetime(2100, 1, 1, tzinfo=timezone.utc)


def entries_of_site(site):
    return [json.loads(line) for line in (site / "book.jsonl").read_text().splitlines()]


def uploaded(out):
    """What a release would serve: the planned folder, by asset address."""
    def get(url):
        tag, asset = url[len(BASE) + 1:].split("/")
        return (out / tag / asset).read_bytes()
    return get


def test_only_files_past_the_kept_weeks_are_due_and_never_the_newest():
    def entry(seq, kind, rel, day, market="x402"):
        return {"seq": seq, "kind": kind, "time": f"{day}T06:00:00Z",
                "body": {"file": rel, "sha256": f"0x{seq:064x}", "market": market}}

    weeks = ["2026-08-03", "2026-08-10", "2026-11-02", "2026-11-09"]
    entries = [entry(i, "sheet", f"sheets/x402-{d}.json", d) for i, d in enumerate(weeks)]
    entries.append(entry(9, "sheet", "sheets/mpp-2026-08-03.json", "2026-08-03", "mpp"))
    found = [x["file"] for x in archive.due(entries)]
    # 12 weeks before 9 Nov is 17 Aug: the two August x402 sheets are due; MPP's only sheet is its newest and stays.
    assert found == ["sheets/x402-2026-08-03.json", "sheets/x402-2026-08-10.json"]
    assert archive.due(entries)[0]["tag"] == "archive-2026-08"
    assert archive.due(entries)[0]["asset"] == "sheets__x402-2026-08-03.json"
    assert archive.due(entries, already={"sheets/x402-2026-08-03.json": {}})[0]["file"].endswith("08-10.json")
    assert archive.due(entries, keep_weeks=0) == []


def test_older_files_move_only_after_reading_back_and_every_reader_follows(tmp_path, monkeypatch, capsys):
    site, kid = two_weeks(tmp_path, monkeypatch, capsys)
    out = tmp_path / "archive"
    planned = archive.plan(site, out, cutoff=LATER)
    files = {x["file"] for x in planned["files"]}
    assert "sheets/2026-11-16.json" in files and "sheets/2026-11-16.csv" in files
    assert not any("2026-11-23" in f for f in files)       # the newest of each kind never moves
    # An asset that does not match the book, or cannot be read, leaves its file on the site.
    bad = archive.apply(site, planned, BASE, lambda url: b"not the sheet")
    assert bad["moved"] == 0 and len(bad["kept"]) == len(files) and (site / "sheets/2026-11-16.json").exists()
    assert not (site / archive.MANIFEST).exists()
    elsewhere = archive.apply(site, planned, "https://example.com/releases/download", uploaded(out))
    assert elsewhere["moved"] == 0 and "not an archive asset address" in elsewhere["kept"][0]["why"]
    done = archive.apply(site, planned, BASE, uploaded(out))
    assert done["moved"] == len(files) and not done["kept"]
    assert not (site / "sheets/2026-11-16.json").exists()
    manifest = json.loads((site / archive.MANIFEST).read_text())
    url = f"{BASE}/{planned['files'][0]['tag']}/sheets__2026-11-16.json"
    assert manifest["files"]["sheets/2026-11-16.json"]["url"] == url
    entries = entries_of_site(site)
    assert archive.check(manifest, entries) == []
    # Nothing is due twice.
    assert archive.plan(site, tmp_path / "again", cutoff=LATER)["files"] == []

    # The verifier reads every sheet, the moved ones from their assets, and checks them against the book.
    report = verify.verify(str(site), every=True, pinned_kid=kid, get=uploaded(out))
    assert report.ok, report.lines()
    names = {c["check"]: c for c in report.checks}
    assert names["archive.json"]["ok"] and names["sheet 2026-11-16 file"]["ok"]
    # A moved file whose asset changed fails, as a changed file on the site would.
    def changed(u):
        return b"{}" if u == url else uploaded(out)(u)
    assert not verify.verify(str(site), every=True, pinned_kid=kid, get=changed).ok
    # archive.json can point nowhere else.
    forged = json.loads(json.dumps(manifest))
    forged["files"]["sheets/2026-11-16.json"]["url"] = "https://example.com/x.json"
    assert "outside the repository's archive releases" in archive.check(forged, entries)[0]
    forged["files"]["sheets/2026-11-16.json"]["sha256"] = "0x" + "00" * 32
    assert "SHA-256 is not the book's" in archive.check(forged, entries)[0]
    (site / archive.MANIFEST).write_text(json.dumps(forged))
    with pytest.raises(OSError):
        archive.follow(lambda rel: (site / rel).read_bytes(), uploaded(out))("sheets/2026-11-16.json")
    (site / archive.MANIFEST).write_text(json.dumps(manifest))

    # The pages, sitemap and Croissant point at the asset; the Croissant still describes the CSV's columns.
    assert main(["pages", str(site)]) == 0
    capsys.readouterr()
    assert url in (site / "index.html").read_text()
    assert "sheets/2026-11-16.json" not in (site / "sitemap.xml").read_text()
    assert "sheets/2026-11-23.json" in (site / "sitemap.xml").read_text()
    described = json.loads((site / "croissant" / "2026-11-16.json").read_text())
    assert described["distribution"][0]["contentUrl"] == url
    assert {f["name"] for f in described["recordSet"][0]["field"]} >= {"resource", "host"}
    # The Hugging Face copy still holds every sheet.
    staged = hub.stage(site, tmp_path / "hub", uploaded(out))
    assert (tmp_path / "hub" / "sheets" / "2026-11-16.json").exists() and staged["files"] == 4


def test_the_commands_plan_and_apply(tmp_path, monkeypatch, capsys):
    site, _ = two_weeks(tmp_path, monkeypatch, capsys)
    assert main(["archive-plan", str(site), "--out", str(tmp_path / "a")]) == 0
    said = json.loads(capsys.readouterr().out)
    assert said["due"] == 0 and said["tags"] == []          # two weeks old: nothing is due
    plan_file = tmp_path / "a" / archive.PLAN
    assert json.loads(plan_file.read_text())["keep_weeks"] == 12
    assert main(["archive-apply", str(site), "--plan", str(plan_file), "--url-base", BASE]) == 0
    assert json.loads(capsys.readouterr().out)["moved"] == 0
