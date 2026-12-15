# Store Ops Orchestrator — design

Date: 2026-12-15
Status: draft for review
Repo: `ngduyd/n8n-store-ops-orchestrator`
Related: `ngduyd/n8n-lead-capture-router`, `ngduyd/n8n-ai-inbox-triage`, `ngduyd/n8n-data-monitor-report`

## Intent

Show that we can design, wire and operate a **multi-workflow n8n system**, not only single
workflows. The system is built around a fictional small online store, **Northstar Gear**
(coffee gear + digital brew guides), whose day-to-day operations are handled by one
orchestrator workflow dispatching four sub-workflows.

The store receives four kinds of events:

- a lead from the website form
- a customer message from the shared inbox (support, billing, spam, lead)
- an order from the store webhook
- a supplier/product feed with new or unchanged items

Manual handling today is slow and loses edges: duplicate follow-ups, high-value orders
flagged late, no daily summary, no audit trail. The system triages each event, decides
an action, queues anything customer-facing for human approval (draft-only, never
auto-send), and produces a daily report from accumulated counters.

Secondary intent (same project, separate repos): fix the three existing demo repos so
their workflow JSON runs correctly on current n8n and their README claims match the
files, and replace their terminal-style GIFs with real n8n UI recordings.

## Goals

- G1. `POST /webhook/store-ops` accepts a typed event (`lead | message | order | feed | approval | report`) and routes it to the right sub-workflow via Execute Sub-workflow.
- G2. Four sub-workflows, each a separate importable JSON, each callable by the parent and returning one result item.
- G3. Every event returns a JSON response with a gate-level `trace`, a `decision`, and the data that produced it.
- G4. Stateful behaviour that holds across calls in one n8n instance: lead/order/feed dedup, approval queue, accumulated stats for the report.
- G5. Demo runs with no credentials, no external accounts, no real email addresses (`@example.com` only).
- G6. One GIF per repo recorded from the real n8n UI (Playwright + Chromium), readable at a glance, with captions.
- G7. README and workflow diagram match the JSON files node-for-node.
- G8. The three old repos pass a live demo run with no failing branch, and their README drift is gone.

## Non-goals

- No real Gmail, Shopify, Slack, Google Sheets or LLM credentials in repo, demo or CI.
- No outbound email, ever, in demo mode. Approval "sends" are simulated and labelled.
- No database. Demo state lives in n8n workflow static data (`$getWorkflowStaticData`).
- No Upwork profile edits, no proposal submission.
- No production deployment, no Kubernetes, no multi-tenant setup.

## Anti-goals

- A demo that shows a response the workflow did not actually produce.
- A README claim with no corresponding node.
- A GIF that is unreadable (small text, mid-word wrap, case changing faster than it can be read).

## Constraints

- n8n from Docker image `n8nio/n8n:latest`, local port 5678.
- Public repo, no personal data, no secrets.
- The demo path is rule-based and deterministic; no LLM API key required.
- All content in English (code, docs, demo captions).
- Playwright and Chromium are already available locally (`/home/ngduyd/Downloads/a2t/node_modules/playwright`, `~/.cache/ms-playwright/chromium-1255`).
- Freeze the n8n image tag used for build and verification (e.g. `n8nio/n8n:1.x.y`) and record it in README and scripts; `latest` is only mentioned as untested.
- Instance automation (owner setup, login, import, link Execute nodes, activate) goes through the n8n REST API with a cookie session, the same way the existing demo scripts did.
- Old-repo `prod` JSONs (Google Sheets / Slack / Gmail nodes) are verified by importing them through the REST API and checking structure; only demo-mode JSONs get live runs, because prod needs credentials. Existing sheet/tab names (`Leads`, `Errors`, `Log`), channels (`#sales-leads`, `#ops-alerts`) and env var names stay as they are, except `last_seen` added to `Leads`.

## Approaches considered

- **A. Parent orchestrator + sub-workflows via Execute Sub-workflow nodes** — each sub is its own JSON file, the parent normalizes, switches on type, calls the sub, aggregates stats and responds. Chosen.
- **B. One large single-canvas workflow** with all branches inline. Rejected: does not show "a big workflow containing small workflows", becomes a canvas nobody can skim, no reusable sub-workflows.
- **C. Event bus / queue chaining** (parent posts to sub webhooks). Rejected: more moving parts for a demo, sub-workflows are not called synchronously, responses get complicated.

Why A: matches the operator's framing ("wf lớn chứa nhiều wf nhỏ"), keeps each sub readable and independently importable, and shows the orchestration skill up front.

## Decisions already made

| ID | Choice | Rules out |
|---|---|---|
| D1 | Theme: e-commerce store operations | B2B lead-to-cash, real-estate ops |
| D2 | Parent + 4 sub-workflows via Execute Sub-workflow | single canvas, queue bus |
| D3 | New repo `n8n-store-ops-orchestrator`, self-contained; three old repos stay as single-purpose demos | merging into one old repo |
| D4 | Demo GIF = real n8n UI recording via Playwright/Chromium, with captions | terminal-only asciinema, HTML-only animation |
| D5 | Demo is rule-based and deterministic; LLM optional and not in the demo path | LLM required to run the demo |
| D6 | Fix the three old repos first (bug fix + prod JSON + README sync + new GIF), then build the fourth repo | building the big workflow first |
| D7 | 4 subs + error handler + parent + human-in-loop approval queue before any customer-facing send | auto-send, 3 subs, 5+ subs |

## Repo layout

```text
README.md
workflows/
  store-ops-orchestrator.demo.json      parent (orchestrator)
  sub-lead-order-router.demo.json
  sub-inbox-triage.demo.json
  sub-feed-monitor.demo.json
  sub-report-approval.demo.json
  error-handler.demo.json
sample-events/                          01-… through 14-… JSON files (table below)
scripts/
  demo.sh                               send the sequence, print one line per event
  verify.sh                             fresh container + imports + linkage + assertions
  record-demo.mjs                       Playwright recorder (optional tooling)
docs/
  workflow-diagram.png
  demo.gif
```

README covers: what it is, the event table, quick start (import order, how to link the four
Execute Sub-workflow nodes in the UI, activate, `scripts/demo.sh`), architecture diagram,
demo GIF, state model and its limits, production swap points (Gmail trigger, Shopify webhook,
Slack approval buttons, Sheets/DB counters), and the optional LLM classification note.

## System design

### Event contract (parent input)

`POST /webhook/store-ops` with JSON body:

```json
{ "type": "lead", "source": "website-form", "payload": { "name": "Alex Tran", "email": "alex.tran@example.com", "message": "Need a quote...", "budget": 800 } }
```

`type` must be one of `lead`, `message`, `order`, `feed`, `approval`, `report`.
Unknown type → HTTP 422, no sub-workflow called, response includes the intake trace.

### Envelope passed to every sub-workflow

```json
{
  "event_id": "evt_<timestamp>_<rand>",
  "type": "lead",
  "source": "website-form",
  "received_at": "ISO-8601",
  "payload": { },
  "trace": [ { "gate": "intake", "ok": true, "note": "accepted type=lead source=website-form" } ]
}
```

`approval` and `report` events additionally carry `snapshot: { "stats": {…}, "approvals": {…} }`,
attached by a parent Code node (`Attach Store Snapshot`) that reads the parent's static data.

### Event payload schemas (`payload` field per type)

| type | payload |
|---|---|
| `lead` | `{ "name": "Alex Tran", "email": "alex.tran@example.com", "phone": "+1-…", "company": "Northstar Dental", "source": "website-form", "message": "…", "budget": 800 }` — `phone/company/budget` optional |
| `message` | `{ "from": "customer@example.com", "subject": "…", "body": "…" }` |
| `order` | `{ "order_id": "ORD-1001", "customer": { "name": "…", "email": "…" }, "items": [ { "sku": "GRIND-01", "qty": 1, "price": 120 } ], "total": 780, "currency": "USD" }` |
| `feed` | `{ "source": "supplier-feed", "items": [ { "id": "A-100", "title": "…", "price": 500, "url": "https://example.com/a-100", "updated_at": "2026-12-12T08:00:00Z" } ] }` |
| `approval` | `{ "approval_id": "ap_…", "decision": "approve" \| "reject" }` |
| `report` | `{}` |

### Source logic to reuse (do not redesign)

The three demo workflows in the old repos already contain the rules; copy the code node bodies
and adjust only gate names, decision names, `stats_delta` and approval fields:

- Lead validation / scoring / dedup: `ngduyd/n8n-lead-capture-router` → `workflows/lead-capture-router.demo.json` → Code nodes `Validate & Normalize`, `Dedup + Score + Route` (spam regex `backlink|crypto|casino|loan|seo package`; hot if `budget` present or message matches `budget|quote|pricing|demo|book|buy|urgent|asap|automation|hubspot|crm`; otherwise warm; 24h window on email).
- Inbox normalization / classification / reply template: `ngduyd/n8n-ai-inbox-triage` → `workflows/ai-inbox-triage.demo.json` → Code nodes `Normalize Message`, `Classify (Rule-Based Fallback)`. Rule order is spam → billing → lead → support → other (lead is tested before support so "help us route leads" classifies as lead); urgency high when the text matches `today|urgent|asap|blocked|this week`.
- Feed normalization / dedup: `ngduyd/n8n-data-monitor-report` → `workflows/data-monitor-report.demo.json` → Code nodes `Normalize Input`, `Dedup & Detect New` (key = `String(item.id || item.url || item.title)`, set seen as the loop runs so a repeat inside one run is DUPLICATE, note = comma-joined `key:NEW|DUPLICATE`).
- Order validation and approval handling have no existing source; the rules in this spec are the source of truth.

Clone the three repos from GitHub; local `/tmp` copies are not guaranteed to exist.

### Sub-workflow result contract (returned to the parent)

```json
{
  "ok": true,
  "event_id": "evt_…",
  "type": "lead",
  "decision": "accepted | duplicate | rejected | logged | draft_queued | flagged | new_items | no_changes | approved_simulated | already_decided | not_found | invalid_decision",
  "data": { },
  "approval": { "approval_id": "ap_…", "kind": "draft_reply", "to": "…", "subject": "…", "body": "…", "status": "pending", "event_id": "evt_…" },
  "approval_update": { "approval_id": "ap_…", "status": "approved | rejected" },
  "stats_delta": { "leads_seen": 1, "leads_hot": 1 },
  "trace": [ … the envelope trace plus sub gates … ]
}
```

Every sub echoes `event_id` and `type` from the envelope so the parent response can use them
without reaching back into the intake node.
`approval` is present only when the sub queued a pending customer-facing draft.
`approval_update` is present only when the sub decided a queued approval.
`trace` returned by the sub is the **full** trace (envelope trace + its own gates); the parent
only appends the aggregate gate.

### Gates (trace vocabulary)

| Prefix | Gates |
|---|---|
| parent | `intake`, `aggregate` |
| sub 1 | `lead.validate`, `lead.dedup`, `lead.score_route`, `order.validate`, `order.dedup`, `order.route` |
| sub 2 | `triage.normalize`, `triage.classify`, `triage.route`, `triage.result` |
| sub 3 | `feed.normalize`, `feed.dedup`, `feed.result` |
| sub 4 | `approval.decide`, `report.build` |

`ok: false` marks the gate that stopped or rejected the input. Lines after a failed gate are not emitted.

### Parent: `workflows/store-ops-orchestrator.demo.json`

Nodes (left to right):

1. `Webhook` — POST `/store-ops`, `responseMode: responseNode`.
2. `Intake & Normalize` (Code) — validates `type`, builds the envelope, emits `{valid, errors, envelope…}` at top level (`event_id`, `type`, `source`, `received_at`, `payload`, `trace`, `valid`, `errors`).
3. `Route by Event Type` (Switch v3, correct condition object format).
   - rules in this order: `lead`, `order` → `Execute: Lead & Order Router`; `message` → `Execute: Inbox Triage`; `feed` → `Execute: Feed Monitor`; `approval`, `report` → `Attach Store Snapshot`;
   - fallback (`extra`) → `Respond 422 Invalid`.
4. `Attach Store Snapshot` (Code) — copies parent `staticData.stats` and `staticData.approvals` into `snapshot`, passes the rest through.
5. Four `Execute Sub-workflow` nodes:
   - `Execute: Lead & Order Router` → sub-workflow `sub-lead-order-router`
   - `Execute: Inbox Triage` → `sub-inbox-triage`
   - `Execute: Feed Monitor` → `sub-feed-monitor`
   - `Execute: Report & Approval` → `sub-report-approval`
6. `Aggregate & Record` (Code) — all four execute nodes converge here:
   - merges `stats_delta` into `store.stats`
   - increments `store.stats.events_processed`
   - stores `approval` into `store.approvals[approval_id]`
   - applies `approval_update` to the stored approval status
   - returns the HTTP response body (see below).
7. `Respond 200` (Respond to Webhook) — body `={{ $json }}`.
8. `Respond 422 Invalid` (Respond to Webhook, responseCode 422) — body
   `={{ {ok:false, status:'invalid', type:$json.type, errors:$json.errors, trace:$json.trace} }}`.

Success response body:

```json
{ "ok": true, "event_id": "evt_…", "type": "lead", "decision": "accepted", "data": { … }, "approval_id": "ap_… or null", "report": null, "trace": [ … ] }
```

`report` is populated only for `type=report`.

Note: in n8n, Execute Sub-workflow nodes reference the sub-workflow by id. The repo's JSON
files cannot embed ids that survive import; linking the four nodes in the n8n UI is a
documented step in the README. The demo automation links them through the REST API after
import.

### Sub 1: `sub-lead-order-router.demo.json`

Trigger: `When Executed by Another Workflow` (pass-through input).
`Kind?` IF (v2 object format) `{{$json.type}} == 'order'` splits two paths.

Lead path:
- `Lead: Validate` (Code, from WF1 demo logic) → gate `lead.validate`
- `Lead: Dedup, Score & Route` (Code, from WF1 demo logic, static key `seenLeads` email → timestamp) → gates `lead.dedup`, `lead.score_route`
- decisions:
  - invalid → `rejected`, `data.errors`, stats `leads_seen+1, leads_invalid+1`
  - duplicate → `duplicate`, `data.action=update_last_seen_only`, stats `leads_seen+1, leads_duplicate+1`
  - hot → `accepted`, `data.action=notify_sales`, stats `leads_seen+1, leads_hot+1`, no approval
  - warm → `draft_queued`, `data.action=auto_reply`, `approval` (kind `draft_reply`, to lead email, template body with the lead's name), stats `leads_seen+1, leads_warm+1, approvals_queued+1`
  - spam → `logged`, `data.action=log_only`, stats `leads_seen+1, leads_spam+1`

Order path:
- `Order: Validate` (Code) — `order_id` present, `items` non-empty array, `total` a number > 0 → gate `order.validate`
- `Order: Dedup & Route` (Code, static key `seenOrders` by `order_id`) → gates `order.dedup`, `order.route`
  - invalid → `rejected`, stats `orders_seen+1, orders_invalid+1`
  - duplicate → `duplicate`, `data.action=ignore`, stats `orders_seen+1, orders_duplicate+1`
  - `total >= 500` → `flagged`, `data.action=notify_ops`, stats `orders_seen+1, orders_high_value+1`
  - otherwise → `accepted`, `data.action=auto_fulfill`, stats `orders_seen+1, orders_accepted+1`

Both paths converge on `Return Result` (Code) which passes the item JSON through.

### Sub 2: `sub-inbox-triage.demo.json`

- Trigger
- `Triage: Normalize` (Code, from WF2 demo) → gate `triage.normalize`
- `Triage: Classify` (Code, rule-based, same rules as WF2 demo: spam → billing → lead → support, else other; lead is tested before support so "can you help us route leads" classifies as lead) → gates `triage.classify`, `triage.route`; returns `classification {intent, urgency, spam, suggested_reply}`
- `Triage: Route` Switch v3 (correct object format) on `{{$json.classification.intent}}` with rules spam, lead, support, billing and fallback other
- One result Code node per branch:
  - spam → `logged`, `data.action=log_only`, stats `messages_seen+1, messages_spam+1`
  - lead → `draft_queued`, `data.action=create_draft_and_notify`, approval (draft_reply to `from`), stats `messages_seen+1, messages_lead+1, approvals_queued+1`
  - support → `draft_queued`, `data.action=create_draft_and_task`, approval, stats `messages_seen+1, messages_support+1, approvals_queued+1`
  - billing → `draft_queued`, `data.action=create_draft_and_task`, approval, stats `messages_seen+1, messages_billing+1, approvals_queued+1`
  - other → `logged`, `data.action=log_only`, stats `messages_seen+1, messages_other+1`
- Converge on `Return Result`

### Sub 3: `sub-feed-monitor.demo.json`

- Trigger
- `Feed: Normalize` (Code, from WF3 demo) → gate `feed.normalize`
- `Feed: Dedup` (Code, static key `seenFeed` items by `id || url || title`, from WF3 demo) → gates `feed.dedup`, `feed.result` (note includes `NEW`/`DUPLICATE` per key)
- `Has New Items?` IF v2 (correct object format) `{{$json.new_count}} > 0`
  - true → `Result: New Items` (Code): decision `new_items`, `data.action=alert`, stats `feed_runs+1, feed_items_new+=new_count`
  - false → `Result: No Changes` (Code): decision `no_changes`, `data.action=none`, stats `feed_runs+1`
- Converge on `Return Result`

### Sub 4: `sub-report-approval.demo.json`

Trigger receives envelope incl. `snapshot`.
`Kind?` IF (v2 object format) `{{$json.type}} == 'approval'`.

Approval path — `Approval: Decide` (Code) → trace gate `approval.decide`:
- payload `{approval_id, decision: "approve" | "reject"}`
- missing id in snapshot → decision `not_found`
- decision not approve/reject → decision `invalid_decision`, `data.errors`
- approval exists but `status !== "pending"` → `already_decided`
- approve → `approved_simulated`, `data { approval_id, status:'approved', sent:false, would_send:{to,subject,body_preview}, note:'demo mode: no email is sent' }`, `approval_update {approval_id, status:'approved'}`, stats `approvals_approved+1`
- reject → `rejected`, `data { approval_id, status:'rejected' }`, `approval_update {approval_id, status:'rejected'}`, stats `approvals_rejected+1`

Report path — `Report: Build` (Code) → trace gate (`report.build`):
- reads `snapshot.stats` and `snapshot.approvals`
- `report = { generated_at, events_processed, stats, approvals: { queued, pending, approved, rejected, pending_ids }, summary_lines: [...] }`
- `events_processed` in the report is the counter before the report event itself is aggregated (event 13 sees 12)
- `summary_text` = plain-text report, one line per metric with values > 0
- decision `report_ready`, `data.report`, `data.summary_text`, no stats delta

Converge on `Return Result`.

### State model

Parent static data (`$getWorkflowStaticData('global')`):

- `stats` (integer counters; created on first use, missing key = 0):
  `events_processed, leads_seen, leads_hot, leads_warm, leads_spam, leads_duplicate, leads_invalid,
  orders_seen, orders_accepted, orders_high_value, orders_duplicate, orders_invalid,
  messages_seen, messages_lead, messages_support, messages_billing, messages_spam, messages_other,
  feed_runs, feed_items_new, approvals_queued, approvals_approved, approvals_rejected`
- `approvals`: map `approval_id → {approval_id, kind, to, subject, body, status, event_id, created_at}`

Sub static data is separate per sub-workflow: `seenLeads`, `seenOrders`, `seenFeed`.
Static data survives across webhook calls while the n8n instance lives (same as the WF1/WF3 demos).
Concurrent executions can race (last write wins); accepted for the demo and noted in README.

Contingency (verify as the first build step): if sub-workflow static data does not persist
across Execute Sub-workflow calls on the pinned n8n version, the dedup maps (`seenLeads`,
`seenOrders`, `seenFeed`) move into the parent snapshot and each sub returns an updated map in
`stats_delta`/`state_update` that the parent stores. Either way the observable responses and
counts in the acceptance criteria stay the same.

### Error handling

- Unknown event type → 422 with trace, parent only.
- Bad payload inside a sub (invalid email, order, approval id) → handled in-band: parent returns
  HTTP 200 with `ok:true` (the orchestrator processed the event) and the outcome is in
  `decision` plus the failing gate (`ok:false`) in `trace`; `data.errors` carries the reason.
  `ok:false` at the top level is reserved for the 422 unknown-type response.
- Unexpected node failure → n8n error workflow `error-handler.demo.json` (Error Trigger → Format Error), same shape as the old repos.

### Demo dataset and scenario

`sample-events/` — plain JSON files, no personal data:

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

Approval ids are generated at runtime; the demo script reads `approval_id` from the response
of events 2 and 4 and injects it into events 11 and 12.

`scripts/demo.sh` runs the sequence against a running instance and prints a short summary line
per event. `scripts/verify.sh` runs the same sequence on a fresh n8n container and asserts every
expected `decision`, status code, trace failure point, and the report totals; exit 0 only when all
assertions pass.

### Old repo fixes

Three repos, each fixed on its own branch and PR:

**WF1 `n8n-lead-capture-router`**
- prod `lead-capture-router.json`: rewrite `Is Valid?` IF and `Route Switch` Switch conditions to the current n8n object format; add the missing dedup path so the README map is true: `Lookup Existing Lead (Sheets)` → `Dedup Check (Code, 24h)` → duplicate: `Update Last Seen (Sheets)` → `Respond 200 Duplicate`; unique: continue to `Upsert Lead (Sheets)` → `Score & Route`. The `Leads` tab gets a `last_seen` column (set on insert and on duplicate) because the existing `timestamp` column is only creation time; README column list updated.
- README: keep the map aligned node-for-node with both files after the change.

**WF2 `n8n-ai-inbox-triage`**
- demo + prod: rewrite `Route by Intent` Switch conditions to the object format so each intent reaches its branch (verified live on lead, support, spam).
- prod: rename `Classify (Fallback/Placeholder)` → `Classify (Rule-Based Fallback)`; README stops claiming an LLM node exists and states where to swap one in; sample output table gets the real urgency (support with "blocking … today" → high).

**WF3 `n8n-data-monitor-report`**
- demo + prod: rewrite `Has New Items?` IF conditions to the object format (verified live: a repeat run returns `no_changes`).
- prod: make the no-new-items branch also pass through `Append Log (Sheets)`; after it add `Build Summary (Code)` → `Should Send Report?` IF → `Send Daily Report (Slack)`. `Build Summary` keeps date-keyed daily counters in static data (`daily = {date, runs, new_total}`), resets them when the UTC date changes, and sets `send_report` true once per day at the first run at or after 18:00 UTC (`REPORT_HOUR` env, default 18). `Should Send Report?` uses the current IF object format.
- README map aligned to the resulting nodes.

**All three**
- Re-record `docs/demo.gif` from the n8n UI (same recorder as the new repo), replacing the terminal GIFs.
- README demo section shows the new GIF and the real run commands.
- Add `scripts/verify.sh` equivalent to the new repo? Optional: keep the existing `scripts/demo.sh`; the design only requires the new repo to own the assertion harness, the old repos only need a live manual run recorded as verification evidence in the PR body.

### Demo media spec

- Recorder: Playwright driving Chromium (module path and browser path above), running against a fresh local n8n instance with the demo workflows imported, linked and activated.
- Frames: n8n editor canvas at the moment an execution completes (nodes coloured by result), plus a node's input/output panel for the key result, plus the final report response rendered in the UI where possible.
- Captions: one short line per frame (event sent → decision), drawn on top of the frame with a solid background, large enough to read at half width.
- Format: animated GIF, 1000–1280 px wide, 7–10 fps, 30–45 s total, ≤ 5 MB. No mp4 committed to the repo.
- One GIF per repo:
  - new repo: the full chain (a few representative events: hot lead, support message, high-value order, feed no-changes, approval, report).
  - WF1: hot, duplicate, invalid.
  - WF2: lead, support, spam.
  - WF3: run 1 new, run 2 new, run 2 no changes.
- The recorder script lives in each repo at `scripts/record-demo.mjs` (same file with a per-repo scenario table at the top), resolves Playwright from `process.env.PLAYWRIGHT_MODULE` or normal node resolution, and is documented as optional tooling.
- Events are sent by the recorder through the webhook with `fetch` (not by clicking Execute in the UI); the browser is only used to show the workflow canvas, the execution result and the node output panel. The recorder uses a fresh instance with the demo owner (`demo@example.com` / `DemoPass1234`), logs in through the UI, then navigates to the execution view after each event.

## Acceptance criteria

- AC-1: From a fresh n8n container, importing the five demo workflows (+ error handler), linking the four Execute nodes and activating the parent, `POST /webhook/store-ops` returns 200 and a valid envelope for each of the 14 sample events.
- AC-2: Each event's returned `decision`, `data` highlights and final trace gate match the table above; the failing gate for event 3 is `lead.dedup`, for event 10 is absent with `feed.result` showing all DUPLICATE.
- AC-3: `13-report.json` totals equal the events processed in the same instance: stats sum matches (leads_seen=3, messages_seen=2, orders_seen=2, feed_runs=3, feed_items_new=3, approvals_queued=2, approvals_approved=1, approvals_rejected=1), `events_processed` is 12, `pending` is 0 after events 11–12.
- AC-4: `14-invalid-type.json` returns HTTP 422 with `status:"invalid"` and `errors:["unknown_type"]`, no sub-workflow execution.
- AC-5: Without restarting the instance, re-sending `01-lead-hot.json`, `06-order-normal.json` and `10-feed-run-2-again.json` returns `duplicate`, `duplicate` and `no_changes` respectively, and the following `report` event shows leads_seen=4, leads_duplicate=2, orders_seen=3, orders_duplicate=1, feed_runs=4, feed_items_new=3 (only state saved across calls explains these numbers).
- AC-6: Sub-workflow JSON files are importable standalone and the parent's Execute nodes reference them by id after the documented linking step.
- AC-7: `scripts/verify.sh` exits 0 on a clean run and non-zero if any expectation above is wrong (prove by temporarily breaking one expectation).
- AC-8: `docs/demo.gif` for each repo is the new n8n UI recording, ≤ 5 MB, and README only embeds that GIF plus the diagram.
- AC-9: Old repo READMEs match their JSON files node-for-node; WF2 README no longer claims an LLM node; WF1 prod contains a dedup path; WF3 prod contains the summary/report nodes.
- AC-10: No credentials, tokens, real emails or personal data exist in any committed file (only `@example.com`).

## Wrong implementations to guard against

- Switch or IF nodes authored in the old `conditions: { string|number|boolean: [...] }` shape again — must fail the live assertion that each branch is reached.
- A response body built from constants instead of the sub-workflow output — assertion compares response fields with the sample event values.
- `sent:true` or any Gmail/Slack node in the demo path — grep + response assertions.
- A report computed from a separate counter list instead of the parent's static data — assertion checks totals after a second pass.
- Demo GIF assembled from a script's text output rather than the n8n UI — visual check of frames plus the recorder script committed.

## Calls made at the builder check (mine, not the operator's)

- Reuse existing demo code node bodies verbatim from the three repos (see "Source logic to reuse"); only gate/decision/approval fields are adapted.
- Event payload schemas above are the shapes the sample events use; builder may add optional fields but must not rename existing ones.
- Order validation errors are named `missing_order_id`, `empty_items`, `invalid_total`; approval errors are `unknown_approval`, `invalid_decision`.
- Feed dedup and empty-key behaviour follow the WF3 demo code exactly.
- Pin the n8n image tag for build and verification.
- Old-repo prod JSONs are import-checked only; README claim sync is mandatory.
- Recorder posts events with fetch; each repo carries its own `scripts/record-demo.mjs`; demo owner credentials are local-only.
- Parent `ok` means "event processed"; business rejections keep HTTP 200 and `ok:true`, unknown type is 422 `ok:false`.

## What is left to the builder

- Exact n8n node parameter JSON for the current image (`n8nio/n8n:latest`): read `/rest/node-types` defaults for IF v2, Switch v3, Execute Sub-workflow, Respond to Webhook, Code v2 rather than guessing.
- How the Execute Sub-workflow node stores its workflow reference in the REST payload and the UI linking step wording.
- Exact Playwright selectors for login, opening the workflow, opening an execution and the node output panel; a fallback if the output panel is too small to read is a caption strip plus a rendered JSON card on the same frame.
- PNG diagram generator (graphviz or PIL) and visual style of the diagram.
- Any extra trace note text that makes the GIF self-explanatory without lengthening it.
