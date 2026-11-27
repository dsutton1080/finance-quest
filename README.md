# Finance Quest

Self-hosted Rocket Money-style personal finance dashboard backed by Plaid's
free Trial plan. LAN-only: web UI on **:8440**, FastAPI on **:8441** (host
network), SQLite at `data/finance.db`.

Features: transaction feed + balances, deterministic recurring/subscription
detection with price-increase flags, monthly category budgets with override
support, net-worth tracking from nightly balance snapshots, **Money flow** Sankey with
period totals, category drill-down and a Dashboard preview, and an **Ask** page
to chat with the local Qwen finance agent. Mobile bottom navigation, goals, monthly recaps, opt-in phone (Web Push) and ntfy notifications and home-screen icons are included.

## Household (User 1 + User 2)

- Every institution and account has an **owner** (`people` table). Tabs at
  the top switch between **User 1 | User 2 | Together | Business**; every page follows the
  tab, and Together shows owner tags and a per-person net-worth card. The tab
  order is the same on both phones.
- No logins (trusted tailnet). Each device remembers whose it is and opens on
  that tab — first-visit picker, or a setup link `http://<host>:8440/?me=2`.
  Change it in Settings → People.
- "+ Add institution" asks whose it is. Owners can be changed per institution
  or per account (e.g. a joint account) in Settings; re-syncs never move them.
- Budgets are per person; Together adds them up per category. Category rules
  are shared. Tap a budget to see that month's transactions behind it (counted,
  pending, and in-category-but-not-counted) and recategorize in place.
- Events (More → Events) group a trip, wedding or move. They are household-wide
  and span both books; a transaction belongs to at most one event. The total is
  settled charges minus tagged paybacks (e.g. a friend's Venmo); pending is shown
  separately. Event spending still counts toward monthly budgets. "Add
  transactions" lists everything in the event's dates (optionally 30 days before)
  with Travel pre-checked; single transactions can be tagged from their detail sheet.
- Schema changes are versioned with `PRAGMA user_version` (`db.MIGRATIONS`),
  applied atomically on API startup. v5 adds events and `transactions.event_id`. v4 adds goals, linked accounts, contribution logs, alert preferences and persistent delivery/event deduplication. v1 assigned all pre-existing data to User 1. v3 adds
  business designation, transaction overrides, merchant rules and app settings.
  When a pending transaction posts, its books override, category override and
  event carry over to the posted row.

## Shared business

- One business, shared by both people. Rename its tab in Settings → Shared
  business. Settings has a business switch for every account. Migration 3 seeds
  only `ACME BUS CHECKING` …1111 and `ACME BUS TOTAL SAV` …2222 by exact
  name + mask when present; `CREDIT CARD` …4242 stays personal.
- On Transactions, tap **Personal/Business** to designate a transaction or
  **Apply to merchant** for an always-business/always-personal rule. Precedence:
  transaction override → merchant rule → account default. **Use default** clears
  the transaction override; **Clear merchant rule** removes a merchant rule.
  Re-syncs retain account settings and overrides, including a pending transaction
  becoming settled.
- Personal tabs exclude business accounts and business-flagged transactions
  throughout balances, transactions, recurring, budgets/spending and net worth.
  An explicitly personal transaction on a business account is excluded from
  personal views as well, because personal views exclude the whole account.
- Business shows designated account balances and net worth, effective business
  transactions (including expenses on personal cards), owner tags, month/YTD
  income, expenses and profit, expense categories, and owner movements. Recurring
  uses the latest settled matching merchant charge's override, then merchant
  rule/account default. Refunds, credits, zero amounts and pending charges do
  not replace that designation; matched owner movements remain explicitly
  identified and excluded from recurring bill totals. Business Budgets shows category spending without limits.
- Matched business→personal transfers are owner draws; personal→business are
  contributions. Only their business leg appears in Business. They never count
  as business income/expense or personal income/spending. P&L and the read-only
  agents share `finance_mcp/data.py` classification. Matching uses the full settled
  history before filtering dates, so P&L, CSV and agent totals use the same
  associations in every date range. Miscategorized linked-card payment credits
  need a card-payment debit plus a payment description or matching destination
  card, with equal/opposite amounts within seven days.
- Business Dashboard → Tax report takes an inclusive date range and exports
  settled expense rows with date, merchant, signed amount (refunds negative),
  category, account and owner/whose card. Totals net refunds and exclude matched
  transfers/equity movements. Unclassified inflows and external transfers are
  shown separately for review; this report does not determine deductibility.

## API

Read endpoints default to `books=personal`; `books=business` selects the shared
business and ignores `person`. Omit `person` for Together; use a people.id for
one person's personal books. `/accounts?include_all=true` is the Settings inventory.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/accounts`, `/transactions`, `/recurring`, `/categories`, `/budgets`, `/networth` | Reads filtered by books and person; Business budgets return spending categories |
| PATCH | `/accounts/{id}/business` | `{is_business: true/false}` account default |
| PATCH | `/transactions/{id}/business` | `{is_business: true/false/null, apply_to_merchant: false}`; null clears override; merchant mode sets/removes rule and clears this row's override |
| GET | `/settings` | Shared settings including `business_label` |
| PUT | `/settings/business` | `{business_label: "Business"}` (1–24 characters) |
| GET | `/flow?start=YYYY-MM-DD&end=YYYY-MM-DD` | Inclusive, settled money flow: nodes, links, totals, full category breakdown and freshness/coverage; same `person`/`books` scoping |
| GET | `/business/profit-and-loss?start=YYYY-MM-DD&end=YYYY-MM-DD` | Business P&L, expense categories, draws/contributions, review amounts and freshness |
| GET | `/business/tax-report.csv?start=YYYY-MM-DD&end=YYYY-MM-DD` | Expense CSV with refunds, owner/card attribution and spreadsheet formula escaping |
| GET | `/goals`, `/recap?month=YYYY-MM` | Scoped goals and last-complete-month recap (same `person`/`books` as Flow) |
| POST / PUT / DELETE | `/goals`, `/goals/{id}` | Create / update / delete a goal; target, owner, source and linked account IDs |
| POST / DELETE | `/goals/{id}/contributions`, `/goals/{id}/contributions/{entry}` | Add a dated manual contribution / remove an entry |
| GET | `/events`, `/events/{id}` | Household events with spent/reimbursed/net/pending; detail adds category and person breakdowns |
| POST / PUT / DELETE | `/events`, `/events/{id}` | `{name, emoji, start_date, end_date, target_amount?}`; delete untags its transactions |
| POST | `/events/{id}/transactions` | `{add: [ids], remove: [ids]}`; adding moves a transaction from any other event |
| PATCH | `/transactions/{id}/event` | `{event_id: id or null}` |
| GET | `/transactions?event_id=N` | An event's transactions across both books |
| GET / PUT | `/alerts/settings`, `/alerts/settings/{person_id}` | Per-person topic and alert-type toggles |
| POST | `/alerts/topic`, `/alerts/test/{person_id}`, `/alerts/run` | Generate random topic, send saved-topic test, evaluate notifications |
| POST | `/chat` | Optional `books` carries the viewed books into the shared agent prompt |
| GET | `/people`, `/items`, `/health` | Household, connection and health metadata |
| POST | `/sync`, `/refresh/balances`, `/snapshot` | Existing Plaid refresh operations |


## Ask (web chat)

Same agent as `opencode --agent finance`: prompt `mcp/agent-prompt.md`, facts
`mcp/notes.md` (filed under each person), read-only tools in
`mcp/finance_mcp/tools.py` (imported in-process by `api/src/chat.py`; the MCP
server wraps the same functions). Every tool takes an optional `person`, so
"show all of User 2's…" filters and "we/us" covers both. The chat knows who is
asking from the device's profile. Conversations are stored in `finance.db`.
Model: llama-swap at `localhost:9080` (`LLM_BASE_URL` / `LLM_MODEL` in
`docker-compose.yml`); one model slot, so simultaneous questions queue.

## Setup

1. Sign up for a Plaid Trial plan ("Personal use") at https://dashboard.plaid.com
   and copy the client ID + sandbox/production secrets into `.env`.
2. `docker compose up -d --build`
3. Open `http://<lan-ip>:8440` → Settings → Add institution.

### Plaid Trial plan rules (important)

- 10 production Items max, **permanent** — removing an Item does NOT free the
  slot. All experimentation happens with `PLAID_ENV=sandbox`.
- The API refuses to mint new-item Link tokens in production unless
  `ALLOW_PRODUCTION_LINK=1`. Set it only while connecting a real institution,
  then set it back to 0 and `docker compose restart api`.
- Reconnect (update mode) never consumes a slot and is always allowed.

### Sandbox test drive

Set `PLAID_ENV=sandbox`, then Settings → Add institution → any bank →
credentials `user_good` / `pass_good`.

## Cron (install after production link is verified)

```
10 6,11,16,21 * * * curl -fsS -X POST http://localhost:8441/sync >> /home/user/logs/finance-quest/sync.log 2>&1; curl -fsS -X POST http://localhost:8441/alerts/purchases/run >> /home/user/logs/finance-quest/purchases.log 2>&1; curl -fsS -X POST http://localhost:8441/alerts/run >> /home/user/logs/finance-quest/alerts.log 2>&1
10 0-5,7-10,12-15,17-20,22,23 * * * curl -fsS -X POST http://localhost:8441/sync >> /home/user/logs/finance-quest/sync.log 2>&1; curl -fsS -X POST http://localhost:8441/alerts/purchases/run >> /home/user/logs/finance-quest/purchases.log 2>&1
20 1 * * * curl -fsS -X POST http://localhost:8441/snapshot >> /home/user/logs/finance-quest/snapshot.log 2>&1
30 4 * * 0 find /home/user/logs/finance-quest/ -name "*.log" -mtime +30 -delete
40 1 * * * /home/user/scripts/finance-quest-backup.sh >> /home/user/logs/finance-quest/backup.log 2>&1
```

Sync runs hourly so purchase-sharing alerts go out soon after Plaid has the
data; the daily digest still runs at the original four times. Plaid bills
Transactions per Item per month, not per `/transactions/sync` call, and the
production limit is 50 calls per minute per Item, so hourly syncing costs nothing
extra. Plaid itself checks each bank only 1–4 times a day. Never add
`/transactions/refresh` (billed per call). Replace any older sync entries with the two lines above; do not install a second sync job. The semicolon runs alerts after sync finishes even if sync fails. No crontab is changed by the application.

The backup job keeps 14 nightly copies of `finance.db` in
`~/backups/finance-quest-nightly/` (dir 700 — the DB holds Plaid tokens).

No webhooks (LAN-only box): polling 4×/day replaces SYNC_UPDATES_AVAILABLE.
`ITEM_LOGIN_REQUIRED` surfaces at the next sync as a banner in the UI with a
Reconnect button.

## Tests

```
# offline suite (mocks Plaid and the model with respx). Mount the
# whole repo: the chat tests import ../mcp.
docker run --rm -v "$PWD":/fq -w /fq/api python:3.12-slim \
  bash -c "pip install -q -e '.[dev]'; python -m pytest -q"

# live sandbox suite (needs real sandbox keys in the environment)
docker run --rm -v "$PWD/api":/app -w /app \
  -e PLAID_CLIENT_ID -e PLAID_SECRET -e PLAID_ENV=sandbox python:3.12-slim \
  bash -c "pip install -q -e '.[dev]'; python -m pytest -q -m live"
```

## Security notes

- Plaid access tokens are stored **plaintext** in `data/finance.db`
  (dir 700 / `.env` 600). At-rest encryption was deliberately skipped: the key
  would live on the same disk. Tokens are read-only (cannot move money) and
  revocable from the Plaid dashboard.
- `offsite-backup.sh` does not cover `~/code`, so the DB (and tokens) never
  leave this box. The nightly local backup (above) covers owners, budgets,
  category rules, recurring statuses and chat history; transactions re-sync
  from Plaid on a fresh start.
- Keep :8441 LAN-only (UFW); the API has no authentication of its own.
- Browser writes are accepted only from the same hostname (the web app on its
  other port) or comma-separated origins in `ALLOWED_ORIGINS`. Requests without
  an `Origin` header, including the scheduled localhost `curl` jobs, are allowed.

## Recurring and net-worth history

Recurring uses a monthly-equivalent estimate of the latest charge across weekly,
biweekly, twice-monthly, monthly, quarterly, half-yearly and yearly frequencies.
Unknown frequencies/amounts are counted separately; ignored, inactive, overdue
and owner movements are excluded from the estimate. Overdue status is judged
against the account’s last successful sync, with the same policy as the agent.
Totals sum unrounded frequency conversions before rounding. Plaid/local copies
require matching charge amounts, account, cadence and identity; stale copies
also require matching descriptors, overlapping history and billing phase.
Distinct amounts, descriptors and billing phases are retained.
Confirm/Ignore/Restore operate on the retained authoritative stream.

Price-rise indicators require a settled charge and at least two stable prior
charges (within cents/1%) before a rise over 2%. Transfers, interest, unknown
cadences and usage-based utilities cannot substantiate a price claim. Reads
recompute old stored flags without requiring a bank sync or database migration;
the API and agent use the same checks. Conservative checks may omit a genuine
increase when history is incomplete or variable.

Net Worth's 30/90/365-day controls set calendar windows. The API additionally
returns scoped `history_start`, `as_of` and `window_start`; missing dates are not
backfilled. Longer windows are marked “Same history” while no older data exists.
No saved snapshots means current balances only until the nightly job records
history. Chart ticks use compact currency; account groups show current balances.


## Money flow

Flow (`/flow`) follows User 1 / User 2 / Together / Business. Choose this month,
last month, last three calendar months including this month, year to date,
last twelve calendar months including this month, or inclusive custom dates.
Before day 7 the default is the last complete calendar month; otherwise this month.
Partial synced history is marked. The chart scrolls inside its card on phones;
the full ranked category list works without the chart. Tap a category to open
Transactions with the effective category, settled flow, dates and scope applied.
Small sources/categories collapse into Other on the chart; the list stays complete.

API and agent `money_flow` use `finance_mcp.data.money_flow`, the same full-history
classification as cashflow and spending_by_category. Internal transfers are excluded.
Investments are included in saved, never subtracted twice. Unclassified deposits are
reported separately and excluded from income/chart. Net negative categories enter
as refund sources; deficit funding balances the diagram without changing income.
Business shows owner contributions/draws separately. Operating profit is income
minus expenses; retained cash is cashflow net minus draws plus contributions, so
capital is never counted as profit. `/transactions` supports comma-separated
`categories` and `flows` filters for precise grouped-node drill-down.

Money flow defines saved as income minus spending (including unlinked card payments)
minus transfers out, matching cashflow net. Investments are included in this saved
figure. The diagram shows investing separately; cash retained = saved minus owner
draws plus owner contributions minus investing. Negative cash retained is a funding
gap (from savings / financing), not evidence of a specific withdrawal or loan.
The centre is total funding, including refund and deficit sources, rather than income.
Business retained cash includes capital contributions and is not operating profit.


## Notifications

Settings → Notifications has a section per person.

**Phone notifications (preferred).** These are Web Push notifications sent by the
API itself, so tapping one opens the home-screen app instead of a browser tab.
On each phone:

1. Open `https://host.example.ts.net:8444` in Safari (Tailscale on).
2. Tap Share → Add to Home Screen, then open Finance from the Home Screen.
3. Go to Settings → Notifications → *On this phone* → **Turn on**, allow
   notifications, then **Save & send test**.

This needs iOS 16.4 or later and has to be done inside the home-screen app. A
phone belongs to one person; turning it on for the other person moves it. The
app re-registers the phone each time it opens, so a database restore doesn't
silently stop delivery. VAPID keys are generated on first use and stored in the
`app_secrets` table; `GET /alerts/push/key` returns the public key,
`POST /alerts/push/{person}` registers a subscription and
`DELETE /alerts/push/{person}` (`{endpoint}`) removes it.

The https address is tailnet-only, from `tailscale serve`: `/` goes to the web
container (:8440) and `/api` to the API (:8441), so the page and API share one
origin. Service workers and Web Push don't work over plain http; the http
address keeps working for everything else.

**ntfy (fallback).** Each person can also generate a private topic and subscribe
in the ntfy phone app using server `http://localhost:8091` and the exact
topic shown. ntfy is used only for people with no phone turned on, so nobody gets
everything twice. If the push service says a phone's subscription has expired
(404/410), it is removed and ntfy takes over in the same send. If every phone
fails temporarily, the send counts as failed, with no ntfy duplicate. People
with neither a phone nor a topic get nothing. All six alert kinds default on.
Business alerts and Business/Together recaps go to both people. Each
recipient's toggle still applies.

The API publishes JSON to the ntfy server's base URL, with topic, title, message,
tags, priority and click URL. Optional API environment variables are `NTFY_URL`
(default above), `APP_URL` (the https address in `docker-compose.yml`; also the
ntfy click URL and the VAPID contact unless `VAPID_SUBJECT` is set) and
`FINANCE_TIMEZONE` (default `America/Chicago`, used for notification days and
new planning reports). No auth is added to the trusted-LAN app or ntfy.
Generated topics are random shared secrets; anyone with a topic can subscribe.

**Purchase sharing (accountability).** In Settings → Notifications, each person
can choose to share their own fast food and/or grocery purchases with their
partner. The partner gets a notification with merchant and amount, for example
"User 1 bought fast food · In-N-Out Burger: $18.47 on Nov 20". Several purchases
found in one sync are combined into one notification. A purchase matches when Plaid's detailed category is
`FOOD_AND_DRINK_FAST_FOOD` / `FOOD_AND_DRINK_GROCERIES`, or when its merchant or
description contains a name from that person's "also count these merchants"
list. A charge recategorized by hand away from Food & Drink doesn't count. Only
the sharer's own visible accounts are checked, and refunds are ignored. Each
purchase alerts once: a pending charge and the posted charge that replaces it
count as one. Only purchases dated on or after the day sharing was turned on (or
the partner changed) are sent, and purchases older than 7 days never are. If the
partner has no phone or ntfy topic, purchases wait (up to 7 days) until they set
one up. A failed send is retried on the next hourly run. Delivery follows the
same phone-first, ntfy-fallback rules and is separate from the daily digest
limit. Endpoints: `GET /alerts/purchase-sharing`,
`PUT /alerts/purchase-sharing/{person}`
(`{recipient_id, fast_food, groceries, extra_fast_food, extra_groceries}`) and
`POST /alerts/purchases/run` (cron, after sync).

`POST /alerts/run` makes no Plaid or model calls. It checks connection/login
status, recorded sync failures, active/non-cancelled recurring bills due in the
next three days, recent settled unusual charges, and each person's category
budgets at 80% and 100% of the current monthly limit. Unusual means strictly over
$250, or strictly over 3× the median of at least three earlier charges to that
normalized merchant within the same person/books. Refunds and internal/equity
transfers do not establish unusual spending. Recent charges use a three-day
lookback, so enabling alerts does not flood phones with historical transactions.

At most one digest publish attempt per person per household calendar day.
The first sync that finds alerts reserves that day's delivery before network
I/O. Event keys persist `(person, type, subject, period)` to prevent duplicates
across runs/days: transaction date/ID, bill due date/identity, category/threshold
and month, connection/day, or recap scope/month. Later new events wait for the
next day's digest if still relevant. Connection and sync failures can remind
daily. On the 1st, the digest also includes last month's personal, Together and
Business recap. Recaps are not automatically backfilled after the 1st.

A failed or uncertain send is recorded and not retried that day, preserving the
at-most-once attempt policy; still-relevant unsent events can appear tomorrow.
Inspect `/alerts/run` results (`failed`, `pending` reservations in the DB) and
`alerts.log` when diagnosing delivery. A crash after the server accepts a message
can leave a pending reservation: no second attempt is made that day. Digest text
is capped below ntfy's normal 4 KB limit (and trimmed to 3,000 bytes for Web Push), with an omitted-alert count and app link.
Only displayed events are marked sent; still-relevant omitted events can appear
on a later day. Monthly recaps are prioritized before other alerts and individual
long lines are bounded.
Manual test sends bypass digest limits. Unit tests always mock publishing; the
real ntfy publisher and Web Push sender refuse to run inside pytest. `FQ_STAGING=1` restricts all saved
and published topics to `fq-staging-test-*`, including generated topics.

## Goals and monthly recap

Goals have a name, owner, positive target, optional date and one progress source:
visible linked-account balances (assets minus credit/loans, floored at zero) or a
dated, removable manual contribution log. Account links must match the goal's
owner and personal/business books. Reassigned/hidden/out-of-scope accounts stop
contributing. Missing linked balances are disclosed, not silently counted as zero.
Linking an account to several goals does not reserve or divide its funds.
Individual tabs show that person's goals; Together includes both people and
shared household goals; Business is shared and separate.

Required monthly saving = remaining / whole months left rounded up (average
calendar month), minimum one month. On track compares actual progress with a
straight line from creation to target date; it is a schedule measure, not a
forecast of future bank balances. Completed goals show zero remaining; overdue
goals show the outstanding amount.

Recap defaults to the last complete calendar month and supports month switching.
Income, spending, saved, transfers, investing and savings rate use the **same
shared calculations as Flow/cashflow**, including refunds, unlinked card payments
and business equity treatment. It includes prior-month deltas, ranked categories
and merchants, unusual charges, budgets hit/missed per owner, goal progress, new
recurring charges and corroborated price rises. Selected and prior-month coverage
warnings explain comparisons based on incomplete history.

Budget comparisons use today's limits; goal definitions/owners/links use today's
settings. Manual goal progress uses contributions through month end; linked
progress uses the last saved balance at or before month end and is unknown if
any eligible linked account lacks history. New recurring means first observed
charge/history date, not detector discovery time. Historical price increases use
the same stable-baseline policy as Recurring at each selected-month charge, so a
later charge does not erase an earlier price rise. Only currently known,
non-ignored streams can appear. These are reports over available history, not
immutable monthly accounting statements.

## Net-worth coverage and mobile delivery

Current net worth includes all available balances in the selected scope. The
chart and **comparable change** use the intersection of accounts with a known
balance at **every** plotted date. Coverage changes name the owner/date/accounts
added or missing. No balances are backfilled; linking User 2's or business accounts
cannot become investment growth. Fewer than two comparable points means no
growth figure. Account types and current ownership/books determine scope.

Every route has shared loading, empty and recoverable error states. Retry remounts
the current page while preserving its person/business tab; local filters may
reset. Async read effects retain cancellation guards so stale responses/errors
cannot replace the newly selected scope. Network reads time out after 20 seconds.
Phone navigation uses Dashboard / Transactions / Flow / Ask / More, with Recurring,
Budgets, Events, Net Worth, Goals, Recap and Settings in a focus-trapped More dialog.
Desktop keeps top navigation; person tabs stay above content. Controls are at
least 44 px, muted text has AA contrast on slate surfaces and bottom navigation
honors safe-area insets. Budgets have visible labelled Edit/Remove controls.

The app has a standalone manifest and 192/512 PNG icons plus a 180 px Apple icon.
No service worker is installed: plain HTTP LAN/Tailscale remains the deployment
model, and browser install prompts may require HTTPS. Home-screen bookmarking
support depends on the phone/browser. Assets are hashed and cached immutable for
one year; HTML/manifest are revalidated. Nginx gzip compresses JS/CSS/JSON/SVG;
the API also compresses JSON responses of at least 512 bytes. `/chat` explicitly
bypasses gzip so SSE remains unbuffered. Chart and Markdown libraries load with
their lazy routes. Stock nginx has no
Brotli module, so Brotli is not required or enabled.

## Additional verification

The offline commands above include migration rollback/idempotence, notification
rules/deduplication (mock publisher), goals, recap/Flow/cashflow agreement and
coverage-adjusted net-worth regressions. Agent tests:

```
cd mcp
.venv/bin/python -m pytest -q tests
```

For isolated staging, use a consistent DB backup and a separate data directory;
set `PLAID_ENV=sandbox`, dummy credentials, `FQ_STAGING=1`, and staging-specific
DB/MCP paths. Do not copy the live `.env`, use production Plaid/model actions or
point browser requests at production ports. Build the web with a staging API
URL and use distinct ports/container names. The implementation report records
verification and cleanup; it is not a deployment instruction.


## Transaction feed

Phones show compact rows grouped by day, with sticky search/quick filters and day
headers. Day net is settled account movement for the whole filtered day, including
transfers; summary spent/in totals use Flow's settled classification, net refunds,
and exclude transfers/equity/investments and unclassified deposits. Pending rows
have provisional labels and never contribute to those totals. Tap a row for full
details, category edits (including merchant rules), and books edits. Together and
Business show owner dots; default Personal tags are omitted.

`GET /transactions` additionally returns `category_label`, `display_label`, and
`flow` on rows, plus `summary` (`count`, `spent`, `income`, `pending_count`), a `days`
map of date to signed net movement, `has_more`, and `next_cursor`. Summary/day
values cover the complete filtered set before pagination. Optional `this_month`,
`income`, `pending`, and `uncategorized` filters intersect existing filters. Month
boundaries use the household timezone. Existing `flows` drill-down is settled-only
unless `pending=true` is explicit. Phones use the returned opaque `cursor` for
continuation (date descending, ID ascending); desktop keeps offset pagination.
Classification always precedes dates/pages and follows the same full-history,
per-person and business policy as Flow. There is no schema migration.

## Compact dashboard

`GET /dashboard?person=<id>` (or `books=business`, or neither for Together)
composes the existing read-only reports in one request. Its `sections` map holds
hero, month, upcoming, budgets, recent, accounts and goals; `errors` isolates
failed cards. `sections=upcoming` retries just that card. Invalid sections return
422. There is no database migration or new Plaid/model call.

The hero uses current scoped balances; its monthly change/sparkline uses the
intersection of accounts at every point since month start, with the first
available date disclosed. Cash uses available depository balances, falling back
to current, while account group subtotals always use current. Missing balances
are disclosed. Together includes a current per-owner net-worth split.

This month reuses Flow totals. Its bar compares spending with income and marks
calendar-month elapsed time; comparison is explicitly month to date against the
whole prior month. Upcoming includes today plus six days, matching Recurring's
active-status and owner-movement exclusions. Unknown amounts are disclosed in
the week total. Merchant `display_name` is presentation-only in Transactions and
Recurring, preserving original descriptions and merchant matching identities.

Business replaces personal hero stats with cash and operating profit. Its
Dashboard link opens lazy-loaded business reports and the existing tax export.
The reports route shows the scoped Dashboard when a personal tab is selected.
Accounts stay collapsed by type, and empty goals/budgets use compact links.

## Mobile Settings and Flow

Settings opens on a compact household menu with connection health. Focused views
use shareable `?section=connections|notifications|people|business|advanced` links.
Bank connections remain the complete household inventory; the owner filter is
explicit. Expand an institution for its accounts, then open an account to save
owner or business-book changes independently. Institution ownership separately
moves all its accounts, with that behavior explained before saving. Removal and
new-production-Link confirmations remain in place. People/color editing uses a
sheet; the default device person remains a local preference.

Notifications show the selected person's preferences, or both in Together and
Business. Private topic/server setup is collapsed. Saving settings and sending a
test have distinct outcomes; a failed test after saving is disclosed. Advanced
sync/snapshot actions disclose partial bank failures even when HTTP succeeds.

Flow uses the household calendar for every preset. Phones open on a compact
summary and Breakdown, with five spending rows, Show all, signed refund categories
and separate transfers/investments/owner movements. Desktop opens on Diagram;
Breakdown remains one tap away. The complete Sankey remains available on phones
through Diagram and scrolls inside its own card. Coverage warnings remain visible;
formulas are in How these numbers work. Totals and drill-down use the unchanged
Flow API and agent classification, including unlinked card payments, investing,
refunds and business equity. Retry preserves the selected period/range/scope.

Pure presentation/calendar regressions run with `cd web && npm test` using the
existing TypeScript compiler and Node test runner; no new dependency is needed.
