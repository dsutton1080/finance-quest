# finance-quest MCP server

Read-only MCP server (stdio) over Finance Quest's SQLite DB and the email
ledger (`~/finance/ledger.jsonl`), for asking a local model (Qwen via opencode)
financial-health and buying-decision questions about User 1's and User 2's money.

The tool functions live in `finance_mcp/tools.py`; `server.py` only registers
them with MCP. The Finance Quest web chat (Ask page) imports the same module,
so both front ends always agree. Every tool takes an optional
`person` ("User 1" / "User 2"; omit for both), and results carry `person` and
per-row `owner` fields. Existing tools also take `books: "personal"|"business"`
(default `personal`). Personal results exclude business accounts, business-flagged
transactions, and owner draws/contributions. `person` applies within personal
books; business is shared and ignores `person`.

## Setup

Copy the examples and fill in your household's details (both copies are
git-ignored):

```bash
cp mcp/config.example.json mcp/config.json
cp mcp/notes.example.md mcp/notes.md
```

## Business books

Designation precedence is transaction override → normalized merchant rule →
account default. Set accounts in Settings and transactions/rules in Transactions.
The Business tab label is an app setting shared by both phones.

`business_profit_and_loss(start, end)` reports settled business income, expense
categories net of refunds, net profit, owner draws/contributions, unclassified
inflows, external transfers, and freshness. This dedicated tool defaults to
`books="business"` and rejects personal books. It is registered in `tools.TOOLS`
for both opencode and web chat. Other tools use `books="business"` explicitly.
Business `budget_status` returns spending categories without personal limits;
`investing_and_saving` excludes personal salary/payroll facts. The email ledger
cannot reliably identify business activity, so business `recent_activity` returns
no rows and directs the agent to bank transactions.

Matched transfers across personal/business accounts become owner draws
(business → personal) or contributions (personal → business). Only the business
account leg appears in business results; neither leg appears in personal results.
They never count as income or spending. Matching retains the existing ±7-day,
amount, transfer-like and peer-payment safeguards, including split card payments.
Reports match before filtering the requested dates so boundary transfers work.
Unmatched deposits remain unclassified unless the normal income classification
identifies them; external transfers remain separate review amounts. Expense
classification does not establish tax deductibility.

## Use

```
opencode --agent finance          # TUI
opencode run --agent finance "Can I afford a $900 phone?" </dev/null
```

The `finance_*` tools are disabled globally in `~/.config/opencode/opencode.json`
and enabled only for the `finance` agent (system prompt: `agent-prompt.md`), so
other opencode jobs never see bank data. Backup of the pre-change config:
`opencode.json.pre-finance-mcp`.

## Permanent context

Two places, both read every session:

- **Categories** → merchant rules in the Finance Quest web UI (recategorize a
  transaction with "apply to merchant"), stored in `category_overrides`. The
  MCP server honours them for transactions, budgets and recurring bills, so the
  UI and the model agree. Display names can be overridden with
  `category_labels` in `config.json` (e.g. GOVERNMENT_AND_NON_PROFIT → "Giving & Donations").
- **Facts** → `notes.md`, one bullet per fact under `## User 1`, `## User 2` or
  `## Shared`. Injected into the opencode `finance` agent prompt, the MCP
  server's `instructions` and the web chat. Per-person payroll facts (salary,
  401(k)) live under `people` in `config.json`; `ledger_owner` says whose
  inbox the email ledger comes from.

## Tools

| tool | source |
|---|---|
| financial_snapshot, cashflow, spending_by_category, search_transactions, recurring_bills, budget_status | Plaid data in `../data/finance.db` |
| money_flow(start, end, person?, books?) | same balanced sources/categories, saving, transfers, equity and coverage as the Flow page; read-only |
| business_profit_and_loss | shared business P&L, expense categories, equity movements and freshness |
| goals_status(person?, books?) | read-only goal progress, remaining, required monthly saving, schedule status and scoped account/contribution sources |
| event_costs(event?, person?, books?) | read-only event (trip, wedding…) totals net of tagged paybacks, by category/person, largest charges; omit event to list all |
| recent_activity | email ledger (fresh, partial, never merged into bank totals) |
| affordability_check | balances + averages; refuses current answers while balances are stale unless the user supplies balances |

## Sync

Cron (installed 2026-10-11; previous crontab in `~/logs/crontab-pre-finance-quest-2026-10-11.txt`):
`/sync` at 06:10/11:10/16:10/21:10, `/snapshot` (balances) at 01:20, logs in
`~/logs/finance-quest/`. If a bank needs re-authorizing, tools will warn per
institution — reconnect in the web UI.

## Safety

- DB opened `mode=ro` + `PRAGMA query_only`; a SQLite authorizer denies reads of
  `items.access_token`. No network listener, no write tools.
- Tool output (your balances and transactions) goes to the Qwen endpoint and
  opencode session storage (`~/.local/share/opencode`), both on this box.

## Money math (`finance_mcp/data.py`)

Settled transactions only. Card payments matched to a linked card (same amount,
±7 days) and own-account transfers are internal; payments to unlinked cards
(Apple Card) count as spending. Payroll Plaid tags as `TRANSFER_IN_DEPOSIT` is
counted as income via `income_name_patterns` in `config.json`;
`internal_transfer_patterns` marks money moved to your own unlinked accounts.
Averages use complete calendar months only. Transfer matching runs over the
full settled history before any date filtering, with stable transaction IDs
breaking ties. Miscategorized card credits require corroboration from a
card-payment debit and a payment description or matching destination card.
Cross-book payments become owner draws/contributions on both legs, and are
reported once on the business leg. Recurring designation follows the latest
settled positive charge; refunds/credits do not reset its override, while owner
movement streams remain excluded from personal books and bill totals.

## Tests

```
.venv/bin/python -m pytest -q tests
```

The venv was built with `python3 -m venv --without-pip` + `pip --python .venv/bin/python install mcp pytest`
(this box lacks python3-venv/ensurepip).

When any business designation exists, personal `recent_activity` shows only
bank-confirmed personal email rows (matching merchant, amount, date and card
when known). Unmatched or ambiguous email rows are withheld so business activity
and owner movements cannot leak into personal answers. Its result explains this
coverage limit; use bank tools for authoritative totals.


`money_flow` uses inclusive ISO dates and the same scoped classification as
`cashflow` / `spending_by_category`. Its `totals.saved` equals cashflow `net`;
investments are included, and unclassified inflows are disclosed separately.
Negative category totals are refund sources. Business `net_profit` excludes equity;
`retained` subtracts owner draws and adds contributions. Small sources/categories
collapse only in the chart nodes; `breakdown` retains every effective category.

Money flow defines saved as income minus spending (including unlinked card payments)
minus transfers out, matching cashflow net. Investments are included in this saved
figure. The diagram shows investing separately; cash retained = saved minus owner
draws plus owner contributions minus investing. Negative cash retained is a funding
gap (from savings / financing), not evidence of a specific withdrawal or loan.
The centre is total funding, including refund and deficit sources, rather than income.
Business retained cash includes capital contributions and is not operating profit.

`goals_status` shares arithmetic with the Goals page. Together includes personal and shared household goals; Business is separate and shared. It never writes contributions or reserves balances. Missing historical balances are disclosed by monthly recaps; current linked progress uses current balances.
