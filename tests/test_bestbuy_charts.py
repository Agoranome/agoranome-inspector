"""Charts on the best-buy page (Shariar 2026-12-03: "Add advanced visualization to Best Buy kind of job"): drawn only
from the signed best-buy file, each with its figures in a table, sellers counted once, never a seller's name, and a
chain that was not read said as such, never shown as a zero."""

import copy
import io
import re
import urllib.error
from decimal import Decimal

import pytest

from agoranome_inspector import bestbuy, pledge, signs
from agoranome_inspector import bestbuy_charts as bc
from agoranome_inspector.charts import MIN_GROUP
from agoranome_inspector.cli import main

from test_signs import fake_rpc, market


def row(host, price, market="x402", honest=0, fair=False, real=None, repeat=None, n=0):
    r = {"resource": f"https://{host}/v1/{n}", "host": host, "market": market, "price_usd": price, "honest": honest,
         "fair_offer": fair}
    if real is not None:
        r["signs"] = {"real_payers": real, "repeat_payers": repeat or 0}
    return r


def kind(key, rows):
    return {"category": key, "label": bestbuy.LABELS.get(key, key), "listings": len(rows),
            "with_repeat_payers": sum(1 for r in rows if (r.get("signs") or {}).get("repeat_payers")), "rows": rows}


def file_of(*kinds, read=True):
    return {"kind": bestbuy.KIND, "format": 1, "rule": bestbuy.RULE, "categories": list(kinds),
            "sources": {"picks": [{"seq": 3, "market": "x402", "sheet": "x402-2026-11-30"},
                                  {"seq": 5, "market": "mpp", "sheet": "mpp-2026-11-30"}],
                        "signs": {"seq": 6, "sheet": "x402-2026-11-30"} if read else None,
                        "reports_through": None}}


def big_web(read=True):
    """A web-search kind of 120 endpoints from 40 sellers: 30 read on the chain (10 with a buyer back, 12 with real
    payers none back, 8 with none), 10 not read; and an MPP kind of 30 from 3 sellers."""
    rows = []
    for i in range(40):
        host = f"s{i:02d}.example"
        signs_of = ({} if i >= 30 or not read else
                    {"real": 7, "repeat": 2} if i < 10 else {"real": 3, "repeat": 0} if i < 22 else {"real": 0})
        for j in range(3):
            price = ["0.001", "0.005", "0.02"][(i + j) % 3] if i < 30 else "0.3"
            rows.append(row(host, price, honest=2 if (i, j) == (5, 0) else 0, fair=(i, j) == (0, 0), n=j,
                            **signs_of))
    mpp = [row(f"m{i % 3}.example", ["0.05", "0.1", "2"][i % 3], market="mpp", honest=1 if i < 4 else 0, n=i)
           for i in range(30)]
    return file_of(kind("web_search", rows), kind("ai", mpp), read=read)


def test_prices_fall_in_round_bands_on_one_log_scale():
    assert [bc.band_of(Decimal(p)) for p in ("0", "0.00005", "0.0003", "0.000999", "0.001", "0.003", "0.0099",
                                              "0.3", "3", "50")] == [0, 0, 1, 1, 2, 3, 3, 7, 9, 9]
    assert [bc.band_name(i) for i in (0, 2, 6, 9)] == ["under $0.0003", "$0.001 to $0.003", "$0.10 to $0.30",
                                                        "$3.00 or more"]
    assert (bc.at(Decimal("0.0001")), bc.at(Decimal("0.01")), bc.at(Decimal("10")), bc.at(Decimal("0"))) == \
        (0, 40, 100, 0)
    assert bc.at(Decimal("1000")) == 100 and bc._usd(Decimal("0.1")) == "$0.10" and bc._usd(Decimal("0.0042")) \
        == "$0.0042" and bc._usd(Decimal("1000")) == "$1,000.00"
    # The nearest rank: at least half cost no more than the middle price, which is a price someone asks.
    assert bc.quantile([Decimal(x) for x in ("1", "2", "3", "4")], .5) == Decimal("2")
    assert bc.quantile([], .5) is None


def test_a_kind_keeps_the_labs_name_and_an_mpp_word_is_made_readable():
    assert bc.label({"category": "web_search"}) == "Web search" and bc.label({"category": "ai"}) == "AI"
    assert bc.label({"category": "web-scraping"}) == "Web scraping" and bc.label({"category": "data"}) == "Data"
    assert bc.anchor("web_search") == "kind-web_search" and bc.anchor('a"<b') == "kind-a--b"


def test_signs_are_counted_by_seller_and_mpp_sellers_are_never_read():
    found = big_web()
    web, ai = bc.figures(found)
    assert (web["n"], web["sellers"], web["x402_sellers"]) == (120, 40, 40)
    assert web["signs"] == [10, 12, 8, 10]          # back, real none back, no real payers, not read
    assert web["honest"] == [119, 0, 1] and web["fair_offer"] == 1 and len(web["sellers_read"]) == 30
    # A seller's price is the lowest its endpoints in the kind ask.
    assert {p for p, _, _ in web["sellers_read"]} == {Decimal("0.001")}
    assert ai["x402_sellers"] == 0 and ai["signs"] == [0, 0, 0, 0] and ai["label"] == "AI" and not ai["lab"]
    assert bc.signs_said(ai) == "MPP sellers are not read on the chain"
    assert bc.signs_said(web) == "10 of 30 sellers read had a buyer come back"
    unread = bc.figures(big_web(read=False))[0]
    assert unread["signs"] == [0, 0, 0, 40] and bc.signs_said(unread) == "not read from the chain this week"


def test_a_week_the_chain_was_not_read_says_so_and_never_shows_a_zero():
    found = big_web(read=False)
    page = bestbuy.page(found, "best-buy/2026-11-30-abc.json",
                        {"file": "signs/x402-2026-11-23.json", "sheet": {"seq": 28, "id": "x402-2026-11-23"}})
    assert "with repeat payers on the chain" not in page and "0 with repeat payers" not in page
    assert 'class="notice"' in page and "not read, not zero" in page and "<code>x402-2026-11-30</code>" in page
    assert '<a href="../signs/x402-2026-11-23.json">' in page
    assert "120 endpoints from 40 sellers in the running; delivery signs were not read from the chain this week." \
        in page
    assert "30 endpoints from 3 sellers in the running; MPP sellers are not read on the chain." in page
    # No payers chart without a read; the tiles say "Not read" and why.
    assert "Price and paying buyers" not in page
    assert "<b>Not read</b><span>the chain was not read for this week&#x27;s sheet</span>" in page
    assert "<b>Not read</b><span>MPP sellers are not read on the chain</span>" in page
    # A week that was read has no notice.
    assert 'class="notice"' not in bestbuy.page(big_web(), "best-buy/x.json")


def test_the_page_groups_kinds_by_who_named_them_and_links_each_from_the_glance():
    page = bestbuy.page(big_web(), "best-buy/2026-11-30-abc.json")
    lab, mpp = page.index("Kinds of job by the lab's keyword rules"), page.index("as MPP's catalog names")
    assert lab < page.index('<h3 id="kind-web_search">Web search</h3>') < mpp < page.index('<h3 id="kind-ai">AI</h3>')
    assert '<a href="#kind-web_search">Web search</a>' in page and '<a href="#kind-ai">AI</a>' in page
    assert "120 endpoints from 40 sellers in the running, 30 of them from sellers with repeat payers on the chain." \
        in page
    assert "The first 10 of 120, in the rule's order" in page
    # The glance counts every seller once, across kinds, and names each part of both bars.
    assert "150 endpoints from 43 sellers in 2 kinds of job" in page
    assert "Of the x402 sellers read on the chain, 10 of 30 had a buyer come back." in page
    assert 'aria-label="Web search, delivery signs of its sellers: a buyer came back: 10; real payers, none came ' \
           'back: 12; no real payers: 8; not read: 10"' in page
    assert page.count("<script>") == 1


def test_each_kind_gets_tiles_its_prices_and_its_payers_with_their_figures():
    web = bc.figures(big_web())[0]
    tiles = bc.tiles(web)
    assert re.findall(r"<b>(.*?)</b>", tiles) == ["$0.005", "40", "99%", "10 of 30", "1"]
    assert "endpoint promises to settle only on delivery" in tiles
    prices = bc.prices_chart(web)
    assert "Half of its 120 endpoints cost at most $0.005 a call; the middle 80% ask $0.001 to $0.30." in prices
    assert "<td>$0.001 to $0.003</td><td>30</td><td>25%</td>" in prices
    assert "<td>$0.10 to $0.30</td>" not in prices and "<td>$0.30 to $1.00</td><td>30</td><td>25%</td>" in prices
    assert prices.count('class="hist-col"') == 10 and 'class="hist-mid" style="left:33.98%"' in prices
    payers = bc.payers_chart(web)
    assert "Of 30 sellers read on the chain, 22 had real payers in 30 days and 10 had a buyer come back." in payers
    assert "At the middle, sellers whose buyers came back ask $0.001 a call; the others, $0.001." in payers
    assert "<td>$0.001 to $0.003</td><td>5 to 19</td><td>10</td><td>10</td>" in payers
    assert "<td>$0.001 to $0.003</td><td>none</td><td>8</td><td>0</td>" in payers
    assert "10 sellers not read on the chain are left out." in payers
    # 10 of 30 sellers in one cell is a third of them: the brightest shade.
    assert 'class="b5" data-v="10 sellers · 10 with repeat payers"' in payers
    # Never a seller's name in a chart: hosts are only in the tables of rows.
    drawn = bc.overview(bc.figures(big_web()), big_web()) + bc.panel(web)
    assert not any(f"s{i:02d}.example" in drawn for i in range(40))


def test_no_picture_from_a_handful():
    small = [row(f"h{i}.example", "0.001", real=1, repeat=1, n=i) for i in range(bc.MIN_KIND - 1)]
    k = bc.figures(file_of(kind("news", small)))[0]
    assert bc.prices_chart(k) == "" and bc.payers_chart(k) == "" and 'class="tiles"' in bc.panel(k)
    assert "kind-charts" not in bc.panel(k)
    # The chart of every kind wants two kinds of MIN_GROUP endpoints, and names the ones it leaves out.
    many = [row(f"x{i}.example", "0.002", n=i) for i in range(MIN_GROUP)]
    dear = [row(f"y{i}.example", "0.05", market="mpp", n=i) for i in range(MIN_GROUP)]
    found = file_of(kind("news", small), kind("chain_data", many), kind("data", dear))
    out = bc.ranges_chart(bc.figures(found))
    assert "The middle price runs from $0.002 a call (On-chain data) to $0.05 (Data)." in out
    assert out.index("On-chain data") < out.index(">Data<") and "their own part: News." in out
    assert out.count('class="rng-row"') == 2 and "x402</li>" in out and "MPP</li>" in out
    assert bc.ranges_chart(bc.figures(file_of(kind("chain_data", many)))) == ""


def test_the_page_only_reads_the_file_and_escapes_what_it_shows():
    found = big_web()
    found["categories"][0]["rows"][0]["resource"] = 'https://s00.example/<script>alert(1)</script>'
    before = copy.deepcopy(found)
    page = bestbuy.page(found, "best-buy/x.json")
    assert found == before and "<script>alert" not in page and "&lt;script&gt;alert(1)" in page
    assert bestbuy.page(found, "best-buy/x.json") == page


def test_the_weekly_commands_name_the_newest_signs_when_the_chain_was_not_read(tmp_path, monkeypatch, capsys):
    from agoranome_inspector import measure

    m = market()
    monkeypatch.setattr(measure, "IndexReader", lambda: m.reader())
    monkeypatch.setattr(measure, "SafeFetcher", lambda: m.fetcher())
    monkeypatch.setattr(pledge, "http_post", fake_rpc(limit=10 ** 9))
    key = tmp_path / "key.pem"
    main(["keygen", "--out", str(key)])
    site = tmp_path / "site"
    assert main(["run", str(site), "--private", str(tmp_path / "p"), "--key-file", str(key), "--id", "2026-11-16",
                 "--concurrency", "2"]) == 0
    assert main(["best-buy", str(site), "--key-file", str(key)]) == 0
    page = (site / "best-buy" / "index.html").read_text()
    assert "not read, not zero" in page and "The newest signs in the book" not in page
    assert main(["signs", str(site), "--rpc", "https://rpc.example", "--key-file", str(key)]) == 0
    assert main(["best-buy", str(site), "--key-file", str(key)]) == 0
    page = (site / "best-buy" / "index.html").read_text()
    assert "not read, not zero" not in page and "Web search" in page and "Every kind of job at a glance" in page
    capsys.readouterr()
    (site / "best-buy" / "index.html").write_text("old", encoding="utf-8")
    assert main(["pages", str(site)]) == 0
    assert (site / "best-buy" / "index.html").read_text() == page


def http_error(code):
    return urllib.error.HTTPError("https://rpc.example", code, "Bad Gateway", {}, io.BytesIO(b""))


def test_the_chain_reader_tries_again_when_the_rpc_fails_in_passing():
    good = fake_rpc(limit=10 ** 9)
    failures = [http_error(502), urllib.error.URLError("reset"), TimeoutError()]
    waits = []

    def flaky(url, data):
        if failures:
            raise failures.pop(0)
        return good(url, data)
    reader = signs.ChainReader("https://rpc.example", flaky, pause=0, sleep=waits.append)
    assert reader.head() > 0 and waits == [2.0, 4.0, 8.0]

    def refused(url, data):
        raise http_error(403)
    waits.clear()
    with pytest.raises(urllib.error.HTTPError):
        signs.ChainReader("https://rpc.example", refused, sleep=waits.append).head()
    assert waits == []

    def down(url, data):
        raise http_error(503)
    with pytest.raises(urllib.error.HTTPError):
        signs.ChainReader("https://rpc.example", down, sleep=waits.append, tries=3).head()
    assert waits == [2.0, 4.0]
    # An answer the RPC gave (a range too large) is still read again in halves, not waited on.
    waits.clear()
    halves = signs.ChainReader("https://rpc.example", fake_rpc(limit=4_000), chunk=10_000, pause=0,
                               sleep=waits.append)
    halves.logs(["0x" + "01" * 20], 1, 20_000)
    assert waits == [] and halves.chunk < 10_000
