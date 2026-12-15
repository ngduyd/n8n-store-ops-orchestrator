# Store Ops Orchestrator Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the three old n8n demo repos (broken Switch/IF condition formats, README drift, terminal GIFs) and build `ngduyd/n8n-store-ops-orchestrator`: one parent workflow dispatching four sub-workflows for an invented online store, with an assertion harness, README + diagram, and n8n-UI demo GIFs.

**Architecture:** A demo parent webhook normalizes typed events (`lead|message|order|feed|approval|report`) and calls sub-workflows through Execute Sub-workflow nodes. State lives in n8n workflow static data (parent: stats + approvals; subs: dedup maps). A Python-stdlib harness drives a fresh Docker n8n per scenario to assert every decision and trace gate.

**Tech Stack:** Docker `n8nio/n8n:3.5.6`, bash, Python 3 stdlib, Node ESM + Playwright/Chromium + ffmpeg for the recorder, GitHub CLI.

**Spec:** `docs/superpowers/specs/2026-12-15-store-ops-orchestrator-design.md`

## Global Constraints

- n8n image pinned to `n8nio/n8n:3.5.6`; every script reads `N8N_IMAGE` with that default. `/rest/settings` of this image reports `versionCli: 3.5.6`.
- No credentials, tokens, real emails, or personal data in committed files; only `@example.com` / `.example` addresses.
- Demo workflows never contain Gmail/Slack/Sheets/LLM nodes. Approval "send" is simulated: `data.sent` is `false`, never anything else.
- Trace gates use the spec's prefixes (`intake`, `aggregate`, `lead.*`, `order.*`, `triage.*`, `feed.*`, `approval.*`, `report.*`). `ok:false` marks the gate that stopped the event; nothing after it is emitted. A sub returns the full trace (envelope trace + its gates); the parent appends only `aggregate`.
- Parent response: HTTP 200 with `ok:true` for every processed event, including business rejections (`decision` + failing gate carry the failure). Unknown event type: HTTP 422 with `{ok:false, status:'invalid', type, errors:['unknown_type'], trace}` and no sub-workflow called.
- Stats counter names are exactly: `events_processed, leads_seen, leads_hot, leads_warm, leads_spam, leads_duplicate, leads_invalid, orders_seen, orders_accepted, orders_high_value, orders_duplicate, orders_invalid, messages_seen, messages_lead, messages_support, messages_billing, messages_spam, messages_other, feed_runs, feed_items_new, approvals_queued, approvals_approved, approvals_rejected`.
- Event payload field names are fixed by the spec's schema table; do not rename.
- New-repo work happens in worktree `.worktrees/store-ops-orchestrator`, branch `feat/store-ops-orchestrator`. Old-repo fixes happen on `fix/...` branches inside worktrees of those repos (clone them from GitHub under `/home/ngduyd/Downloads/n8n-<repo-name>`).
- No comments in code except the cases allowed by the working agreement; JS in Code nodes counts as code.

## Verified platform facts (n8n 3.5.6, probed live)

- IF node `typeVersion: 2.4` works with the v2 object format: `parameters.conditions = { options:{ caseSensitive:true, leftValue:"", typeValidation:"loose", version:2 }, conditions:[{ id:"c1", leftValue:"={{$json.n}}", rightValue:0, operator:{ type:'number', operation:'gt' } }], combinator:'and' }`, `parameters.options = {}`. The old flat shape `conditions:{ string|number|boolean:[...] }` is broken (routes wrong / always true). String op: `operator:{ type:'string', operation:'equals' }`.
- Switch node `typeVersion: 3` works with the v2 object format (WF1 demo's `Route Switch` is the reference): each rule's `conditions` is `{ options:{caseSensitive:true,leftValue:"",typeValidation:"loose"}, conditions:[{leftValue, rightValue, operator:{type:'string',operation:'equals'}}], combinator:'and' }`, `renameOutput:true`, `outputKey:"<name>"`, `options:{fallbackOutput:'extra'}`.
- Execute Sub-workflow: caller node `n8n-nodes-base.executeWorkflow` `typeVersion: 1.4`, `parameters = { workflowId: { __rl:true, value:"<sub workflow id>", mode:"list", cachedResultName:"<sub workflow name>" }, options:{} }`. Callee trigger `n8n-nodes-base.executeWorkflowTrigger` `typeVersion: 1.3`, `parameters:{ inputSource:"passthrough" }`.
- Every sub-workflow must be **activated before** the parent is activated; otherwise activation fails with `Cannot publish workflow: Node "Execute" references workflow <id> ("<name>") which is not published.`
- Sub-workflow `$getWorkflowStaticData('global')` persists across Execute Sub-workflow calls (probe returned `static_n: 1` then `2`). No snapshot fallback is needed.
- Respond to Webhook `typeVersion: 1.5` with `parameters.respondWith:"json"`, `responseBody:"={{ $json }}"`, `options.responseCode` works (200 and 422).
- REST used by the harness: `POST /rest/owner/setup`, `POST /rest/login` (cookie), `POST /rest/workflows` (body `{name,nodes,connections,settings}` → returns `data.id` and `data.versionId`), `POST /rest/workflows/<id>/activate` body `{"versionId":"<versionId>"}`, webhooks at `http://localhost:5678/webhook/<path>`.

## Review Focus

1. Sub-workflow dedup state must survive separate parent webhook executions (not just one driver call) — covered by parent scenario events 1→3 and the repeat pass.
2. Bad payload types inside a sub must not crash it: order `total:"780"` → rejected `invalid_total`; missing `items` → `empty_items`; missing `order_id` → `missing_order_id`; lead with non-email → rejected `invalid_email`.
3. Same key twice inside one feed run → one NEW then one DUPLICATE, `new_count:1`.
4. Approving the same approval twice → second returns `already_decided`, no `approval_update`, no extra stats.
5. Unknown approval id → `not_found` with `errors:['unknown_approval']`, no crash.

## Part A — old repo fixes (do first, per D6)

Small fix branches in the three old repos, one PR each; GIF re-records are Part C (after the recorder exists).
Verification for each old repo:
- demo JSON: fresh `n8nio/n8n:3.5.6` container, owner reset, import via REST, activate, run `scripts/demo.sh`, capture output for the PR body;
- prod JSON: `POST /rest/workflows` succeeds (no node validation error); no live execution (needs credentials).

### Task A1: WF1 `n8n-lead-capture-router`

**Files:**
- Modify: `workflows/lead-capture-router.json`, `README.md`
- Verify only: `workflows/lead-capture-router.demo.json`, `sample-payloads/*.json`, `scripts/demo.sh`

**Interfaces:**
- New prod nodes: `Lookup Existing Lead (Sheets)`, `Dedup Check (Code)`, `IF Duplicate?`, `Update Last Seen (Sheets)`, `Respond 200 Duplicate`.

- [ ] **Step 1:** Clone the repo to `/home/ngduyd/Downloads/n8n-lead-capture-router` if absent; `git worktree add .worktrees/wf1-fix -b fix/wf1-conditions-dedup main`.
- [ ] **Step 2:** In `workflows/lead-capture-router.json`, rewrite `Is Valid?` IF conditions and `Route Switch` rules into the object formats above (keep the same leftValues, rightValues, output order hot/warm/spam).
- [ ] **Step 3:** Add the dedup path between `Is Valid?` true output and `Upsert Lead (Sheets)`:
  `Lookup Existing Lead (Sheets)` (googleSheets 4.7, resource `sheet`, operation `lookup`, documentId `={{$env.LEADS_SHEET_ID}}`, sheetName `Leads`, lookupColumn `email`, lookupValue `={{ $json.lead.email }}`, options `{ continue: true, returnAllMatches: true }`) → `Dedup Check (Code)` (reads `$input.all()` rows, current lead from `$('Validate & Normalize').first().json.lead`, emits `{ lead, duplicate, existing }` with `duplicate` true when any row's lowercased `email` matches and `last_seen` is within 24h of now) → `IF Duplicate?` (v2.4 object format, boolean `$json.duplicate` equals true):
  - true → `Update Last Seen (Sheets)` (googleSheets 4.7 `appendOrUpdate` on `Leads` matching `email`, columns `email` and `last_seen: ={{ new Date().toISOString() }}`) → `Respond 200 Duplicate` (respondToWebhook 1.5, body `={{ {ok:true, status:'duplicate', lead_id:$json.lead_id ?? "", email:$json.email} }}`; the node can read `$('Validate & Normalize').first().json.lead` if the sheet node does not carry it) — make the body use `$('Validate & Normalize').first().json.lead.lead_id` and `.email` to avoid depending on sheet output;
  - false → `Upsert Lead (Sheets)` (existing node, appended `last_seen` column expression) → rest of the existing chain.
  Keep credentials placeholders (`id: "__SET_IN_N8N__"`) on the new nodes like the existing Sheets nodes.
- [ ] **Step 4:** Update `README.md`: add `last_seen` to the `Leads` tab columns list; update the Workflow map to the actual node chain (Webhook → Validate → Is Valid? → Lookup Existing Lead → Dedup Check → IF Duplicate? → [duplicate] Update Last Seen → Respond 200 Duplicate / [unique] Upsert Lead → Score & Route → Route Switch → …).
- [ ] **Step 5:** Run the verification: start fresh n8n 3.5.6, setup owner, import + activate `lead-capture-router.demo.json`, run `scripts/demo.sh http://localhost:5678/webhook/lead-capture`, check hot → `accepted/hot/notify_sales`, warm → `accepted/warm/auto_reply`, duplicate → `duplicate/update_last_seen_only`, invalid → `status invalid` HTTP 400. Then `POST /rest/workflows` the prod JSON and confirm the response has `data.id`. Record the commands + outputs for the PR body.
- [ ] **Step 6:** Commit, push, open a draft PR with body-file covering What/Why/Decisions/Non-goals/Verification output.

### Task A2: WF2 `n8n-ai-inbox-triage`

**Files:**
- Modify: `workflows/ai-inbox-triage.demo.json`, `workflows/ai-inbox-triage.json`, `README.md`

- [ ] **Step 1:** Worktree `.worktrees/wf2-fix`, branch `fix/wf2-switch-format` from `main`.
- [ ] **Step 2:** Rewrite `Route by Intent` Switch rules in both JSONs to the object format (rules in order spam, lead, support, billing; fallback other; output connections unchanged).
- [ ] **Step 3:** In the prod JSON rename node `Classify (Fallback/Placeholder)` → `Classify (Rule-Based Fallback)` (node name, `name` field, and any two-argument references in other nodes' expressions).
- [ ] **Step 4:** README: remove the claim that an AI LLM node exists (What this solves bullet + Workflow map line); state that classification is rule-based and where to swap an LLM node in; fix the sample outputs table (`support.json` → `urgency=high`, `action=create_draft_and_task`; `lead.json` → `urgency=high`, `action=create_draft_and_notify`; `spam.json` → `action=log_only`).
- [ ] **Step 5:** Verify demo live on fresh n8n 3.5.6: run `scripts/demo.sh` → lead returns `action:"create_draft_and_notify" intent:"lead"`, support → `action:"create_draft_and_task" intent:"support"` (this fails before the switch fix with `log_only/spam`), spam → `action:"log_only" intent:"spam"`. Import prod JSON via REST and confirm `data.id`.
- [ ] **Step 6:** Commit, push, open draft PR.

### Task A3: WF3 `n8n-data-monitor-report`

**Files:**
- Modify: `workflows/data-monitor-report.demo.json`, `workflows/data-monitor-report.json`, `README.md`

- [ ] **Step 1:** Worktree `.worktrees/wf3-fix`, branch `fix/wf3-if-report` from `main`.
- [ ] **Step 2:** Rewrite `Has New Items?` IF conditions in both JSONs to the object format (`$json.new_count` number `gt` 0).
- [ ] **Step 3:** Prod JSON:
  - route the false output of `Has New Items?` to `Append Log (Sheets)` as well (so the no-new branch still logs);
  - after `Append Log (Sheets)` add `Build Summary (Code)`: keeps `daily = {date, runs, new_total}` in static data (UTC date; reset when date changes), adds the current run (`runs+1`, `new_total + new_count`), sets `send_report = (hour >= Number($env.REPORT_HOUR || 18)) && daily.last_sent !== today`, sets `daily.last_sent = today` when it fires; returns `{ summary, daily, send_report }` where `summary` is a plain-text line with runs/new totals;
  - `Should Send Report?` (IF 2.4 object format, boolean `$json.send_report` true) true → `Send Daily Report (Slack)` (slack 2.2, channel `#ops-alerts`, text `={{ ':bar_chart: Daily monitor report - ' + $json.summary }}`). False output left unconnected.
  - `Build Summary` reads `new_count` from `$('Dedup & Detect New').first().json.new_count`.
  - Keep existing credentials placeholders style on the new Slack node.
- [ ] **Step 4:** README: workflow map aligned to the resulting prod nodes (Schedule → Fetch Source → Dedup & Detect New → Has New Items? → [yes] Alert + Append Log / [no] Append Log → Build Summary → Should Send Report? → Send Daily Report); mention `REPORT_HOUR` env (default 18 UTC) and that the report is sent once per UTC day.
- [ ] **Step 5:** Verify demo live on fresh n8n 3.5.6: post `sample-data/feed-run-1.json` → `status:"new_items", new_count:2`; `feed-run-2.json` → `new_count:1`; `feed-run-2.json` again → `status:"no_changes", new_count:0` (fails before the IF fix: returns `new_items`). Import prod JSON via REST, confirm `data.id`.
- [ ] **Step 6:** Commit, push, open draft PR.

## Part B — new repo `n8n-store-ops-orchestrator`

Branch `feat/store-ops-orchestrator`, worktree `.worktrees/store-ops-orchestrator`. New files (all paths relative to that worktree):

- `scripts/verify.py`, `scripts/verify.sh`, `scripts/demo.sh`
- `sample-events/01-…` to `14-…` (names in the spec's scenario table)
- `workflows/sub-lead-order-router.demo.json`, `sub-inbox-triage.demo.json`, `sub-feed-monitor.demo.json`, `sub-report-approval.demo.json`, `store-ops-orchestrator.demo.json`, `error-handler.demo.json`
- `docs/workflow-diagram.png`, `docs/demo.gif`, `scripts/record-demo.mjs`
- `README.md` (replace the placeholder initial README), `.gitignore` (`.worktrees/`)

### Task B1: Harness + sample events

**Files:**
- Create: `scripts/verify.py`, `scripts/verify.sh`, `sample-events/01-lead-hot.json` … `14-invalid-type.json`, `.gitignore`

**Interfaces (used by B2–B6):**
- `verify.sh` is a thin wrapper: `exec python3 "$(dirname "$0")/verify.py" "$@"`.
- `verify.py` (stdlib only; `urllib.request`, `http.cookiejar`, `subprocess`, `json`, `argparse`) exposes:
  - `class Harness(image: str)` used as a context manager. On `__enter__`: `docker rm -f n8n-verify` (ignore error), `docker volume rm n8n_verify_<pid>` (ignore error), `docker run -d --rm --name n8n-verify -p 5678:5678 -v n8n_verify_<pid>:/home/node/.n8n -e N8N_DIAGNOSTICS_ENABLED=false -e N8N_PERSONALIZATION_ENABLED=false <image>`; polls `GET /rest/settings` every 2 s until body contains `"data"` (max 120 tries); `POST /rest/owner/setup` with `{"email":"demo@example.com","firstName":"Demo","lastName":"User","password":"DemoPass1234"}`; `POST /rest/login` with `{"emailOrLdapLoginId":"demo@example.com","password":"DemoPass1234"}`, keeping cookies. On `__exit__`: `docker rm -f n8n-verify`, `docker volume rm n8n_verify_<pid>`.
  - `h.base = "http://localhost:5678"`, `h.api(method: str, path: str, body=None) -> dict` (raises `RuntimeError(body)` on HTTP status >= 400).
  - `h.import_workflow(path: str, links: dict[str, tuple[str, str]] | None = None) -> tuple[str, str]`: loads the JSON file, sends `{name, nodes, connections, settings}`; if `links` maps a node name to `(sub_id, sub_name)`, sets that node's `parameters.workflowId = {"__rl": True, "value": sub_id, "mode": "list", "cachedResultName": sub_name}` before POST. Returns `(id, versionId)`.
  - `h.activate(wf_id: str, version_id: str) -> None`.
  - `h.make_driver(key: str, sub_id: str, sub_name: str) -> None`: imports (with link on node `Execute`) and activates a driver workflow: `Webhook` (POST, path `driver-<key>`, responseNode) → `Execute` (executeWorkflow 1.4) → `Respond` (respondToWebhook 1.5, `={{ $json }}`). Calling `h.post_webhook("/webhook/driver-<key>", envelope) -> (status, body)` runs one sub standalone.
  - `h.post_webhook(path: str, payload: dict) -> tuple[int, dict]`: POSTs JSON with `Content-Type: application/json`, returns `(status, parsed_body_or_text_dict)`. HTTP 422 must not raise.
  - `check(cond: bool, msg: str)` appends to a module-level failures list and prints `PASS <msg>` / `FAIL <msg>`; `flush() -> int` prints `N checks, M failed`, returns `M` (0 = success).
  - `SCENARIOS: dict[str, callable]` (empty in B1; filled by B2–B6). CLI: `--scenario NAME` (repeatable; default = all registered in insertion order), `--image` (default `os.environ.get("N8N_IMAGE", "n8nio/n8n:3.5.6")`), `--self-test`, `--check-samples`. Each scenario runs in its own fresh `Harness`, checks are flushed per scenario, process exits 1 if any failure.
- Sample-event envelope: every file is `{"type": "...", "source": "...", "payload": {...}}`. Values pinned (assertions in B2–B6 depend on them):

| file | type | payload essentials |
|---|---|---|
| `01-lead-hot.json` | lead | name `Alex Tran`, email `alex.tran@example.com`, company `Northstar Dental`, message `Hi, we need a quote for automating lead follow-up from our website to HubSpot and Slack. Can we book a demo this week? Budget around $800.`, budget `800`, source `website-form` |
| `02-lead-warm.json` | lead | name `Taylor Morgan`, email `taylor.morgan@example.com`, message `Just curious about what you do. No rush.`, source `website-form` (no budget field) |
| `03-lead-duplicate.json` | lead | email `alex.tran@example.com`, name `Alex Tran`, message `Following up again - still interested in the automation demo.`, source `facebook-ads` |
| `04-message-support.json` | message | from `customer@example.com`, subject `Cannot access my account`, body `Hello, I reset my password twice but still cannot log in. This is blocking my work today. Please help.` |
| `05-message-spam.json` | message | from `promo@random-offers.example`, subject `Buy backlinks and crypto loan now`, body `Guaranteed #1 SEO ranking, casino traffic, cheap backlinks. Click now.` |
| `06-order-normal.json` | order | order_id `ORD-1001`, customer `{name:"Sam Lee", email:"sam.lee@example.com"}`, items `[{sku:"MUG-01", qty:2, price:35}]`, total `70`, currency `USD` |
| `07-order-high-value.json` | order | order_id `ORD-1002`, customer `{name:"Kim Park", email:"kim.park@example.com"}`, items `[{sku:"GRINDER-PRO", qty:1, price:780}]`, total `780`, currency `USD` |
| `08-feed-run-1.json` | feed | source `supplier-feed`, items: `{id:"A-100", title:"Burr grinder restock", price:500, url:"https://example.com/a-100", updated_at:"2026-12-12T08:00:00Z"}`, `{id:"A-101", title:"Pour-over kettle bundle", price:300, url:"https://example.com/a-101", updated_at:"2026-12-12T08:10:00Z"}` |
| `09-feed-run-2.json` | feed | source `supplier-feed`, items: the two above plus `{id:"A-102", title:"Cold brew tower", price:700, url:"https://example.com/a-102", updated_at:"2026-12-12T09:00:00Z"}` |
| `10-feed-run-2-again.json` | feed | byte-identical payload to `09` |
| `11-approval-approve.json` | approval | source `ops`, payload `{"approval_id": "$APPROVAL_2", "decision": "approve"}` |
| `12-approval-reject.json` | approval | source `ops`, payload `{"approval_id": "$APPROVAL_4", "decision": "reject"}` |
| `13-report.json` | report | source `ops`, payload `{}` |
| `14-invalid-type.json` | `newsletter` | source `ops`, payload `{"x":1}` |

`"$APPROVAL_2"` / `"$APPROVAL_4"` are literal placeholders; `verify.py` and `demo.sh` replace them with the `approval_id` returned by event 2 / event 4.

- [ ] **Step 1:** Write `scripts/verify.py` skeleton with the `Harness` class, `check`/`flush`, `--self-test` (start harness, `h.api("GET","/rest/workflows")`, stop), `--check-samples` (all 14 files parse, have `type` and `payload`, and no email outside `@example.com`/`.example`), empty `SCENARIOS = {}`, and `scripts/verify.sh`; add `.gitignore` with `.worktrees/`.
- [ ] **Step 2:** Write the 14 sample-event files exactly as pinned in the table.
- [ ] **Step 3:** Run `python3 scripts/verify.py --check-samples` → exit 0. Run `python3 scripts/verify.py --self-test` → prints `harness ok` and exit 0.
- [ ] **Step 4:** Commit (`test: add n8n harness skeleton and sample events`).

### Task B2: Sub 1 `sub-lead-order-router.demo.json` + `subs` scenario lead/order checks

**Files:**
- Create: `workflows/sub-lead-order-router.demo.json`
- Modify: `scripts/verify.py` (register scenario `subs` that imports + activates all sub workflows and drivers; for this task only the lead/order checks exist)

**Interfaces:**
- Trigger node `When Executed by Another Workflow` (executeWorkflowTrigger 1.3, `inputSource: "passthrough"`).
- `Kind?` (if 2.4, string `={{ $json.type }}` equals `order`): output 0 true → `Order: Validate`; output 1 false → `Lead: Validate`.
- `Lead: Validate` (code) → `Lead: Dedup, Score & Route` (code) → `Return Result` (code: `return $input.all();`).
- `Order: Validate` (code) → `Order: Dedup & Route` (code) → `Return Result`.
- Sub reads the event payload from `$json.payload` and envelope fields (`event_id`, `type`, `trace`) from `$json`. Every sub result is one item: `{ok:true, event_id, type, decision, data, approval (only when queued), approval_update (only when decided), stats_delta, trace}`.
- Rule source (copy, adjust gate names): WF1 demo Code nodes `Validate & Normalize` and `Dedup + Score & Route`. Dedup store: `$getWorkflowStaticData('global').seenLeads` (`email → ms`) for leads (24 h), `.seenOrders` (`order_id → true`) for orders.
- `Lead: Validate` emits `{valid, errors, lead, trace}` with trace gate `lead.validate` (ok = `errors.length === 0`, note = errors joined or `email valid, payload normalized`). Errors: `invalid_email`, `missing_message_or_name` (same tests as WF1 demo).
- `Order: Validate` emits `{valid, errors, order, trace}` with gate `order.validate`. Errors: `missing_order_id` (no non-empty `order_id`), `empty_items` (`!Array.isArray(items) || items.length === 0`), `invalid_total` (`typeof total !== 'number' || !isFinite(total) || total <= 0`).
- Lead outcomes (gates `lead.dedup` then, when not duplicate, `lead.score_route`; notes as in WF1 demo):

| condition | decision | `data` | `approval` | `stats_delta` | last gate |
|---|---|---|---|---|---|
| invalid | `rejected` | `{lead_id, errors}` | — | `{leads_seen:1, leads_invalid:1}` | `lead.validate` ok:false |
| duplicate <24h | `duplicate` | `{lead_id, action:'update_last_seen_only', email}` | — | `{leads_seen:1, leads_duplicate:1}` | `lead.dedup` ok:false |
| hot | `accepted` | `{lead_id, route:'hot', action:'notify_sales', summary}` | — | `{leads_seen:1, leads_hot:1}` | `lead.score_route` |
| warm | `draft_queued` | `{lead_id, route:'warm', action:'auto_reply', summary}` | `{approval_id:'ap_…', kind:'draft_reply', to:lead.email, subject:'Thanks for reaching out', body, status:'pending', event_id}` | `{leads_seen:1, leads_warm:1, approvals_queued:1}` | `lead.score_route` |
| spam | `logged` | `{lead_id, route:'spam', action:'log_only'}` | — | `{leads_seen:1, leads_spam:1}` | `lead.score_route` |

- Order outcomes (gates `order.dedup`, `order.route`):

| condition | decision | `data` | `stats_delta` | last gate |
|---|---|---|---|---|
| invalid | `rejected` | `{order_id, errors}` | `{orders_seen:1, orders_invalid:1}` | `order.validate` ok:false |
| duplicate | `duplicate` | `{order_id, action:'ignore'}` | `{orders_seen:1, orders_duplicate:1}` | `order.dedup` ok:false |
| total >= 500 | `flagged` | `{order_id, action:'notify_ops', total}` | `{orders_seen:1, orders_high_value:1}` | `order.route` |
| else | `accepted` | `{order_id, action:'auto_fulfill', total}` | `{orders_seen:1, orders_accepted:1}` | `order.route` |

- [ ] **Step 1:** In `scripts/verify.py` add scenario `subs`: start harness; import + activate the four sub files (`sub-lead-order-router.demo.json`, `sub-inbox-triage.demo.json`, `sub-feed-monitor.demo.json`, `sub-report-approval.demo.json` — missing files may be skipped until later tasks add them); create drivers `lead-order`, `inbox`, `feed`, `report` with `h.make_driver`; then call the check functions; this task adds `checks_lead_order(h)`.
- [ ] **Step 2:** Write the assertions for `checks_lead_order(h)` as code (envelope = loaded sample event with `event_id`, `source`, `received_at`, `trace: []` added):

```python
status, r = h.post_webhook("/webhook/driver-lead-order", env(sample("01-lead-hot.json")))
check(status == 200 and r["decision"] == "accepted", "lead hot accepted")
check(r["data"]["route"] == "hot" and r["data"]["action"] == "notify_sales", "lead hot route/action")
check(r["stats_delta"] == {"leads_seen": 1, "leads_hot": 1}, "lead hot stats")
check([g["gate"] for g in r["trace"]][-2:] == ["lead.dedup", "lead.score_route"], "lead hot gates")

_, w = h.post_webhook("/webhook/driver-lead-order", env(sample("02-lead-warm.json")))
check(w["decision"] == "draft_queued" and w["data"]["route"] == "warm", "lead warm queued")
check(w["approval"]["kind"] == "draft_reply" and w["approval"]["to"] == "taylor.morgan@example.com", "warm approval")
check(w["approval"]["status"] == "pending" and w["approval"]["subject"], "warm approval pending+subject")
check(w["stats_delta"] == {"leads_seen": 1, "leads_warm": 1, "approvals_queued": 1}, "lead warm stats")

_, d = h.post_webhook("/webhook/driver-lead-order", env(sample("03-lead-duplicate.json")))
check(d["decision"] == "duplicate" and d["data"]["action"] == "update_last_seen_only", "lead duplicate")
check(d["trace"][-1]["gate"] == "lead.dedup" and d["trace"][-1]["ok"] is False, "duplicate stops at dedup")
check(d["stats_delta"] == {"leads_seen": 1, "leads_duplicate": 1}, "lead duplicate stats")

_, bad = h.post_webhook("/webhook/driver-lead-order",
    env({"type": "lead", "source": "test", "payload": {"name": "Broken Lead", "email": "not-an-email", "message": "x"}}))
check(bad["decision"] == "rejected" and bad["data"]["errors"] == ["invalid_email"], "lead invalid email")
check(bad["trace"][-1]["gate"] == "lead.validate" and bad["trace"][-1]["ok"] is False, "lead invalid stops at validate")

_, n = h.post_webhook("/webhook/driver-lead-order", env(sample("06-order-normal.json")))
check(n["decision"] == "accepted" and n["data"]["action"] == "auto_fulfill" and n["data"]["total"] == 70, "order normal")
check(n["stats_delta"] == {"orders_seen": 1, "orders_accepted": 1}, "order normal stats")
check([g["gate"] for g in n["trace"]][-2:] == ["order.dedup", "order.route"], "order normal gates")

_, hv = h.post_webhook("/webhook/driver-lead-order", env(sample("07-order-high-value.json")))
check(hv["decision"] == "flagged" and hv["data"]["action"] == "notify_ops" and hv["data"]["total"] == 780, "order high value")
check(hv["stats_delta"] == {"orders_seen": 1, "orders_high_value": 1}, "order high value stats")

_, od = h.post_webhook("/webhook/driver-lead-order", env(sample("06-order-normal.json")))
check(od["decision"] == "duplicate" and od["data"]["action"] == "ignore", "order duplicate")
check(od["trace"][-1]["gate"] == "order.dedup" and od["trace"][-1]["ok"] is False, "order duplicate stops at dedup")
check(od["stats_delta"] == {"orders_seen": 1, "orders_duplicate": 1}, "order duplicate stats")

for payload, err in [
    ({"order_id": "ORD-9", "items": [{"sku": "X", "qty": 1, "price": 1}], "total": "780"}, "invalid_total"),
    ({"order_id": "ORD-10", "items": [], "total": 10}, "empty_items"),
    ({"items": [{"sku": "X", "qty": 1, "price": 1}], "total": 10}, "missing_order_id"),
]:
    _, o = h.post_webhook("/webhook/driver-lead-order", env({"type": "order", "source": "test", "payload": payload}))
    check(o["decision"] == "rejected" and o["data"]["errors"] == [err], f"order invalid {err}")
    check(o["trace"][-1]["gate"] == "order.validate" and o["trace"][-1]["ok"] is False, f"order invalid stops {err}")
```

(`env(payload)` = build the envelope `{event_id:"evt_test", type, source, received_at:"2026-12-15T00:00:00Z", payload, trace:[]}`; `sample(name)` = `json.load` of `sample-events/<name>`.) `checks_lead_order` runs before any other test in the `subs` scenario and uses unique emails/order ids so later tests do not collide.

- [ ] **Step 3:** Run `bash scripts/verify.sh --scenario subs` → fails (file `sub-lead-order-router.demo.json` missing).
- [ ] **Step 4:** Write `workflows/sub-lead-order-router.demo.json` implementing the node list, gates, tables and notes above. Lead scoring/dedup logic is copied from WF1 demo; validation emits `lead` with `lead_id` like WF1 demo.
- [ ] **Step 5:** Run `bash scripts/verify.sh --scenario subs` → all `PASS`, exit 0.
- [ ] **Step 6:** Commit (`feat: add lead/order router sub-workflow with driver checks`).

### Task B3: Sub 2 `sub-inbox-triage.demo.json` + `checks_inbox`

**Files:**
- Create: `workflows/sub-inbox-triage.demo.json`
- Modify: `scripts/verify.py` (`checks_inbox(h)` added to scenario `subs`)

**Interfaces:**
- Trigger → `Triage: Normalize` (code, gate `triage.normalize`, note `cleaned subject/body`) → `Triage: Classify` (code, gates `triage.classify` note `intent=<intent> urgency=<urgency>` and `triage.route` note `route -> <intent>`; rules copied from WF2 demo: spam → billing → lead → support, else other; `suggested_reply` template per intent as in WF2 demo) → `Triage: Route` (switch 3 object format; rules spam, lead, support, billing; fallback other) → branch code nodes `Result: Spam`, `Result: Lead`, `Result: Support`, `Result: Billing`, `Result: Other` → `Return Result` (code, all 5 converge).
- Payload fields: `from`, `subject`, `body`. `message_id` = `msg_${Date.now()}`. Each result carries the full trace (envelope trace + `triage.normalize`, `triage.classify`, `triage.route`, then `triage.result` note `gate=result intent=<intent>`). All four trace gates are ok:true.

| intent | decision | `data` | `approval` | `stats_delta` |
|---|---|---|---|---|
| spam | `logged` | `{message_id, action:'log_only', intent:'spam', summary}` | — | `{messages_seen:1, messages_spam:1}` |
| other | `logged` | `{message_id, action:'log_only', intent:'other', summary}` | — | `{messages_seen:1, messages_other:1}` |
| lead | `draft_queued` | `{message_id, action:'create_draft_and_notify', intent:'lead', urgency, summary}` | `{approval_id, kind:'draft_reply', to:from, subject:'Re: <subject>', body:suggested_reply, status:'pending', event_id}` | `{messages_seen:1, messages_lead:1, approvals_queued:1}` |
| support | `draft_queued` | `{message_id, action:'create_draft_and_task', intent:'support', urgency, summary}` | same shape | `{messages_seen:1, messages_support:1, approvals_queued:1}` |
| billing | `draft_queued` | `{message_id, action:'create_draft_and_task', intent:'billing', urgency, summary}` | same shape | `{messages_seen:1, messages_billing:1, approvals_queued:1}` |

- [ ] **Step 1:** Add `checks_inbox(h)` (calls after `checks_lead_order`): post `04-message-support.json` via driver `inbox` → `decision == "draft_queued"`, `data.action == "create_draft_and_task"`, `data.intent == "support"`, `data.urgency == "high"`, `approval.to == "customer@example.com"`, `approval.subject == "Re: Cannot access my account"`, `approval.body` non-empty, stats `{messages_seen:1, messages_support:1, approvals_queued:1}`, gates `["triage.normalize","triage.classify","triage.route","triage.result"]` present in order. Post `05-message-spam.json` → `decision == "logged"`, `data.action == "log_only"`, `data.intent == "spam"`, stats `{messages_seen:1, messages_spam:1}`, no `approval` key. Post lead message `{from:"prospect@example.com", subject:"Need automation for our sales leads", body:"Hi, we get leads from Facebook and our website but response is slow. Can you help us route leads to HubSpot and notify our sales team on Slack? We'd like to start this week."}` → `data.intent == "lead"`, `data.action == "create_draft_and_notify"`, `data.urgency == "high"`, approval present. Post billing message `{from:"billing@example.com", subject:"Invoice question", body:"I was charged twice this month, please refund the duplicate payment."}` → `data.intent == "billing"`, `data.action == "create_draft_and_task"`, approval present. Post other message `{from:"hi@example.com", subject:"Hello there", body:"Just saying hi."}` → `decision == "logged"`, `data.intent == "other"`, stats `{messages_seen:1, messages_other:1}`.
- [ ] **Step 2:** Run `bash scripts/verify.sh --scenario subs` → fails (missing workflow file).
- [ ] **Step 3:** Write `workflows/sub-inbox-triage.demo.json` per the interface and table.
- [ ] **Step 4:** Run `bash scripts/verify.sh --scenario subs` → all pass, exit 0.
- [ ] **Step 5:** Commit (`feat: add inbox triage sub-workflow with checks`).

### Task B4: Sub 3 `sub-feed-monitor.demo.json` + `checks_feed`

**Files:**
- Create: `workflows/sub-feed-monitor.demo.json`
- Modify: `scripts/verify.py` (`checks_feed(h)` added to scenario `subs`)

**Interfaces:**
- Trigger → `Feed: Normalize` (code; gate `feed.normalize` note `<total> items normalized, key=id`) → `Feed: Dedup` (code; stores `seenFeed` in static data; key `String(item.id || item.url || item.title)`; sets seen during the loop; gate `feed.dedup` note `key:NEW|DUPLICATE` comma-joined; gate `feed.result` note `${new_count} new item(s) -> alert` when `new_count > 0`, else `all items DUPLICATE -> no alert`) → `Has New Items?` (if 2.4 object format, `={{$json.new_count}}` number `gt` 0) → true: `Result: New Items`, false: `Result: No Changes` → `Return Result` (code, both converge).
- `Result: New Items`: decision `new_items`, `data = {source, new_count, new_items, summary}` where `summary = "${new_count} new / ${total} total"` and each `new_items` element is `{key, title, price, url, updated_at, source}` (WF3 demo shape), stats `{feed_runs:1, feed_items_new:new_count}`.
- `Result: No Changes`: decision `no_changes`, `data = {source, new_count:0, summary}`, stats `{feed_runs:1}`.

- [ ] **Step 1:** Add `checks_feed(h)` (runs after `checks_inbox`): 
  - `08-feed-run-1.json` → `decision=="new_items"`, `data["new_count"]==2`, `data["summary"]=="2 new / 2 total"`, stats `{feed_runs:1, feed_items_new:2}`, `trace[-2]["gate"]=="feed.result"`;
  - `09-feed-run-2.json` → `new_count==1`, `summary=="1 new / 3 total"`, stats `{feed_runs:1, feed_items_new:1}`;
  - `10-feed-run-2-again.json` → `decision=="no_changes"`, `data["new_count"]==0`, stats `{feed_runs:1}`, and the `feed.result` trace entry's note equals `"all items DUPLICATE -> no alert"`;
  - same-run duplicate: payload `{type:"feed", source:"test", payload:{source:"test", items:[{id:"Z-1", title:"Twin", price:1, url:"https://example.com/z"}, {id:"Z-1", title:"Twin", price:1, url:"https://example.com/z"}]}}` → `decision=="new_items"`, `data["new_count"]==1`, `feed.dedup` note `"Z-1:NEW, Z-1:DUPLICATE"`; the gate entry is found by `next(g for g in r["trace"] if g["gate"]=="feed.dedup")`;
  - url-only key: payload item `{url:"https://example.com/only-url", title:"No id"}` sent twice in separate calls → first `new_count==1`, second `new_count==0`.
- [ ] **Step 2:** Run `bash scripts/verify.sh --scenario subs` → fails (missing workflow file).
- [ ] **Step 3:** Write `workflows/sub-feed-monitor.demo.json` per the interface.
- [ ] **Step 4:** Run `bash scripts/verify.sh --scenario subs` → all pass, exit 0.
- [ ] **Step 5:** Commit (`feat: add feed monitor sub-workflow with checks`).

### Task B5: Sub 4 `sub-report-approval.demo.json` + `checks_report_approval`

**Files:**
- Create: `workflows/sub-report-approval.demo.json`
- Modify: `scripts/verify.py` (`checks_report_approval(h)` added to scenario `subs`)

**Interfaces:**
- Trigger → `Kind?` (if 2.4, `={{ $json.type }}` string equals `approval`) → true: `Approval: Decide` (code, gate `approval.decide`), false: `Report: Build` (code, gate `report.build`) → `Return Result` (code, both converge).
- Reads `$json.payload` and `$json.snapshot` (default `{stats:{}, approvals:{}}`).

Approval decision table (payload `{approval_id, decision}`):

| case | decision | `data` | `approval_update` | `stats_delta` |
|---|---|---|---|---|
| no approval with that id | `not_found` | `{approval_id, errors:['unknown_approval']}` | — | `{}` |
| `decision` not `approve`/`reject` | `invalid_decision` | `{approval_id, errors:['invalid_decision']}` | — | `{}` |
| existing, `status != 'pending'` | `already_decided` | `{approval_id, status}` | — | `{}` |
| `approve`, pending | `approved_simulated` | `{approval_id, status:'approved', sent:false, would_send:{to, subject, body_preview}, note:'demo mode: no email is sent'}` (`body_preview` = first 120 chars of body) | `{approval_id, status:'approved'}` | `{approvals_approved:1}` |
| `reject`, pending | `rejected` | `{approval_id, status:'rejected'}` | `{approval_id, status:'rejected'}` | `{approvals_rejected:1}` |

Precedence: unknown id → `not_found`; invalid decision value → `invalid_decision`; then decided status → `already_decided`.

Report (type `report`): `report = {generated_at, events_processed, stats, approvals: {queued, pending, approved, rejected, pending_ids}, summary_lines}` where `events_processed = snapshot.stats.events_processed ?? 0`, `queued/pending/approved/rejected` are counts over `Object.values(snapshot.approvals)` by `status`, `pending_ids` = ids with status `pending`, `stats = snapshot.stats`. `data = {report, summary_text}` with `summary_text = summary_lines.join("\n")`, `summary_lines` a non-empty list of strings. Decision `report_ready`.

- [ ] **Step 1:** Add `checks_report_approval(h)`: build a snapshot fixture:
  `snap = {"stats": {"events_processed": 7, "leads_seen": 2, "approvals_queued": 2}, "approvals": {"ap_a": {"approval_id":"ap_a","status":"pending","to":"a@example.com","subject":"S1","body":"Hello A"}, "ap_b": {"approval_id":"ap_b","status":"pending","to":"b@example.com","subject":"S2","body":"B"*200}, "ap_c": {"approval_id":"ap_c","status":"rejected","to":"c@example.com","subject":"S3","body":"C"}}}`
  Send to driver `report` envelopes `{event_id, type:"approval", payload:{approval_id:"ap_a", decision:"approve"}, snapshot: snap, trace:[]}` etc.:
  - approve `ap_a` → decision `approved_simulated`, `data["sent"] is False`, `data["status"]=="approved"`, `data["would_send"]["to"]=="a@example.com"`, `len(data["would_send"]["body_preview"])==120` for `ap_b` case, `approval_update=={"approval_id":"ap_a","status":"approved"}`, `stats_delta=={"approvals_approved":1}`, trace last gate `approval.decide`;
  - approve `ap_a` again with the *updated* snapshot (ap_a status approved) → `already_decided`, no `approval_update`, `stats_delta == {}`;
  - reject `ap_b` using pending snapshot → decision `rejected`, `approval_update {"approval_id":"ap_b","status":"rejected"}`, `stats_delta {"approvals_rejected":1}`;
  - `ap_zzz` → `not_found` + `data["errors"]==["unknown_approval"]`, `stats_delta=={}`;
  - `ap_a` with decision `"maybe"` → `invalid_decision`, `data["errors"]==["invalid_decision"]`;
  - report envelope `{type:"report", payload:{}, snapshot: snap}` → `decision=="report_ready"`, `data["report"]["events_processed"]==7`, `data["report"]["stats"]["leads_seen"]==2`, `data["report"]["approvals"]=={"queued":3,"pending":2,"approved":0,"rejected":1,"pending_ids":["ap_a","ap_b"]}` (sort `pending_ids` before comparing), `summary_lines` non-empty, `data["summary_text"]` a str containing `"\n"` or at least non-empty, stats_delta `{}`.
- [ ] **Step 2:** Run `bash scripts/verify.sh --scenario subs` → fails (missing workflow file).
- [ ] **Step 3:** Write `workflows/sub-report-approval.demo.json` per the interface.
- [ ] **Step 4:** Run `bash scripts/verify.sh --scenario subs` → all pass, exit 0.
- [ ] **Step 5:** Commit (`feat: add report/approval sub-workflow with checks`).

### Task B6: Parent orchestrator + error handler + `parent` scenario (AC-1…AC-5)

**Files:**
- Create: `workflows/store-ops-orchestrator.demo.json`, `workflows/error-handler.demo.json`
- Modify: `scripts/verify.py` (scenario `parent`)

**Interfaces:**
- Parent nodes (names pinned; `Aggregate & Record` receives all four Execute nodes):
  - `Webhook` (webhook 2, POST, path `store-ops`, `responseMode: "responseNode"`, `webhookId` any unique string)
  - `Intake & Normalize` (code): reads body `$json.body ?? $json`; allowed types `lead|message|order|feed|approval|report`; emits `{valid, errors, event_id, type, source, received_at, payload, trace}` where `event_id = "evt_<Date.now()>_<6 rand>"`, `source = body.source || 'unknown'`, `payload = body.payload ?? {}`, trace = `[ {gate:'intake', ok: valid, note: valid ? "accepted type=<type> source=<source>" : "unknown type=<type or (none)>"} ]`, `errors = valid ? [] : ['unknown_type']`.
  - `Route by Event Type` (switch 3 object format; rules in order `lead`, `order`, `message`, `feed`, `approval`, `report`, each `outputKey` same word; `options:{fallbackOutput:'extra'}`). Connections by output index: 0 lead → `Execute: Lead & Order Router`; 1 order → `Execute: Lead & Order Router`; 2 message → `Execute: Inbox Triage`; 3 feed → `Execute: Feed Monitor`; 4 approval → `Attach Store Snapshot`; 5 report → `Attach Store Snapshot`; 6 fallback → `Respond 422 Invalid`.
  - `Attach Store Snapshot` (code): reads parent static data (`$getWorkflowStaticData('global')`), returns `{...$json, snapshot: {stats: store.stats || {}, approvals: store.approvals || {}}}` → `Execute: Report & Approval`.
  - `Execute: Lead & Order Router`, `Execute: Inbox Triage`, `Execute: Feed Monitor`, `Execute: Report & Approval` (executeWorkflow 1.4; `workflowId` filled by links when importing).
  - `Aggregate & Record` (code): `store = $getWorkflowStaticData('global')`, `store.stats ||= {}`, `store.approvals ||= {}`; sub result `s = $input.first().json`; add each `stats_delta` key to `store.stats`; `store.stats.events_processed = (store.stats.events_processed || 0) + 1`; if `s.approval` → `store.approvals[s.approval.approval_id] = s.approval`; if `s.approval_update` → set that approval's `status`; returns `{ok:true, event_id:s.event_id, type:s.type, decision:s.decision, data:s.data, approval_id: s.approval ? s.approval.approval_id : null, report: s.decision === 'report_ready' ? s.data.report : null, trace: [...(s.trace||[]), {gate:'aggregate', ok:true, note:'stats updated'}]}`.
  - `Respond 200` (respondToWebhook 1.5, `respondWith:"json"`, `responseBody:"={{ $json }}"`).
  - `Respond 422 Invalid` (respondToWebhook 1.5, `respondWith:"json"`, `responseBody:"={{ {ok:false, status:'invalid', type:$json.type, errors:$json.errors, trace:$json.trace} }}"`, `options:{responseCode:422}`).
- `error-handler.demo.json`: `Error Trigger` (errorTrigger) → `Format Error` (code returning `{timestamp, workflow, execution_id, node, error}` like the old repo demo handlers).
- Scenario `parent`: fresh harness; import + activate the 4 subs; import parent with links `{"Execute: Lead & Order Router": (sub1_id, sub1_name), "Execute: Inbox Triage": (sub2_id, ...), "Execute: Feed Monitor": (sub3_id, ...), "Execute: Report & Approval": (sub4_id, ...)}`; activate parent; import + activate error handler; then run checks.

- [ ] **Step 1:** Write scenario `parent` with these assertions (event order = files 01…14; helpers `send(name, subs=None) -> (status, body)` and `approval_ids` dict updated from events 2 and 4; events 11/12 replace `"$APPROVAL_2"`/`"$APPROVAL_4"` with the captured ids):

```python
EXPECT = {
 "01-lead-hot.json": ("lead", "accepted"),
 "02-lead-warm.json": ("lead", "draft_queued"),
 "03-lead-duplicate.json": ("lead", "duplicate"),
 "04-message-support.json": ("message", "draft_queued"),
 "05-message-spam.json": ("message", "logged"),
 "06-order-normal.json": ("order", "accepted"),
 "07-order-high-value.json": ("order", "flagged"),
 "08-feed-run-1.json": ("feed", "new_items"),
 "09-feed-run-2.json": ("feed", "new_items"),
 "10-feed-run-2-again.json": ("feed", "no_changes"),
 "11-approval-approve.json": ("approval", "approved_simulated"),
 "12-approval-reject.json": ("approval", "rejected"),
 "13-report.json": ("report", "report_ready"),
}
# each: status == 200, body["ok"] is True, body["type"] == type, body["decision"] == decision,
# trace[0]["gate"] == "intake" and trace[-1]["gate"] == "aggregate" and trace[-1]["ok"] is True
# specific assertions:
check(r01["data"]["route"] == "hot" and r01["data"]["action"] == "notify_sales", "event1 hot route")
check(r02["approval"]["kind"] == "draft_reply" and isinstance(r02["approval_id"], str) and r02["approval_id"].startswith("ap_"), "event2 approval queued")
check([g["gate"] for g in r03["trace"]][-2:] == ["lead.dedup", "aggregate"] and r03["trace"][-2]["ok"] is False, "event3 stops at lead.dedup")
check(r04["data"]["intent"] == "support" and r04["data"]["action"] == "create_draft_and_task" and r04["data"]["urgency"] == "high", "event4 support triage")
check(r05["data"]["action"] == "log_only" and r05["data"]["intent"] == "spam", "event5 spam")
check(r06["data"]["action"] == "auto_fulfill" and r07["data"]["action"] == "notify_ops", "events 6-7 order routes")
check(r08["data"]["new_count"] == 2 and r09["data"]["new_count"] == 1 and r10["data"]["new_count"] == 0, "events 8-10 feed counts")
check(any(g["gate"] == "feed.result" and g["note"] == "all items DUPLICATE -> no alert" for g in r10["trace"]), "event10 feed.result note")
check(r11["data"]["sent"] is False and r11["data"]["status"] == "approved", "event11 approved simulated only")
check(r12["data"]["status"] == "rejected", "event12 rejected")
rep = r13["report"]
check(rep == r13["data"]["report"], "event13 report mirrors data.report")
check(rep["events_processed"] == 12, "report events_processed 12")
check(rep["stats"]["leads_seen"] == 3 and rep["stats"]["leads_hot"] == 1 and rep["stats"]["leads_warm"] == 1 and rep["stats"]["leads_duplicate"] == 1, "report lead stats")
check(rep["stats"]["messages_seen"] == 2 and rep["stats"]["messages_support"] == 1 and rep["stats"]["messages_spam"] == 1, "report message stats")
check(rep["stats"]["orders_seen"] == 2 and rep["stats"]["orders_accepted"] == 1 and rep["stats"]["orders_high_value"] == 1, "report order stats")
check(rep["stats"]["feed_runs"] == 3 and rep["stats"]["feed_items_new"] == 3, "report feed stats")
check(rep["stats"]["approvals_queued"] == 2 and rep["stats"]["approvals_approved"] == 1 and rep["stats"]["approvals_rejected"] == 1, "report approval stats")
check(rep["approvals"]["pending"] == 0 and sorted(rep["approvals"]["pending_ids"]) == [], "report pending 0")
# event 14
s14, b14 = send("14-invalid-type.json")
check(s14 == 422 and b14["ok"] is False and b14["status"] == "invalid" and b14["errors"] == ["unknown_type"], "event14 422 invalid")
check(b14["trace"][0]["gate"] == "intake" and b14["trace"][0]["ok"] is False, "event14 intake trace")
# AC-5 repeat pass in the same instance: resend 01, 06, 10 then 13
check(send("01-lead-hot.json")[1]["decision"] == "duplicate", "repeat 01 duplicate")
check(send("06-order-normal.json")[1]["decision"] == "duplicate", "repeat 06 duplicate")
check(send("10-feed-run-2-again.json")[1]["decision"] == "no_changes", "repeat 10 no_changes")
rp = send("13-report.json")[1]["report"]["stats"]
check((rp["leads_seen"], rp["leads_duplicate"], rp["orders_seen"], rp["orders_duplicate"], rp["feed_runs"], rp["feed_items_new"]) == (4, 2, 3, 1, 4, 3), "repeat report totals")
```

  Also `check(event_ids are unique across the 13 events)` and `check(all(trace has at least intake + aggregate))`.
- [ ] **Step 2:** Run `bash scripts/verify.sh --scenario parent` → fails (missing parent workflow file).
- [ ] **Step 3:** Write `workflows/store-ops-orchestrator.demo.json` and `workflows/error-handler.demo.json`, then run → all pass, exit 0.
- [ ] **Step 4:** Run `bash scripts/verify.sh` (both scenarios) → exit 0.
- [ ] **Step 5:** Commit (`feat: add store ops orchestrator parent, error handler, and parent scenario`).

### Task B7: README, diagram, `scripts/demo.sh`

**Files:**
- Create: `README.md` (replace placeholder), `docs/workflow-diagram.png`, `scripts/demo.sh`, `scripts/make-diagram.py`

- [ ] **Step 1:** `scripts/demo.sh`: bash, `BASE_URL="${1:-http://localhost:5678/webhook/store-ops}"`; iterates `sample-events/*.json` in filename order; posts with `curl -sS -X POST`; captures each response to a temp file; for 11/12 substitutes `"$APPROVAL_2"`/`"$APPROVAL_4"` with the `approval_id` captured from responses of 02/04 using a `python3 -c` one-liner; prints one line per event `NN-name -> HTTP <code> <decision> (<summary>)` where summary is `data.action` / `data.route` / `report.events_processed` when present.
- [ ] **Step 2:** `scripts/make-diagram.py` (Pillow only): draws the parent box with 4 sub boxes and arrows (intake → switch → 4 subs → aggregate → respond), sub boxes listing their gates; output `docs/workflow-diagram.png` (≥1000 px wide, readable). Run it and check the file exists and opens.
- [ ] **Step 3:** `README.md` sections: title + one-paragraph what; demo GIF (`![Demo](docs/demo.gif)`) — the GIF is produced in B8, reference it now; the event table (copy from spec); quick start (docker run `n8nio/n8n:3.5.6`, setup owner, import order: four subs → activate them → import parent → link the four Execute nodes to the subs by name → activate parent → run `./scripts/demo.sh`); diagram (`![Workflow diagram](docs/workflow-diagram.png)`); state model and limits (static data, resets when volume/container recreated, concurrent executions race); production swap points; optional LLM note; repo layout; `scripts/verify.sh` usage. No claim without a node.
- [ ] **Step 4:** Run verification that the README links exist (`test -f docs/workflow-diagram.png`, `test -f docs/demo.gif` may be missing until B8 → note it and re-check in B8), and run `./scripts/demo.sh` against a live harness container if available; otherwise record manual run output for PR body in B8.
- [ ] **Step 5:** Commit (`docs: add README, diagram, demo script`).

### Task B8: Recorder `scripts/record-demo.mjs` + `docs/demo.gif`

**Files:**
- Create: `scripts/record-demo.mjs`, `docs/demo.gif`

**Interfaces:**
- Node ESM script; resolves Playwright via `process.env.PLAYWRIGHT_MODULE` (set to `/home/ngduyd/Downloads/a2t`) using `createRequire`, falling back to normal resolution; uses `child_process.spawnSync` for docker and `fetch` for REST/webhook (Node 18+).
- Self-contained flow: start fresh container `n8n-recorder` from `N8N_IMAGE` (default `n8nio/n8n:3.5.6`) with a fresh volume on host port 5678; wait `/rest/settings`; owner setup + login (manual cookie header); import + activate subs; import parent with links; activate parent; open Chromium (headless), log in at `http://localhost:5678` (fill email/password), open the parent workflow URL `/workflow/<parentId>`; for each scenario event: send via `fetch` to `/webhook/store-ops`, get the latest execution id via `GET /rest/executions?filter={"workflowId":"<parentId>"}&limit=1` (or the execution URL from the response if available), navigate to `/workflow/<parentId>/executions/<execId>`, wait for the canvas to settle, inject a caption banner (`div#demo-caption`, fixed bottom, dark background, white 22px text, e.g. `01 lead (hot) → accepted · notify_sales`) and screenshot `frame_%03d.png`; hold each frame with duplicated screenshots for reading time (≥ 2 s per key result); tear down container.
- Encode GIF with `ffmpeg` (available at `/usr/sbin/ffmpeg`): palettegen/paletteuse from the PNG frames at 8 fps, scaled to 1100 px wide; write `docs/demo.gif`; assert size ≤ 5 MB (print size; if over, reduce width/fps in the script and re-run).
- Scenario frames for the new repo: 01 hot lead, 04 support message, 07 high-value order, 10 feed no-changes, 11 approval approve, 13 report (six key results; skip the remaining events or show only canvas state after them). Total GIF 30–45 s.

- [ ] **Step 1:** Write `scripts/record-demo.mjs` and run it (`node scripts/record-demo.mjs`) → produces `docs/demo.gif`, prints frame count and size; inspect 4–6 frames of the GIF (extract via Pillow) to confirm the n8n canvas and readable captions are visible.
- [ ] **Step 2:** Run `python3 scripts/verify.py --scenario parent` once more → exit 0 (workflows unchanged).
- [ ] **Step 3:** Commit (`docs: add n8n UI demo recorder and demo GIF`).
- [ ] **Step 4:** Update the implementation PR body (checkboxes, verification outputs, decided items).

## Part C — old repo GIF re-records (after B8)

### Task C1: `scripts/record-demo.mjs` + `docs/demo.gif` in WF1, WF2, WF3

- [ ] **Step 1:** For each old repo worktree (`fix/wf1-conditions-dedup`, `fix/wf2-switch-format`, `fix/wf3-if-report`): copy `scripts/record-demo.mjs` from the new repo, adapt the top scenario table:
  - WF1: events = hot, duplicate, invalid (each response decision: accepted hot / duplicate / rejected invalid); captions; same docker/import flow with `lead-capture-router.demo.json`.
  - WF2: lead, support, spam; captions with decision + action.
  - WF3: feed-run-1 (2 new), feed-run-2 (1 new), feed-run-2 again (no_changes).
  - Recorder must work against a workflow with a plain webhook (no sub-workflows to link) — adjust the import/activate step accordingly.
- [ ] **Step 2:** Run each recorder, inspect frames, confirm docs/demo.gif ≤ 5 MB.
- [ ] **Step 3:** Commit + push to the respective fix branch, update the PR bodies.

## Self-review notes

- Spec coverage: spec sections map to tasks — event contract (B1, B6), envelope/result contract (B2–B6), gates (B2–B5 tables), sub 1–4 (B2–B5), parent + aggregation (B6), state (B2–B6), error handling (B6), demo dataset (B1, B6), old repo fixes (A1–A3), demo media (B8, C1), acceptance criteria (B6, B7), repo layout (B1, B7), constraints (Global Constraints).
- Step scan: every step names a file or command with an expected result; no "handle edge cases" placeholders.
- Type consistency: gate names, decision values, stats keys, and node names are the same across tasks and match the spec.
- Review focus: five items each have a named test in B2 (item 2), B4 (item 3), B5 (items 4–5), B6 (item 1).
