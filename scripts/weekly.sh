#!/usr/bin/env bash
# The weekly run, as the "Weekly sheet" workflow runs it.
#
# 1. Take the published site from the gh-pages branch (or start it, the first time).
# 2. Read the index, ask every listing with real demand without paying, judge, and sign the sheet and its change
#    log into the site's open book.
# 3. Verify the whole site with the one command anyone would use.
# 4. Only then commit it to gh-pages, which GitHub Pages serves.
#
# Nothing is measured or published while the INSPECTOR_SIGNING_KEY secret is unset. The private run file (the
# index's payer and call counts) is written outside the site and thrown away with the runner.
set -euo pipefail

BRANCH="${PAGES_BRANCH:-gh-pages}"
SITE="${SITE_DIR:-site}"
PRIVATE="${PRIVATE_DIR:-${RUNNER_TEMP:-/tmp}/inspector-private}"
INSPECTOR="${INSPECTOR:-agoranome-inspector}"

if [ -z "${INSPECTOR_SIGNING_KEY:-}" ]; then
  echo "::notice::The INSPECTOR_SIGNING_KEY secret is not set, so nothing was measured or published."
  exit 0
fi

git config user.name "agoranome-inspector"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"

if git ls-remote --exit-code --heads origin "$BRANCH" >/dev/null; then
  git fetch --depth=1 origin "+refs/heads/$BRANCH:refs/remotes/origin/$BRANCH"
  git worktree add -B "$BRANCH" "$SITE" "origin/$BRANCH"
else
  echo "No $BRANCH branch yet: starting the site and its book."
  git worktree add --orphan -b "$BRANCH" "$SITE"
fi

# Each market in turn, into the same book. A market joins this list once its trial runs have been checked.
# A sheet the check before signing holds is not published, and a market whose run fails (its catalog unreadable,
# say) publishes nothing: the other markets still run and are published, then the job fails so that GitHub tells
# the repository's owner. After looking at a held sheet, start the workflow by hand with "publish anyway".
# The Lab's Cloud Scheduler starts this run on Mondays at 06:17 UTC (S12); GitHub's own schedule stays as a back-up and
# has come 9.5 to 13 hours late. A market whose sheet was signed in the last 72 hours is not run again, unless the run
# was started by hand with "run again" (RUN_AGAIN). When no market is left, nothing after this runs either.
todo=""
for market in ${RUN_MARKETS:-x402 mpp}; do
  if [ -z "${RUN_AGAIN:-}" ] && "$INSPECTOR" published "$SITE" --market "$market" --within-hours 72 >/dev/null; then
    echo "The $market sheet was signed in the last 72 hours; it is not run again."
  else
    todo="$todo $market"
  fi
done
if [ -z "$todo" ]; then
  echo "Every market's sheet was signed in the last 72 hours: nothing to run."
  echo "ran=no" >> "${GITHUB_OUTPUT:-/dev/null}"
  exit 0
fi
echo "ran=yes" >> "${GITHUB_OUTPUT:-/dev/null}"

held=""
failed=""
for market in $todo; do
  set +e
  "$INSPECTOR" run "$SITE" --market "$market" --private "$PRIVATE" ${PUBLISH_ANYWAY:+--publish-anyway} ${RUN_ARGS:-}
  code=$?
  set -e
  if [ "$code" -eq 3 ]; then
    held="$held $market"
  elif [ "$code" -ne 0 ]; then
    failed="$failed $market"
    echo "::error::The $market run failed (exit $code) and published nothing; the other markets go on."
  fi
done

if [ -f "$SITE/book.jsonl" ]; then
  # Delivery signs from the chain: payers and repeat payers of each x402 seller (signs.py), once the BASE_RPC secret
  # names a Base RPC that answers eth_getLogs. Counts only in this log.
  # A second RPC (the BASE_RPC_2 secret), when set, is tried whenever the first gives no answer: on 30 Nov 2026 one
  # 502 from the only RPC lost the week's signs.
  if [ -n "${BASE_RPC:-}" ]; then
    if ! "$INSPECTOR" signs "$SITE" --rpc "$BASE_RPC" ${BASE_RPC_2:+--rpc "$BASE_RPC_2"} --private "$PRIVATE" ${SIGNS_ARGS:-}; then
      echo "::warning::The delivery signs were not read from the chain this week; see the log above."
    fi
  fi
  # The market count that reopens the wider build: hosts with 25 or more repeat payers in the newest signs, against
  # a bar of 50 (trigger.py, rule reopen-1). One entry per signs file; nothing when there is no new one.
  "$INSPECTOR" trigger "$SITE"
  # The shelf report card, graded again from the newest sheets (a new book entry only when something changed).
  "$INSPECTOR" shelf "$SITE"
  # The lab's receipt roots and the 15% pledge's figures, read from its public ledger. A ledger that can't be read,
  # or whose figures don't add up, is left out this week with a warning: the sheets still publish.
  if ! "$INSPECTOR" anchor-lab "$SITE" ${LAB_LEDGER:+--ledger "$LAB_LEDGER"}; then
    echo "::warning::The lab's pledge ledger was not put in the book this week; see the log above."
  fi
  # Close each finished month in the accounts, as a back-stop to the month-close workflow: what each source earned
  # and what the pledge owes (accounts.py). A month closes once; a late statement is closed again by hand.
  "$INSPECTOR" close "$SITE"
  # Buyers' reports, each tied to a payment on Base, from the lab's public listing (counts only in this log).
  if ! "$INSPECTOR" reports "$SITE" ${LAB_REPORTS:+--source "$LAB_REPORTS"}; then
    echo "::warning::The lab's buyers' reports were not put in the book this week; see the log above."
  fi
  # Sellers' disputes, each signed by the row's pay-to address, from the lab's public listing (counts only).
  if ! "$INSPECTOR" disputes "$SITE" ${LAB_DISPUTES:+--source "$LAB_DISPUTES"}; then
    echo "::warning::The lab's disputes were not put in the book this week; see the log above."
  fi
  # Best-buy sheets from what the book now holds (a new entry only when a row changed).
  "$INSPECTOR" best-buy "$SITE"
  # The plan's gates from the lab, the money gate completed from the accounts (a new entry only on a change).
  if ! "$INSPECTOR" gates "$SITE" ${LAB_GATES:+--source "$LAB_GATES"}; then
    echo "::warning::The lab's gates were not put in the book this week; see the log above."
  fi
  touch "$SITE/.nojekyll"
  # Sheet files older than twelve weeks move to release assets named for their month (archive.py), to keep the site
  # under GitHub Pages' size limit. Each asset is read back and matched to the book before its file leaves the site;
  # archive.json says where it went. Only with a GitHub token (GH_TOKEN); a failure leaves every file where it was.
  if [ -n "${GH_TOKEN:-}" ] && [ -n "${GITHUB_REPOSITORY:-}" ]; then
    ARCHIVE="$PRIVATE/archive"
    if "$INSPECTOR" archive-plan "$SITE" --out "$ARCHIVE"; then
      uploaded=yes
      for dir in "$ARCHIVE"/archive-*; do
        [ -d "$dir" ] || continue
        tag="$(basename "$dir")"
        gh release view "$tag" >/dev/null 2>&1 || gh release create "$tag" --title "Older sheet files, ${tag#archive-}" \
          --notes "Files of the open sheet moved off the site after twelve weeks. The book names each file's SHA-256." \
          || uploaded=""
        gh release upload "$tag" "$dir"/* --clobber || uploaded=""
      done
      if [ -n "$uploaded" ]; then
        "$INSPECTOR" archive-apply "$SITE" --plan "$ARCHIVE/plan.json" \
          --url-base "https://github.com/$GITHUB_REPOSITORY/releases/download" \
          || echo "::warning::Some older sheet files were not moved; they stay on the site. See the log above."
      else
        echo "::warning::Older sheet files were not uploaded this week; they stay on the site."
      fi
    fi
  fi
  # A pinned first key, once Shariar has published it as the repository variable INSPECTOR_FIRST_KID.
  "$INSPECTOR" verify "$SITE" --all ${INSPECTOR_FIRST_KID:+"--key=$INSPECTOR_FIRST_KID"}
  (
    cd "$SITE"
    git add -A
    if git diff --cached --quiet; then
      echo "Nothing new to publish."
    else
      git commit -q -m "Sheet $(date -u +%Y-%m-%d)"
      git push origin "$BRANCH"
      echo "Published: $(tr -d '\n ' < head.json)"
    fi
  )
fi

if [ -n "$held" ]; then
  echo "::error::Held by the check before signing, not published:$held. See the log above for why."
fi
if [ -n "$held$failed" ]; then
  exit 1
fi
