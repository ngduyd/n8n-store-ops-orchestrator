# n8n Store Ops Orchestrator

One parent n8n workflow receives a typed event at `POST /webhook/store-ops` and dispatches it to one of four sub-workflows — lead/order routing, inbox triage, feed monitoring, and report + approvals — through Execute Sub-workflow nodes. The parent normalizes every input into a shared envelope, attaches a snapshot of its stored stats and approvals for report/approval events, aggregates the sub-workflow's `stats_delta` and `decision` back into its static data, and returns one JSON response with a gate-level `trace`. It models the daily operations of a fictional online store, Northstar Gear: demo mode, rule-based, deterministic, no credentials, no outbound email.

## Demo

![Demo](docs/demo.gif)

The GIF is a recording of the n8n UI running this sequence; it is produced by `scripts/record-demo.mjs`.

## Events

Post one of the sample events to the webhook:

```bash
curl -sS -X POST http://localhost:5678/webhook/store-ops \
  -H 'Content-Type: application/json' \
  --data-binary @sample-events/01-lead-hot.json
```

| # | File | Event | Expected |
|---|---|---|---|
| 1 | `01-lead-hot.json` | lead Alex, budget 800 | `accepted`, route hot, action notify_sales |
| 2 | `02-lead-warm.json` | lead Taylor, no budget, no hot keywords | `draft_queued`, route warm, approval queued |
| 3 | `03-lead-duplicate.json` | lead Alex again | `duplicate`, action update_last_seen_only |
| 4 | `04-message-support.json` | support message, blocked login | `draft_queued`, intent support urgency high, approval queued |
| 5 | `05-message-spam.json` | backlinks spam | `logged`, intent spam |
| 6 | `06-order-normal.json` | order total 120 | `accepted`, action auto_fulfill |
| 7 | `07-order-high-value.json` | order total 780 | `flagged`, action notify_ops |
| 8 | `08-feed-run-1.json` | feed: 2 new items | `new_items`, new_count 2 |
| 9 | `09-feed-run-2.json` | feed: 1 new + 2 seen | `new_items`, new_count 1 |
| 10 | `10-feed-run-2-again.json` | same feed again | `no_changes`, new_count 0 |
| 11 | `11-approval-approve.json` | approval of the warm-lead draft | `approved_simulated`, `sent:false` |
| 12 | `12-approval-reject.json` | approval of the support draft, reject | `rejected` |
| 13 | `13-report.json` | report request | `report_ready` with totals matching events 1–12 |
| 14 | `14-invalid-type.json` | `type: "newsletter"` | HTTP 422 `status: invalid` |

Events 11 and 12 carry `"$APPROVAL_2"` and `"$APPROVAL_4"` placeholders; `scripts/demo.sh` substitutes the `approval_id` values returned by events 2 and 4 at runtime.

Event payload shapes (the `payload` field per `type`):

| type | payload |
|---|---|
| `lead` | `{ "name", "email", "phone"?, "company"?, "source", "message", "budget"? }` |
| `message` | `{ "from", "subject", "body" }` |
| `order` | `{ "order_id", "customer": { "name", "email" }, "items": [ { "sku", "qty", "price" } ], "total", "currency" }` |
| `feed` | `{ "source", "items": [ { "id", "title", "price", "url", "updated_at" } ] }` |
| `approval` | `{ "approval_id", "decision": "approve" \| "reject" }` |
| `report` | `{}` |

`type` must be one of `lead`, `message`, `order`, `feed`, `approval`, `report`. Unknown types return HTTP 422 with `{ "ok": false, "status": "invalid", "type": "...", "errors": ["unknown_type"], "trace": [...] }` and no sub-workflow is executed. Valid events always return HTTP 200 with `ok: true`, even when the business outcome is a rejection: the failing gate carries `ok: false` and `data.errors` holds the reason.

## Quick start

Requires Docker and Python 3 (for `scripts/demo.sh`). The demo uses no credentials.

1. Start a fresh n8n instance on port 5678 (the README and scripts are verified against the pinned tag):

   ```bash
   docker run -d --name n8n-store-ops \
     -p 5678:5678 \
     -v n8n_store_ops_data:/home/node/.n8n \
     -e N8N_DIAGNOSTICS_ENABLED=false \
     -e N8N_PERSONALIZATION_ENABLED=false \
     n8nio/n8n:3.5.6
   ```

2. Open http://localhost:5678 and create the owner account on first load (for local demos, `demo@example.com` / `DemoPass1234`).

3. Import the four sub-workflows first, from `workflows/`:
   - `sub-lead-order-router.demo.json` (`sub-lead-order-router`)
   - `sub-inbox-triage.demo.json` (`sub-inbox-triage`)
   - `sub-feed-monitor.demo.json` (`sub-feed-monitor`)
   - `sub-report-approval.demo.json` (`sub-report-approval`)

   Activate each sub-workflow before activating the parent. n8n refuses to publish a parent whose Execute Sub-workflow node points to an unpublished workflow.

4. Import `workflows/store-ops-orchestrator.demo.json` (`store-ops-orchestrator`). The Execute Sub-workflow nodes cannot carry workflow ids across a JSON import, so open each one and select the matching workflow by name:
   - `Execute: Lead & Order Router` → `sub-lead-order-router`
   - `Execute: Inbox Triage` → `sub-inbox-triage`
   - `Execute: Feed Monitor` → `sub-feed-monitor`
   - `Execute: Report & Approval` → `sub-report-approval`

   Save, then activate `store-ops-orchestrator`.

5. Optionally import `workflows/error-handler.demo.json` (`Store Ops Error Handler (Demo)`) and select it as the instance error workflow in Settings.

6. Send the full sample sequence:

   ```bash
   ./scripts/demo.sh
   ```

   Pass a different webhook URL as the first argument if needed: `./scripts/demo.sh http://localhost:5678/webhook/store-ops`. The script posts `sample-events/*.json` in filename order, substitutes the approval ids into events 11 and 12, writes each response to a temp file, and prints one line per event:

   ```text
   01-lead-hot -> HTTP 200 accepted (notify_sales)
   02-lead-warm -> HTTP 200 draft_queued (auto_reply)
   ...
   13-report -> HTTP 200 report_ready (events_processed=12)
   14-invalid-type -> HTTP 422 invalid (unknown_type)
   ```

   A 422 response is printed like any other event and does not stop the sequence; the script exits 0 once all events were sent.

## Workflow diagram

![Workflow diagram](docs/workflow-diagram.png)

Regenerate the diagram with `python3 scripts/make-diagram.py` (Pillow only).

## Workflow map

Node names below match the JSON files exactly.

### `store-ops-orchestrator` — `workflows/store-ops-orchestrator.demo.json`

| Node | Type | Role |
|---|---|---|
| `Webhook` | Webhook (POST `/store-ops`, `responseMode: responseNode`) | Entry point |
| `Intake & Normalize` | Code | Validates `type`, builds the envelope (`event_id`, `type`, `source`, `received_at`, `payload`, `trace`), emits gate `intake` |
| `Route by Event Type` | Switch v3 | Rules in order: `lead`, `order` → `Execute: Lead & Order Router`; `message` → `Execute: Inbox Triage`; `feed` → `Execute: Feed Monitor`; `approval`, `report` → `Attach Store Snapshot`; fallback (`extra`) → `Respond 422 Invalid` |
| `Attach Store Snapshot` | Code | Copies parent static data `stats` and `approvals` into `snapshot` |
| `Execute: Lead & Order Router` | Execute Sub-workflow | Calls `sub-lead-order-router` |
| `Execute: Inbox Triage` | Execute Sub-workflow | Calls `sub-inbox-triage` |
| `Execute: Feed Monitor` | Execute Sub-workflow | Calls `sub-feed-monitor` |
| `Execute: Report & Approval` | Execute Sub-workflow | Calls `sub-report-approval` |
| `Aggregate & Record` | Code | Merges `stats_delta`, increments `events_processed`, stores `approval` / applies `approval_update`, appends gate `aggregate`, builds the response body |
| `Respond 200` | Respond to Webhook | Returns the body `={{ $json }}` with HTTP 200 |
| `Respond 422 Invalid` | Respond to Webhook | Returns `{ok:false, status:'invalid', type, errors, trace}` with HTTP 422 |

### `sub-lead-order-router` — `workflows/sub-lead-order-router.demo.json`

`When Executed by Another Workflow` → `Kind?` (IF on `type == 'order'`):

- Order path: `Order: Validate` → `Order: Dedup & Route` → `Return Result` (gates `order.validate`, `order.dedup`, `order.route`)
- Lead path: `Lead: Validate` → `Lead: Dedup, Score & Route` → `Return Result` (gates `lead.validate`, `lead.dedup`, `lead.score_route`)

Decisions: leads `accepted` (hot), `draft_queued` (warm, queues a `draft_reply` approval), `duplicate`, `rejected` (`invalid_email`), `logged` (spam). Orders `flagged` (total ≥ 500), `accepted`, `duplicate`, `rejected` (`missing_order_id`, `empty_items`, `invalid_total`).

### `sub-inbox-triage` — `workflows/sub-inbox-triage.demo.json`

`When Executed by Another Workflow` → `Triage: Normalize` → `Triage: Classify` → `Triage: Route` (Switch v3 on `classification.intent`) → `Result: Spam`, `Result: Lead`, `Result: Support`, `Result: Billing`, `Result: Other` → `Return Result`. Gates: `triage.normalize`, `triage.classify`, `triage.route`, `triage.result`. Classifier precedence (first match wins) is spam → billing → lead → support → other; the Switch then checks its rules in the order spam, lead, support, billing, with `fallbackOutput: 'extra'` feeding `Result: Other`. Lead, support and billing queue a `draft_reply` approval (`draft_queued`), spam and other are `logged` with `log_only`.

### `sub-feed-monitor` — `workflows/sub-feed-monitor.demo.json`

`When Executed by Another Workflow` → `Feed: Normalize` → `Feed: Dedup` → `Has New Items?` (IF `new_count > 0`) → `Result: New Items` or `Result: No Changes` → `Return Result`. Gates: `feed.normalize`, `feed.dedup`, `feed.result`. Decisions: `new_items` (with `data.new_count`, `data.new_items`, `data.summary`), `no_changes` (`data.new_count: 0`).

### `sub-report-approval` — `workflows/sub-report-approval.demo.json`

`When Executed by Another Workflow` → `Kind?` (IF on `type == 'approval'`):

- Approval path: `Approval: Decide` → `Return Result` (gate `approval.decide`). Decisions: `approved_simulated` (`data.sent: false`, `data.note: 'demo mode: no email is sent'`), `rejected`, `already_decided`, `not_found` (`unknown_approval`), `invalid_decision`.
- Report path: `Report: Build` → `Return Result` (gate `report.build`). Decision `report_ready` with `data.report` and `data.summary_text`.

### `Store Ops Error Handler (Demo)` — `workflows/error-handler.demo.json`

`Error Trigger` → `Format Error` (Code), the same shape as the old demo repos.

## Response shape

Successful events (HTTP 200):

```json
{
  "ok": true,
  "event_id": "evt_…",
  "type": "lead",
  "decision": "draft_queued",
  "data": { "action": "auto_reply", "route": "warm" },
  "approval_id": "ap_…",
  "approval": { "approval_id": "ap_…", "kind": "draft_reply", "to": "…", "subject": "…", "body": "…", "status": "pending", "event_id": "evt_…" },
  "report": null,
  "trace": [ { "gate": "intake", "ok": true, "note": "…" }, "… sub gates …", { "gate": "aggregate", "ok": true, "note": "stats updated" } ]
}
```

- `approval` is the queued approval object when the sub-workflow queued a customer-facing draft, otherwise `null`. `approval_id` is the matching id or `null`.
- `report` is populated only for `decision: "report_ready"` (type `report`); `data.report` holds the same object.
- `trace` is the full trace: envelope gates, sub-workflow gates, then the parent's `aggregate` gate. A failing gate carries `ok: false` and the gates after it are not emitted.

## State model and limits

State lives in n8n workflow static data (`$getWorkflowStaticData('global')`):

- Parent `stats`: integer counters `events_processed, leads_seen, leads_hot, leads_warm, leads_spam, leads_duplicate, leads_invalid, orders_seen, orders_accepted, orders_high_value, orders_duplicate, orders_invalid, messages_seen, messages_lead, messages_support, messages_billing, messages_spam, messages_other, feed_runs, feed_items_new, approvals_queued, approvals_approved, approvals_rejected` (missing key = 0).
- Parent `approvals`: map `approval_id → {approval_id, kind, to, subject, body, status, event_id}`.
- Sub-workflow static data: `seenLeads` (email → timestamp), `seenOrders` (`order_id`), `seenFeed` (feed item keys) in their own workflows.

Limits:

- Static data persists while the instance lives, so it resets when the container or its `/home/node/.n8n` volume is recreated. Re-running `scripts/demo.sh` on the same instance returns `duplicate` / `no_changes` for repeated items, which is expected.
- Concurrent executions can race (last write wins on static data); the demo runs events sequentially and does not lock state.
- The approval queue is a demo simulator: approving sets `data.sent: false` and never sends email.

## Production swap points

- `Webhook` → provider triggers: Gmail/Outlook trigger for inbox messages, Shopify webhook for orders, a scheduled HTTP fetch for feeds.
- Approval `approved_simulated` / `rejected` branch in `Approval: Decide` → real send node (Gmail/Slack) plus Slack approval buttons replacing the `approval` webhook event.
- Parent static data counters and approval map → Google Sheets, Airtable, Postgres/Redis.
- `sub-feed-monitor` dedup map → datastore keyed by item id, or a proper diff source.
- `Store Ops Error Handler (Demo)` → `Format Error` → Slack/email alert node.

## Optional LLM note

The demo path is rule-based and deterministic on purpose (no API key, no credentials). In production, `Triage: Classify` in `sub-inbox-triage` and `Lead: Dedup, Score & Route` in `sub-lead-order-router` are the natural swap points for an LLM classification/scoring node; keep the same `classification {intent, urgency, spam, suggested_reply}` / route shape so the downstream Switch and result nodes stay unchanged. The demo itself never calls an LLM.

## Repo layout

```text
README.md
workflows/
  store-ops-orchestrator.demo.json      parent orchestrator
  sub-lead-order-router.demo.json
  sub-inbox-triage.demo.json
  sub-feed-monitor.demo.json
  sub-report-approval.demo.json
  error-handler.demo.json
sample-events/                          01-… through 14-… JSON files
scripts/
  demo.sh                               send the sequence, print one line per event
  make-diagram.py                       regenerate docs/workflow-diagram.png (Pillow)
  verify.sh                             fresh container + imports + linkage + assertions
  verify.py                             assertion harness used by verify.sh
  record-demo.mjs                       Playwright recorder (optional tooling)
docs/
  workflow-diagram.png
  demo.gif
```

## Verification harness

`scripts/verify.sh` starts a fresh `n8nio/n8n:3.5.6` container (override with `N8N_IMAGE=…` or `--image`), sets up the owner through the REST API, imports the workflows in the right order, links the four Execute nodes by id, activates everything, and asserts every `decision`, status code, trace failure point, report total, and the repeat pass. It exits 0 only when all assertions pass.

```bash
./scripts/verify.sh                    # all scenarios
./scripts/verify.sh --scenario parent  # parent end-to-end only
./scripts/verify.sh --scenario subs    # sub-workflows via per-sub drivers
./scripts/verify.sh --check-samples    # sample JSON sanity (no container)
./scripts/verify.sh --self-test        # container boot + REST login
```

The harness needs Docker and Python 3 (stdlib only) and binds port 5678. It creates a container named `n8n-verify`, so stop any demo instance on the same port first.
