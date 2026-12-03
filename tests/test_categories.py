"""Kinds of job under cat-2 (categories.py, S8): filed from the published words, checked against 300 rows read by
hand, and checked again by the verifier from the pick table."""

import json
from pathlib import Path

from agoranome_inspector import categories
from agoranome_inspector.cli import main
from test_pick import published_site

SET = json.loads((Path(__file__).parent / "data" / "cat2_hand_checked.json").read_text())
# The digest of the rule's tables. The Lab's copy (AEAx src/revenue/insights/kinds.py, tests/test_kinds_cat2.py) holds
# the same: change both and both digests together, or the Lab and the inspector file a listing differently.
DIGEST = "9c69de9b3798439dcf9690c98a5a2cc8b2bb323d1ccd3804020d64cbedaa75f9"


def test_the_rule_is_the_one_the_lab_copied():
    import hashlib

    spec = {"kinds": [[k, label, s, w, [list(p) for p in pairs]] for k, label, s, w, pairs in categories.KINDS],
            "neutral": sorted(categories.NEUTRAL),
            "weights": [categories.STRONG, categories.WEAK, categories.PAIR, categories.REPEAT, categories.MIN_SCORE]}
    assert hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest() == DIGEST


def agree(rows, file):
    return sum(1 for r in rows if file(r) == r["kind"])


def test_cat2_agrees_with_the_hand_far_more_often_than_cat1():
    rows = SET["rows"]
    held = [r for r in rows if r["held_out"]]
    tuned = [r for r in rows if not r["held_out"]]
    assert len(rows) == 300 and len(held) == 100
    assert {r["kind"] for r in rows} <= set(categories.KEYS)
    cat2 = lambda r: categories.categorize(r["words"])   # noqa: E731
    cat1 = lambda r: r["cat1"]                            # noqa: E731
    # Measured on 3 Dec 2026: held out, cat-2 81 of 100 and cat-1 50; tuned on, cat-2 155 of 200 and cat-1 99. (83 and
    # 162 while a repeated word still added weight, which a seller could game.)
    assert agree(held, cat2) == 81 and agree(held, cat1) == 50
    assert agree(tuned, cat2) == 155 and agree(tuned, cat1) == 99


def test_the_misfiles_that_started_it_are_filed_where_a_buyer_would_look():
    # The words the pick table of 30 Nov 2026 published for each: cat-1 filed both under "PDF and OCR".
    bitrefill = ["base", "bitrefill", "check", "checkout", "code", "invoice", "lightn", "pay", "payment", "preimage",
                 "redemption", "retrieve", "siwx", "status", "usdc", "wallet", "x402"]
    clock = ["agent", "business", "calculate", "code", "count", "country", "date", "day", "deadline", "due", "holiday",
             "invoice", "iso", "jbarkule", "legal", "national", "public", "shipp", "skipp", "sla", "time", "tool",
             "two", "v1", "weekend", "work", "worker"]
    assert categories.categorize(bitrefill) != "documents"
    assert categories.categorize(clock) == "agent_tools"
    assert categories.categorize(["pdf", "pdf", "page", "extract", "text"]) == "documents"
    assert categories.categorize(["new", "new", "headline", "article"]) == "news"
    assert categories.categorize(["new", "invoice", "create"]) == "other"      # "new" alone is not news
    assert categories.categorize([]) == "other" and categories.categorize(["x402", "usdc", "pay"]) == "other"


def test_a_pick_row_filed_otherwise_than_its_words_fails_the_verifier(tmp_path, monkeypatch, capsys):
    site, kid = published_site(tmp_path, monkeypatch, capsys)
    entries = [json.loads(line) for line in (site / "book.jsonl").read_text().splitlines()]
    sheet_entry = next(e for e in entries if e["kind"] == "sheet")
    sheet = json.loads((site / sheet_entry["body"]["file"]).read_text())
    assert sheet["selection"]["categories"] == "cat-2"
    pick = next(e for e in entries if e["kind"] == "pick")
    table = json.loads((site / pick["body"]["file"]).read_text())
    assert table["categories"] == "cat-2"
    assert all(r["category"] == categories.categorize(r["words"]) for r in table["rows"])
    best = json.loads((site / next(e for e in entries if e["kind"] == "bestbuy")["body"]["file"]).read_text()) \
        if any(e["kind"] == "bestbuy" for e in entries) else None
    if best is not None:
        assert best["filed_by"] == {"x402": "cat-2"}
    assert main(["verify", str(site), f"--key={kid}"]) == 0
    capsys.readouterr()
    # Changing one row's kind (and its sheet row, so the table still follows from the sheet) is caught.
    from agoranome_inspector import pick as pick_lib
    words = {r["resource"]: r["words"] for r in table["rows"]}
    row = next(r for r in sheet["rows"] if r["resource"] in words)
    row["category"] = "news" if row["category"] != "news" else "media"
    again = pick_lib.table(sheet, words)
    assert "not filed as cat-2" in pick_lib.check_table(again, sheet)[0]


def test_repeating_a_word_does_not_move_a_listing():
    """A seller can't move its listing to another kind by saying a word again and again (the pick table keeps a
    word up to three times): a word counts once."""
    from agoranome_inspector import pick

    for word in ("image", "LLM", "PDF", "GPT"):
        found = pick.words(["Web search", f"Web search API with {word} {word} {word} {word}"])
        assert found.count(word.lower()) == 3 and categories.categorize(found) == "web_search", word
