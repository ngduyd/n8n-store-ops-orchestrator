#!/usr/bin/env python3
import argparse
import http.cookiejar
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

IMAGE_DEFAULT = "n8nio/n8n:3.5.6"
CONTAINER = "n8n-verify"
PORT = 5678
OWNER_EMAIL = "demo@example.com"
OWNER_PASSWORD = "DemoPass1234"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE_DIR = os.path.join(ROOT, "sample-events")
WORKFLOW_DIR = os.path.join(ROOT, "workflows")
SAMPLES = [
    "01-lead-hot.json",
    "02-lead-warm.json",
    "03-lead-duplicate.json",
    "04-message-support.json",
    "05-message-spam.json",
    "06-order-normal.json",
    "07-order-high-value.json",
    "08-feed-run-1.json",
    "09-feed-run-2.json",
    "10-feed-run-2-again.json",
    "11-approval-approve.json",
    "12-approval-reject.json",
    "13-report.json",
    "14-invalid-type.json",
]
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

failures = []
total = 0
SCENARIOS = {}


def check(cond, msg):
    global total
    total += 1
    if cond:
        print(f"PASS {msg}")
    else:
        failures.append(msg)
        print(f"FAIL {msg}")


def flush():
    global total, failures
    n, m = total, len(failures)
    print(f"{n} checks, {m} failed")
    total = 0
    failures = []
    return m


def sample(name):
    with open(os.path.join(SAMPLE_DIR, name), encoding="utf-8") as f:
        return json.load(f)


def env(event):
    return {
        "event_id": "evt_test",
        "type": event.get("type"),
        "source": event.get("source", "test"),
        "received_at": "2026-12-15T00:00:00Z",
        "payload": event.get("payload", {}),
        "trace": [],
    }


class Harness:
    def __init__(self, image):
        self.image = image
        self.volume = f"n8n_verify_{os.getpid()}"
        self.base = f"http://localhost:{PORT}"
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def _docker(self, *args):
        return subprocess.run(["docker", *args], capture_output=True, text=True)

    def __enter__(self):
        self._docker("rm", "-f", CONTAINER)
        self._docker("volume", "rm", self.volume)
        run = self._docker(
            "run", "-d", "--rm",
            "--name", CONTAINER,
            "-p", f"{PORT}:5678",
            "-v", f"{self.volume}:/home/node/.n8n",
            "-e", "N8N_DIAGNOSTICS_ENABLED=false",
            "-e", "N8N_PERSONALIZATION_ENABLED=false",
            self.image,
        )
        if run.returncode != 0:
            raise RuntimeError(run.stderr.strip() or run.stdout.strip())
        self._wait_ready()
        self.api("POST", "/rest/owner/setup", {
            "email": OWNER_EMAIL,
            "firstName": "Demo",
            "lastName": "User",
            "password": OWNER_PASSWORD,
        })
        self.api("POST", "/rest/login", {
            "emailOrLdapLoginId": OWNER_EMAIL,
            "password": OWNER_PASSWORD,
        })
        for cookie in self.jar:
            cookie.secure = False
        return self

    def __exit__(self, exc_type, exc, tb):
        self._docker("rm", "-f", CONTAINER)
        self._docker("volume", "rm", self.volume)
        return False

    def _wait_ready(self):
        for _ in range(120):
            try:
                status, raw = self._request("GET", "/rest/settings", timeout=5)
                if status == 200 and '"data"' in raw:
                    return
            except (urllib.error.URLError, OSError):
                pass
            time.sleep(2)
        raise RuntimeError("n8n did not become ready")

    def _request(self, method, path, body=None, timeout=30):
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=timeout) as resp:
                return resp.status, resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", errors="replace")

    def api(self, method, path, body=None):
        status, raw = self._request(method, path, body)
        if status >= 400:
            raise RuntimeError(raw)
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {"raw": raw}

    def post_webhook(self, path, payload):
        for attempt in range(30):
            status, raw = self._request("POST", path, payload, timeout=60)
            if status == 404 and "not registered" in raw and attempt < 29:
                time.sleep(0.5)
                continue
            break
        try:
            parsed = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            parsed = {"raw": raw}
        return status, parsed

    def _create_workflow(self, wf):
        body = {
            "name": wf["name"],
            "nodes": wf.get("nodes", []),
            "connections": wf.get("connections", {}),
            "settings": wf.get("settings", {}),
        }
        data = self.api("POST", "/rest/workflows", body)
        created = data.get("data", data)
        return created["id"], created["versionId"]

    def import_workflow(self, path, links=None):
        with open(path, encoding="utf-8") as f:
            wf = json.load(f)
        if links:
            for node in wf.get("nodes", []):
                target = links.get(node.get("name"))
                if target:
                    sub_id, sub_name = target
                    node.setdefault("parameters", {})["workflowId"] = {
                        "__rl": True,
                        "value": sub_id,
                        "mode": "list",
                        "cachedResultName": sub_name,
                    }
        return self._create_workflow(wf)

    def activate(self, wf_id, version_id):
        self.api("POST", f"/rest/workflows/{wf_id}/activate", {"versionId": version_id})

    def make_driver(self, key, sub_id, sub_name):
        wf = {
            "name": f"driver-{key}",
            "nodes": [
                {
                    "parameters": {
                        "httpMethod": "POST",
                        "path": f"driver-{key}",
                        "responseMode": "responseNode",
                        "options": {},
                    },
                    "id": "d0b6e4a1-0000-4000-8000-000000000001",
                    "name": "Webhook",
                    "type": "n8n-nodes-base.webhook",
                    "typeVersion": 2,
                    "position": [0, 0],
                },
                {
                    "parameters": {
                        "jsCode": "return [{json: $json.body}];",
                    },
                    "id": "d0b6e4a1-0000-4000-8000-000000000004",
                    "name": "Unwrap",
                    "type": "n8n-nodes-base.code",
                    "typeVersion": 2,
                    "position": [220, 0],
                },
                {
                    "parameters": {
                        "workflowId": {
                            "__rl": True,
                            "value": sub_id,
                            "mode": "list",
                            "cachedResultName": sub_name,
                        },
                        "options": {},
                    },
                    "id": "d0b6e4a1-0000-4000-8000-000000000002",
                    "name": "Execute",
                    "type": "n8n-nodes-base.executeWorkflow",
                    "typeVersion": 1.4,
                    "position": [440, 0],
                },
                {
                    "parameters": {
                        "respondWith": "json",
                        "responseBody": "={{ $json }}",
                        "options": {},
                    },
                    "id": "d0b6e4a1-0000-4000-8000-000000000003",
                    "name": "Respond",
                    "type": "n8n-nodes-base.respondToWebhook",
                    "typeVersion": 1.5,
                    "position": [660, 0],
                },
            ],
            "connections": {
                "Webhook": {"main": [[{"node": "Unwrap", "type": "main", "index": 0}]]},
                "Unwrap": {"main": [[{"node": "Execute", "type": "main", "index": 0}]]},
                "Execute": {"main": [[{"node": "Respond", "type": "main", "index": 0}]]},
            },
            "settings": {"executionOrder": "v1"},
        }
        wf_id, version_id = self._create_workflow(wf)
        self.activate(wf_id, version_id)


def run_scenario(name, fn, image):
    with Harness(image) as h:
        fn(h)
        return flush()


def check_samples():
    for name in SAMPLES:
        path = os.path.join(SAMPLE_DIR, name)
        try:
            with open(path, encoding="utf-8") as f:
                event = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            check(False, f"{name} parses as JSON ({e})")
            continue
        check(isinstance(event, dict), f"{name} is a JSON object")
        check(isinstance(event.get("type"), str) and event.get("type") != "", f"{name} has type")
        check(isinstance(event.get("payload"), dict), f"{name} has payload object")
        emails = EMAIL_RE.findall(json.dumps(event))
        bad = [e for e in emails if not (e.lower().endswith("@example.com") or e.lower().endswith(".example"))]
        check(not bad, f"{name} has no non-example emails" + (f" ({bad})" if bad else ""))
    return flush()


def self_test(image):
    with Harness(image) as h:
        data = h.api("GET", "/rest/workflows")
    check(isinstance(data, dict) and "data" in data, "authenticated GET /rest/workflows returns data")
    if flush():
        return 1
    print("harness ok")
    return 0


SUB_FILES = [
    ("sub-lead-order-router.demo.json", "lead-order"),
    ("sub-inbox-triage.demo.json", "inbox"),
    ("sub-feed-monitor.demo.json", "feed"),
    ("sub-report-approval.demo.json", "report"),
]


def checks_lead_order(h):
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


def checks_inbox(h):
    status, s = h.post_webhook("/webhook/driver-inbox", env(sample("04-message-support.json")))
    check(status == 200 and s["decision"] == "draft_queued", "message support draft_queued")
    check(s["data"]["action"] == "create_draft_and_task" and s["data"]["intent"] == "support", "support action/intent")
    check(s["data"]["urgency"] == "high", "support urgency")
    check(s["approval"]["to"] == "customer@example.com", "support approval to")
    check(s["approval"]["subject"] == "Re: Cannot access my account", "support approval subject")
    check(bool(s["approval"].get("body")), "support approval body")
    check(s["stats_delta"] == {"messages_seen": 1, "messages_support": 1, "approvals_queued": 1}, "support stats")
    gates = [g["gate"] for g in s["trace"]]
    want = ["triage.normalize", "triage.classify", "triage.route", "triage.result"]
    positions = [gates.index(g) if g in gates else -1 for g in want]
    check(all(p >= 0 for p in positions) and positions == sorted(positions), "support triage gates in order")

    _, sp = h.post_webhook("/webhook/driver-inbox", env(sample("05-message-spam.json")))
    check(sp["decision"] == "logged" and sp["data"]["action"] == "log_only" and sp["data"]["intent"] == "spam", "message spam logged")
    check(sp["stats_delta"] == {"messages_seen": 1, "messages_spam": 1}, "spam stats")
    check("approval" not in sp, "spam has no approval")

    _, ld = h.post_webhook("/webhook/driver-inbox", env({"type": "message", "source": "test", "payload": {
        "from": "prospect@example.com",
        "subject": "Need automation for our sales leads",
        "body": "Hi, we get leads from Facebook and our website but response is slow. Can you help us route leads to HubSpot and notify our sales team on Slack? We'd like to start this week.",
    }}))
    check(ld["data"]["intent"] == "lead" and ld["data"]["action"] == "create_draft_and_notify", "lead message intent/action")
    check(ld["data"]["urgency"] == "high", "lead message urgency")
    check(isinstance(ld.get("approval"), dict), "lead message approval")

    _, bl = h.post_webhook("/webhook/driver-inbox", env({"type": "message", "source": "test", "payload": {
        "from": "billing@example.com",
        "subject": "Invoice question",
        "body": "I was charged twice this month, please refund the duplicate payment.",
    }}))
    check(bl["data"]["intent"] == "billing" and bl["data"]["action"] == "create_draft_and_task", "billing message intent/action")
    check(isinstance(bl.get("approval"), dict), "billing message approval")

    _, ot = h.post_webhook("/webhook/driver-inbox", env({"type": "message", "source": "test", "payload": {
        "from": "hi@example.com",
        "subject": "Hello there",
        "body": "Just saying hi.",
    }}))
    check(ot["decision"] == "logged" and ot["data"]["intent"] == "other", "other message logged")
    check(ot["stats_delta"] == {"messages_seen": 1, "messages_other": 1}, "other stats")


def checks_feed(h):
    status, r1 = h.post_webhook("/webhook/driver-feed", env(sample("08-feed-run-1.json")))
    check(status == 200 and r1["decision"] == "new_items", "feed run 1 new_items")
    check(r1["data"]["new_count"] == 2 and r1["data"]["summary"] == "2 new / 2 total", "feed run 1 count/summary")
    check(r1["stats_delta"] == {"feed_runs": 1, "feed_items_new": 2}, "feed run 1 stats")
    check(r1["trace"][-1]["gate"] == "feed.result", "feed run 1 last gate feed.result")

    _, r2 = h.post_webhook("/webhook/driver-feed", env(sample("09-feed-run-2.json")))
    check(r2["decision"] == "new_items" and r2["data"]["new_count"] == 1, "feed run 2 new_count")
    check(r2["data"]["summary"] == "1 new / 3 total", "feed run 2 summary")
    check(r2["stats_delta"] == {"feed_runs": 1, "feed_items_new": 1}, "feed run 2 stats")

    _, r3 = h.post_webhook("/webhook/driver-feed", env(sample("10-feed-run-2-again.json")))
    check(r3["decision"] == "no_changes" and r3["data"]["new_count"] == 0, "feed run 2 again no_changes")
    check(r3["stats_delta"] == {"feed_runs": 1}, "feed run 2 again stats")
    result_gate = next(g for g in r3["trace"] if g["gate"] == "feed.result")
    check(result_gate["note"] == "all items DUPLICATE -> no alert", "feed no changes result note")

    _, dup = h.post_webhook("/webhook/driver-feed", env({"type": "feed", "source": "test", "payload": {
        "source": "test",
        "items": [
            {"id": "Z-1", "title": "Twin", "price": 1, "url": "https://example.com/z"},
            {"id": "Z-1", "title": "Twin", "price": 1, "url": "https://example.com/z"},
        ],
    }}))
    check(dup["decision"] == "new_items" and dup["data"]["new_count"] == 1, "feed same-run duplicate new_count")
    dedup_gate = next(g for g in dup["trace"] if g["gate"] == "feed.dedup")
    check(dedup_gate["note"] == "Z-1:NEW, Z-1:DUPLICATE", "feed same-run duplicate dedup note")

    url_item = {"url": "https://example.com/only-url", "title": "No id"}
    _, u1 = h.post_webhook("/webhook/driver-feed", env({"type": "feed", "source": "test", "payload": {
        "source": "test", "items": [url_item],
    }}))
    check(u1["decision"] == "new_items" and u1["data"]["new_count"] == 1, "feed url-only key first new")
    _, u2 = h.post_webhook("/webhook/driver-feed", env({"type": "feed", "source": "test", "payload": {
        "source": "test", "items": [url_item],
    }}))
    check(u2["decision"] == "no_changes" and u2["data"]["new_count"] == 0, "feed url-only key second no_changes")


def checks_report_approval(h):
    snap = {
        "stats": {"events_processed": 7, "leads_seen": 2, "approvals_queued": 2},
        "approvals": {
            "ap_a": {"approval_id": "ap_a", "status": "pending", "to": "a@example.com", "subject": "S1", "body": "Hello A"},
            "ap_b": {"approval_id": "ap_b", "status": "pending", "to": "b@example.com", "subject": "S2", "body": "B" * 200},
            "ap_c": {"approval_id": "ap_c", "status": "rejected", "to": "c@example.com", "subject": "S3", "body": "C"},
        },
    }
    approved_snap = json.loads(json.dumps(snap))
    approved_snap["approvals"]["ap_a"]["status"] = "approved"

    def send(event_id, typ, payload, snapshot):
        return h.post_webhook("/webhook/driver-report", {
            "event_id": event_id,
            "type": typ,
            "payload": payload,
            "snapshot": snapshot,
            "trace": [],
        })

    status, a = send("evt_ap_a", "approval", {"approval_id": "ap_a", "decision": "approve"}, snap)
    check(status == 200 and a["decision"] == "approved_simulated", "approval approve ap_a approved_simulated")
    check(a["data"]["sent"] is False and a["data"]["status"] == "approved", "approval approve ap_a sent false status approved")
    check(a["data"]["would_send"]["to"] == "a@example.com", "approval approve ap_a would_send to")
    check(a["data"]["would_send"]["body_preview"] == "Hello A", "approval approve ap_a body_preview")
    check(a["data"]["note"] == "demo mode: no email is sent", "approval approve ap_a note")
    check(a["approval_update"] == {"approval_id": "ap_a", "status": "approved"}, "approval approve ap_a approval_update")
    check(a["stats_delta"] == {"approvals_approved": 1}, "approval approve ap_a stats_delta")
    check(a["trace"][-1]["gate"] == "approval.decide", "approval approve ap_a last gate approval.decide")

    _, a2 = send("evt_ap_a_again", "approval", {"approval_id": "ap_a", "decision": "approve"}, approved_snap)
    check(a2["decision"] == "already_decided", "approval approve ap_a again already_decided")
    check("approval_update" not in a2 and a2["stats_delta"] == {}, "approval approve ap_a again no update/stats")

    _, b = send("evt_ap_b", "approval", {"approval_id": "ap_b", "decision": "approve"}, snap)
    check(b["decision"] == "approved_simulated", "approval approve ap_b approved_simulated")
    check(b["data"]["would_send"]["body_preview"] == "B" * 120, "approval approve ap_b body_preview truncated to 120")

    _, r = send("evt_ap_b_reject", "approval", {"approval_id": "ap_b", "decision": "reject"}, snap)
    check(r["decision"] == "rejected", "approval reject ap_b rejected")
    check(r["approval_update"] == {"approval_id": "ap_b", "status": "rejected"}, "approval reject ap_b approval_update")
    check(r["stats_delta"] == {"approvals_rejected": 1}, "approval reject ap_b stats_delta")
    check(r["trace"][-1]["gate"] == "approval.decide", "approval reject ap_b last gate approval.decide")

    _, nf = send("evt_ap_zzz", "approval", {"approval_id": "ap_zzz", "decision": "approve"}, snap)
    check(nf["decision"] == "not_found" and nf["data"]["errors"] == ["unknown_approval"], "approval unknown id not_found")
    check(nf["stats_delta"] == {} and "approval_update" not in nf, "approval unknown id no update/stats")

    _, inv = send("evt_ap_maybe", "approval", {"approval_id": "ap_a", "decision": "maybe"}, snap)
    check(inv["decision"] == "invalid_decision" and inv["data"]["errors"] == ["invalid_decision"], "approval invalid decision")

    _, rep = send("evt_report", "report", {}, snap)
    check(rep["decision"] == "report_ready", "report report_ready")
    report = rep["data"]["report"]
    check(report["events_processed"] == 7, "report events_processed 7")
    check(report["stats"]["leads_seen"] == 2, "report stats leads_seen 2")
    approvals = dict(report["approvals"])
    approvals["pending_ids"] = sorted(approvals["pending_ids"])
    check(approvals == {"queued": 3, "pending": 2, "approved": 0, "rejected": 1, "pending_ids": ["ap_a", "ap_b"]}, "report approvals counts")
    check(isinstance(report["summary_lines"], list) and len(report["summary_lines"]) > 0, "report summary_lines non-empty")
    check(isinstance(rep["data"]["summary_text"], str) and rep["data"]["summary_text"] != "", "report summary_text non-empty")
    check(rep["stats_delta"] == {}, "report stats_delta empty")
    check(rep["trace"][-1]["gate"] == "report.build", "report last gate report.build")


def scenario_subs(h):
    subs = []
    for filename, key in SUB_FILES:
        path = os.path.join(WORKFLOW_DIR, filename)
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            name = json.load(f)["name"]
        wf_id, version_id = h.import_workflow(path)
        h.activate(wf_id, version_id)
        subs.append((key, wf_id, name))
    for key, wf_id, name in subs:
        h.make_driver(key, wf_id, name)
    keys = {key for key, _, _ in subs}
    if "lead-order" in keys:
        checks_lead_order(h)
    if "inbox" in keys:
        checks_inbox(h)
    if "feed" in keys:
        checks_feed(h)
    if "report" in keys:
        checks_report_approval(h)


SCENARIOS["subs"] = scenario_subs


def scenario_parent(h):
    expect = {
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
    subs = {}
    for filename, key in SUB_FILES:
        path = os.path.join(WORKFLOW_DIR, filename)
        with open(path, encoding="utf-8") as f:
            name = json.load(f)["name"]
        wf_id, version_id = h.import_workflow(path)
        h.activate(wf_id, version_id)
        subs[key] = (wf_id, name)
    links = {
        "Execute: Lead & Order Router": subs["lead-order"],
        "Execute: Inbox Triage": subs["inbox"],
        "Execute: Feed Monitor": subs["feed"],
        "Execute: Report & Approval": subs["report"],
    }
    parent_id, parent_version = h.import_workflow(
        os.path.join(WORKFLOW_DIR, "store-ops-orchestrator.demo.json"), links=links
    )
    h.activate(parent_id, parent_version)
    err_id, err_version = h.import_workflow(os.path.join(WORKFLOW_DIR, "error-handler.demo.json"))
    h.activate(err_id, err_version)
    approval_ids = {}

    def send(name, subs=None):
        raw = json.dumps(sample(name))
        replacements = dict(approval_ids)
        if subs:
            replacements.update(subs)
        for token, value in replacements.items():
            raw = raw.replace(token, value)
        return h.post_webhook("/webhook/store-ops", json.loads(raw))

    results = {}
    event_ids = []
    for name in SAMPLES[:13]:
        status, body = send(name)
        typ, decision = expect[name]
        results[name] = body
        check(status == 200, f"{name} status 200")
        check(body.get("ok") is True, f"{name} ok true")
        check(body.get("type") == typ, f"{name} type {typ}")
        check(body.get("decision") == decision, f"{name} decision {decision}")
        trace = body.get("trace") or []
        check(bool(trace) and trace[0].get("gate") == "intake", f"{name} trace starts intake")
        check(bool(trace) and trace[-1].get("gate") == "aggregate" and trace[-1].get("ok") is True, f"{name} trace ends aggregate ok")
        event_ids.append(body.get("event_id"))
        if name == "02-lead-warm.json" and isinstance(body.get("approval_id"), str):
            approval_ids["$APPROVAL_2"] = body["approval_id"]
        if name == "04-message-support.json" and isinstance(body.get("approval_id"), str):
            approval_ids["$APPROVAL_4"] = body["approval_id"]
    check(len(set(event_ids)) == 13 and all(isinstance(e, str) and e for e in event_ids), "event ids unique across 13 events")

    r01 = results["01-lead-hot.json"]
    r02 = results["02-lead-warm.json"]
    r03 = results["03-lead-duplicate.json"]
    r04 = results["04-message-support.json"]
    r05 = results["05-message-spam.json"]
    r06 = results["06-order-normal.json"]
    r07 = results["07-order-high-value.json"]
    r08 = results["08-feed-run-1.json"]
    r09 = results["09-feed-run-2.json"]
    r10 = results["10-feed-run-2-again.json"]
    r11 = results["11-approval-approve.json"]
    r12 = results["12-approval-reject.json"]
    r13 = results["13-report.json"]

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

    s14, b14 = send("14-invalid-type.json")
    check(s14 == 422 and b14["ok"] is False and b14["status"] == "invalid" and b14["errors"] == ["unknown_type"], "event14 422 invalid")
    check(b14["trace"][0]["gate"] == "intake" and b14["trace"][0]["ok"] is False, "event14 intake trace")

    check(send("01-lead-hot.json")[1]["decision"] == "duplicate", "repeat 01 duplicate")
    check(send("06-order-normal.json")[1]["decision"] == "duplicate", "repeat 06 duplicate")
    check(send("10-feed-run-2-again.json")[1]["decision"] == "no_changes", "repeat 10 no_changes")
    rp = send("13-report.json")[1]["report"]["stats"]
    check((rp["leads_seen"], rp["leads_duplicate"], rp["orders_seen"], rp["orders_duplicate"], rp["feed_runs"], rp["feed_items_new"]) == (4, 2, 3, 1, 4, 3), "repeat report totals")


SCENARIOS["parent"] = scenario_parent


def main(argv=None):
    parser = argparse.ArgumentParser(description="n8n store ops orchestrator assertion harness")
    parser.add_argument("--scenario", action="append", default=[])
    parser.add_argument("--image", default=os.environ.get("N8N_IMAGE", IMAGE_DEFAULT))
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--check-samples", action="store_true")
    args = parser.parse_args(argv)
    if args.check_samples:
        return 1 if check_samples() else 0
    if args.self_test:
        return self_test(args.image)
    names = args.scenario or list(SCENARIOS)
    if not names:
        print("no scenarios registered")
        return 1
    unknown = [n for n in names if n not in SCENARIOS]
    if unknown:
        print(f"unknown scenario: {', '.join(unknown)}")
        return 1
    failed = 0
    for name in names:
        failed += run_scenario(name, SCENARIOS[name], args.image)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
