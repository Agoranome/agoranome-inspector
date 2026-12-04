"""S2 of "Improving the Inspector's open sheet" (3 Dec 2026): a host with more MPP listings than a run asks is asked
a window of them that moves on each week, so every listing is asked in turn; the page gives the payable share of
those asked beside the share of all listings."""

import math

from agoranome_inspector import mpp
from agoranome_inspector.measure import Settings, take, window

from fakes_mpp import MppMarket, answer, by_path, challenge, endpoint, payment, service


def test_the_window_moves_on_by_the_cap_and_covers_every_listing():
    assert window(80, 100, 7) is None and window(580, 100, None) is None
    listings = [{"resource": f"r{i:03d}"} for i in range(580)]
    asked = set()
    turns = math.ceil(580 / 100)
    for turn in range(turns):
        got = take(listings, 100, turn)
        assert len(got) == 100
        asked.update(x["resource"] for x in got)
    assert len(asked) == 580
    assert [x["resource"] for x in take(listings, 100, 5)][-1] == "r019"      # wraps past the end
    assert take(listings, 100, None) == listings[:100]


def _crowded(n=7):
    paths = [f"/v1/item{i}" for i in range(n)]
    catalog = {"version": 1, "services": [service("big", [endpoint("GET", p, payment("10000")) for p in paths]),
                                          service("small", [endpoint("GET", "/v1/one", payment("10000"))])]}
    sellers = {"big.example": by_path({f"GET {p}": answer(challenge("10000")) for p in paths}),
               "small.example": by_path({"GET /v1/one": answer(challenge("10000"))})}
    return MppMarket(catalog, sellers)


def _run(market, day, per_host=3):
    settings = Settings(concurrency=2, host_pause=0, retry_pause=0, confirm_pause=0, per_host=per_host)
    found = mpp.run(f"mpp-{day}", reader=market.catalog_reader(), fetcher=market.fetcher(), settings=settings,
                    specs=mpp.SpecReader(market.fetcher()), clock=lambda: f"{day}T06:00:00Z")
    return found, mpp.build(found)


def test_a_crowded_mpp_host_is_asked_a_different_window_each_week():
    market = _crowded()
    found, sheet = _run(market, "2026-11-30")
    rotation = sheet["probe"]["rotation"]
    assert set(rotation["hosts"]) == {"big.example"} and rotation["hosts"]["big.example"]["listings"] == 7
    first = {r["resource"] for r in sheet["rows"] if r["host"] == "big.example"
             and r["verdict"]["answer"] != "not_asked"}
    _, later = _run(_crowded(), "2026-12-07")
    second = {r["resource"] for r in later["rows"] if r["host"] == "big.example"
              and r["verdict"]["answer"] != "not_asked"}
    assert len(first) == len(second) == 3 and first != second
    assert later["probe"]["rotation"]["turn"] == sheet["probe"]["rotation"]["turn"] + 1
    # A host that fits is asked whole, every week.
    assert all(r["verdict"]["answer"] == "payable" for r in later["rows"] if r["host"] == "small.example")


def test_the_page_gives_the_share_of_those_asked(tmp_path):
    from agoranome_inspector import charts, publish

    _, sheet = _run(_crowded(300), "2026-11-30", per_host=100)
    section = publish._market_section(sheet)
    assert ("Of the 101 listings asked in this run, 101 (100.0%) gave an offer an agent can pay; 200 were not "
            "reached.") in section
    assert "a different 100 of them each week" in section
    chart = charts.answers_chart({"mpp": sheet})
    assert "MPP: 34% (100% of those asked)" in chart
