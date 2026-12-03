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

"""Kinds of job, the rule `cat-2` ("Improving the Inspector's open sheet", S8, 3 Dec 2026).

`cat-1` (bazaar.categorize) took the first of eleven keyword patterns that matched anywhere in a listing's text, so
one word settled it: a Bitrefill invoice-status endpoint and a business-days clock sat under "PDF and OCR" because
their texts say "invoice", and 19% of x402 rows were "Other". On a hand-checked set of 300 rows of the sheet of
30 Nov 2026 (tests/data/cat2_hand_checked.json) it agreed with the hand on 149.

`cat-2` reads only the listing's published words: the sorted, stemmed words of its name, description, tags and
address that the pick table already publishes (pick.x402_words, at most 64 words, each at most three times). So
anyone can file a pick row again from the row alone, and the verifier does. No model reads a seller's words.

For each kind of job, every distinct telling word found adds its weight (strong 3, weak 1) once, however often the
listing says it, so a seller can't move its listing by repeating a word; a pair of words found together adds a
pair's weight. The kind with the highest score wins if it reaches MIN_SCORE, else the listing is "other". A tie goes to the
kind listed first. Words that every paid listing says (x402, usdc, pay, agent, api) are telling for none.

The kinds and their keys are the Lab's (src/revenue/insights/analysis.py), so the Lab's paid answers that take a
kind keep the same names. The by-kind chart, the best buys and the fair pick name the rule they were filed under.
"""

from collections import Counter
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

RULE = "cat-2"
OLD_RULE = "cat-1"
STRONG, WEAK, PAIR = 3.0, 1.0, 3.0
REPEAT = 0.0          # a repeated word adds nothing (it was 0.5 in the first draft, which a seller could game by
                      # saying "image image image"; the Lab's guard test caught it, 3 Dec 2026)
MIN_SCORE = 3.0

# (key, label, strong words, weak words, pairs). A word ending in "*" is a prefix of stemmed words.
KINDS: List[Tuple[str, str, str, str, Sequence[Tuple[str, str]]]] = [
    ("documents", "PDF and OCR",
     "pdf pdfs ocr docx pptx xlsx epub odt boleto",
     "document doc invoice receipt pars* parser spreadsheet excel csv file convert* scann*",
     [("extract", "document"), ("document", "pars*"), ("file", "convert*")]),
    ("media", "Image, audio and video",
     "image* video* audio speech tts transcri* voice photo* mp3 mp4 wav whisper elevenlab narration youtube opencv "
     "camera illustration flux midjourney stable",
     "generat* music caption media visual",
     [("text", "speech"), ("image", "generat*")]),
    ("ai_models", "AI model access",
     "llm llms gpt* claude gemini inference completion* embedd* llama qwen deepseek mistral ollama kimi glm "
     "moderation bittensor",
     "model ai chat openai prompt reason* classif* semantic",
     [("chat", "completion*"), ("ai", "model"), ("semantic", "similarity")]),
    ("web_search", "Web search",
     "serp serper websearch bing duckduckgo exa keenable",
     "search google query result snippet organic",
     [("web", "search"), ("search", "engine"), ("google", "search"), ("internet", "search")]),
    ("page_reading", "Page reading and scraping",
     "scrap* crawl* markdown webpage html render headless chromium screenshot browserbase browser wayback seo "
     "opengraph tiktok instagram reddit nostr bluesky tweet* mention*",
     "page read reader fetch url extract* article content metadata website site link* social post twitter "
     "linkedin influencer creator clean",
     [("web", "page"), ("fetch", "url"), ("url", "markdown"), ("page", "read"), ("open", "graph"),
      ("social", "post")]),
    ("news", "News",
     "headline gdelt geopolitic* journalism",
     "new article feed rss story topic event outlet sentiment intelligence",
     # "news" is stemmed to "new", which many texts say ("create a new invoice"): alone it is weak.
     [("new", "article"), ("new", "headline"), ("new", "feed"), ("new", "sentiment"), ("new", "outlet")]),
    ("market_data", "Stocks and market data",
     "stock* ticker forex fx ohlc equit* vwap coingecko perp perpetual cpi inflation treasury bond unemployment "
     "macro fomc fed econom* earning* edgar sec funding arbitrage polymarket volatility vix currency exchange",
     "price market quote trad* yield rate filing financial finance signal sentiment fear gre spread cap coin "
     "btc eth sol risk regime commodit* oil disclos* debt fiscal gdp deficit",
     [("market", "data"), ("price", "feed"), ("crypto", "price"), ("token", "price"), ("price", "usd"),
      ("exchange", "rate"), ("interest", "rate"), ("fund", "rate"), ("market", "cap"), ("price", "coin")]),
    ("enrichment", "People and company enrichment",
     "enrich* company companies contact lead leads linkedin whois person people vat lei gleif kyb kyc sanction* "
     "bounce disposable mailbox",
     "profile business regist* email phone follower bio employer entity legal identity deliverability",
     [("email", "verif*"), ("email", "valid*"), ("company", "profile"), ("user", "profile"), ("phone", "valid*")]),
    ("weather_geo", "Weather and location",
     "weather forecast temperature geocod* geolocat* geosearch geotag* geospatial geograph* geo map maps "
     "latitude longitude earthquake* tide aqi meteo* climate precipitation humidity satellite waze "
     "openstreetmap osm noaa usg airport* seismic postal postcode zipcode",
     # "location" is also an HTTP header a URL checker reports, and an IP's or a domain's lookup is not a place.
     "address city coordinate place traffic air quality wind region country travel location",
     [("ip", "geo*"), ("air", "quality"), ("address", "pars*"), ("address", "geocod*")]),
    ("chain_data", "On-chain data",
     "wallet* onchain blockchain defi dex nft evm solana ethereum erc erc20 gwei tvl defillama ens hedera "
     "honeypot rug drain* holder*",
     "token* crypto swap gas transaction* contract liquidity pool mint supply bitcoin btc eth sol chain",
     [("gas", "price"), ("token", "risk"), ("wallet", "balance"), ("send", "token")]),
    ("agent_tools", "Agent tools and MCP",
     "mcp uuid base64 lorem ipsum scratchpad kv workflow* utility converter calculator dice a2a readiness "
     "heartbeat notification transactional dispatcher",
     "tool memory schema validat* encod* decod* random generator timestamp holiday ping test proof discovery "
     "recommend* catalog storage queue notification convert*",
     # Tools for agents that pay: endpoints that test, probe, inspect or vouch for other x402 endpoints.
     [("agent", "tool"), ("work", "day"), ("business", "day"), ("send", "email"), ("x402", "test"),
      ("x402", "ping"), ("x402", "probe"), ("x402", "inspect"), ("x402", "challenge"), ("x402", "reliability"),
      ("x402", "verif*")]),
]
OTHER = ("other", "Other")
LABELS = {k: label for k, label, *_ in KINDS + [OTHER]}
KEYS = [k for k, *_ in KINDS] + [OTHER[0]]
# Every paid listing says these; they tell no kind of job apart.
NEUTRAL = frozenset("x402 usdc pay paid payment agent agents api v1 v2 v3 call per use return one data service "
                    "request worker vercel onrender railway production".split())


def _matcher(spec: str):
    exact = {w for w in spec.split() if not w.endswith("*")}
    prefixes = tuple(w[:-1] for w in spec.split() if w.endswith("*"))
    return lambda w: w in exact or (bool(prefixes) and w.startswith(prefixes))


def _one(pattern: str):
    return (lambda w: w.startswith(pattern[:-1])) if pattern.endswith("*") else (lambda w: w == pattern)


_COMPILED = [(key, _matcher(strong), _matcher(weak), [(_one(a), _one(b)) for a, b in pairs])
             for key, _, strong, weak, pairs in KINDS]


def scores(words: Iterable[str]) -> Dict[str, float]:
    """Each kind's score for a listing's published words (a list in which a word may repeat, up to three times)."""
    every = {w for w in words if isinstance(w, str)}
    tf = Counter(w for w in words if isinstance(w, str) and w not in NEUTRAL)
    found: Dict[str, float] = {}
    for key, strong, weak, pairs in _COMPILED:
        score = 0.0
        for w, n in tf.items():
            weight = STRONG if strong(w) else WEAK if weak(w) else 0.0
            if weight:
                score += weight * (1 + REPEAT * (min(n, 3) - 1))
        for a, b in pairs:     # a pair may name a word every listing says ("x402 test")
            if any(a(w) for w in every) and any(b(w) for w in every):
                score += PAIR
        if score:
            found[key] = score
    return found


def categorize(words: Iterable[str], scored: Optional[Dict[str, float]] = None) -> str:
    """The listing's kind of job under cat-2."""
    found = scores(words) if scored is None else scored
    if not found:
        return OTHER[0]
    order = {k: i for i, k in enumerate(KEYS)}
    best = min(found, key=lambda k: (-found[k], order[k]))
    return best if found[best] >= MIN_SCORE else OTHER[0]
