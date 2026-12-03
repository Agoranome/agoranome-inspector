"""The open sheet's fixes of 3 Dec 2026 (S1 of "Improving the Inspector's open sheet"): zero in dollars, signs named
by their sheet, a second RPC when the first gives no answer, gates from the accounts as they stand, and a model
call that fails said out loud."""

import json
import urllib.error

import pytest

from agoranome_inspector import bestbuy, models, pledge, signs
from agoranome_inspector.cli import main

from test_signs import fake_rpc, market


def test_zero_dollars_prints_as_cents_and_small_sums_keep_their_digits():
    assert pledge.usd(0) == "$0.00" and pledge.usd("0") == "$0.00"
    assert pledge.usd(450) == "$0.00045" and pledge.usd(3000) == "$0.003"
    assert pledge.usd(22800) == "$0.02" and pledge.usd(47_060_000) == "$47.06"


def _flaky(fails, then):
    """A post that raises `fails` (one exception per call, in order) and then answers as `then` does."""
    left = list(fails)
    calls = []

    def post(url, data):
        calls.append(url)
        if left:
            raise left.pop(0)
        return then(url, data)
    return post, calls


def test_an_rpc_that_gives_no_answer_is_tried_again_then_the_next_one():
    bad_gateway = urllib.error.HTTPError("https://one.example", 502, "Bad Gateway", {}, None)
    post, calls = _flaky([bad_gateway, OSError("reset")], fake_rpc(limit=10 ** 9))
    reader = signs.ChainReader(["https://one.example", "https://two.example"], post, pause=0, sleep=lambda s: None)
    assert reader.head() == 2_000_000
    assert calls == ["https://one.example"] * 3          # two failures, then the first RPC answered

    always = urllib.error.URLError("down")
    post, calls = _flaky([always] * signs.TRIES, fake_rpc(limit=10 ** 9))
    reader = signs.ChainReader(["https://one.example", "https://two.example"], post, pause=0, sleep=lambda s: None)
    assert reader.head() == 2_000_000
    assert calls[:signs.TRIES] == ["https://one.example"] * signs.TRIES and calls[-1] == "https://two.example"
    assert reader.rpc == "https://two.example"          # kept for the calls after it


def test_an_html_error_page_is_no_answer_and_a_json_rpc_error_is_the_callers():
    html_page = lambda url, data: b"<html><body>502 Bad Gateway</body></html>"  # noqa: E731
    reader = signs.ChainReader("https://one.example", html_page, pause=0, sleep=lambda s: None)
    with pytest.raises(signs.TransportError):
        reader.head()
    refused = lambda url, data: json.dumps({"error": {"code": -32005, "message": "range too large"}}).encode()  # noqa
    reader = signs.ChainReader(["https://one.example", "https://two.example"], refused, pause=0, sleep=lambda s: None)
    with pytest.raises(ValueError, match="range too large"):
        reader.head()
    assert reader.rpc == "https://one.example"
    with pytest.raises(ValueError):
        signs.ChainReader([], refused)


def _site_with_two_sheets_and_signs_for_the_first(tmp_path, monkeypatch, capsys):
    from agoranome_inspector import measure

    m = market()
    monkeypatch.setattr(measure, "IndexReader", lambda: m.reader())
    monkeypatch.setattr(measure, "SafeFetcher", lambda: m.fetcher())
    monkeypatch.setattr(pledge, "http_post", fake_rpc(limit=10 ** 9))
    key = tmp_path / "key.pem"
    main(["keygen", "--out", str(key)])
    site = tmp_path / "site"
    private = str(tmp_path / "p")
    assert main(["run", str(site), "--private", private, "--key-file", str(key), "--id", "2026-11-23",
                 "--concurrency", "2"]) == 0
    assert main(["signs", str(site), "--rpc", "https://rpc.example", "--key-file", str(key)]) == 0
    assert main(["trigger", str(site), "--key-file", str(key)]) == 0
    assert main(["run", str(site), "--private", private, "--key-file", str(key), "--id", "2026-11-30",
                 "--concurrency", "2"]) == 0
    assert main(["best-buy", str(site), "--key-file", str(key)]) == 0
    capsys.readouterr()
    return site, key


def test_signs_are_named_by_their_sheet_and_a_sheet_without_them_says_so(tmp_path, monkeypatch, capsys):
    site, _ = _site_with_two_sheets_and_signs_for_the_first(tmp_path, monkeypatch, capsys)
    page = (site / "index.html").read_text()
    assert "from the chain this week" not in page and "This week: <strong>" not in page
    assert "read for sheet 2026-11-23" in page
    assert "None were read for the newest sheet, 2026-11-30" in page
    assert "In the signs read for sheet 2026-11-23" in page
    best = (site / "best-buy" / "index.html").read_text()
    assert "delivery signs not read from the chain for this sheet" in best
    assert "0 with repeat payers" not in best and "not a count of zero" in best


def test_a_best_buy_page_with_signs_names_their_sheet():
    found = {"sources": {"signs": {"seq": 4, "sheet": "2026-11-23"}},
             "categories": [{"label": "Web search", "listings": 2, "with_repeat_payers": 1, "rows": []}]}
    page = bestbuy.page(found, "best-buy/x.json")
    assert "1 with repeat payers on the chain" in page and "read for sheet <code>2026-11-23</code>" in page


def test_the_gates_money_line_follows_the_newest_closed_month(monkeypatch):
    from agoranome_inspector import gates as gates_lib
    from agoranome_inspector import publish

    gate = {"seq": 15, "kind": "gates", "body": {
        "as_of": "2026-11-16", "money": "open", "gates": {i: {"status": "open", "by": None} for i in gates_lib.IDS},
        "earned_month": {"period": "2026-10", "close_seq": 13, "earned_atomic": "0", "bar_atomic": "47060000",
                         "covers": False}}, "hash": "0x" + "1" * 64}
    october = {"seq": 13, "kind": "close", "body": {"period": "2026-10", "earned_atomic": "0"}}
    november = {"seq": 48, "kind": "close", "body": {"period": "2026-11", "earned_atomic": "152000"}}
    section = publish._gates_section([october, gate, november])
    assert "The newest closed month, 2026-11, earned $0.15" in section and "$0." + " " not in section
    assert "page of 2026-11-16 states" in section


def test_a_failed_model_call_is_a_warning_in_a_github_run(monkeypatch, capsys, tmp_path):
    class Broken:
        class messages:
            @staticmethod
            def count_tokens(**kw):
                raise RuntimeError("model: claude-x is not a model\nsecond line")

    ledger = models.Ledger(str(tmp_path / "spend.jsonl"))
    ledger.path.write_text("")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert models.ask("weekly-note", "s", "u", max_tokens=10, client=Broken(), ledger=ledger) is None
    out = capsys.readouterr()
    assert "::warning title=Model call failed::model: weekly-note: no answer (RuntimeError: model: claude-x is not " \
           "a model second line)" in out.out
    monkeypatch.delenv("GITHUB_ACTIONS")
    assert models.ask("weekly-note", "s", "u", max_tokens=10, client=Broken(), ledger=ledger) is None
    assert "::warning" not in capsys.readouterr().out


def test_files_beside_the_book_are_linked_and_own_books_come_after_the_market(tmp_path, monkeypatch, capsys):
    from agoranome_inspector import publish

    site, _ = _site_with_two_sheets_and_signs_for_the_first(tmp_path, monkeypatch, capsys)
    (site / "notes").mkdir()
    (site / "notes" / "mpp-2026-11-23.md").write_text("# The week\n")
    (site / "notes" / "x402-2026-11-30.md").write_text("# The week\n")
    (site / "studies").mkdir()
    (site / "studies" / "verdict-influence-2026-11-11.json").write_text("{}")
    assert main(["pages", str(site)]) == 0
    page = (site / "index.html").read_text()
    assert '<a href="notes/x402-2026-11-30.md">the note on the week of 2026-11-30</a>' in page
    assert 'href="studies/verdict-influence-2026-11-11.json"' in page and "buyer-test/" not in page
    assert publish._own_books_section("") == ""
    inner = publish._own_books_section("<h2>The 15% pledge</h2><p>x</p>")
    assert inner.startswith("<h2>Agoranome's own books</h2>") and "<h3>The 15% pledge</h3>" in inner
